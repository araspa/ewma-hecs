# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS remembers and tells about a battery it gave back. All made up."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import coordinator
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.coordinator import HAND_BACK

from .common import CHARGING, FLAT, FRONIUS, HOLDING, MODE, NORMAL, House
from .insight_helpers import notes
from .test_battery_release_running_house import on_hold
from .test_state_across_stop_and_error import start_again, stop, wrap
from .test_writes_when_things_change import options

SELECT = "input_select.select_option"


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tries to give the battery back follow each other at once."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


def refusing(house: House, *modes: str) -> Callable[[], None]:
    """Make the inverter refuse these modes. Returns what makes it work again."""
    refused = set(modes)

    async def refuse(call: ServiceCall) -> None:
        if call.data["option"] in refused:
            raise HomeAssistantError("The inverter is away")

    wrap(house, SELECT, refuse)
    return refused.clear


async def test_a_release_that_arrived_is_not_owed_any_more(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The charge was refused, and the release at the stop arrived. So no more is owed.

    While HECS is off the owner puts the battery on hold. The next start leaves that.
    """
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    works = refusing(house, CHARGING)
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.minutes(1)
    assert house.hub.battery.unsent
    assert house.mode == NORMAL
    works()
    await stop(house)
    assert house.entry
    saved = hass_storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]["battery"]
    assert (saved["mode"], saved["unsent"]) == ("self_use", False)
    await house.call(SELECT, MODE, option=HOLDING)
    before = options(house)
    await start_again(house)
    await house.minutes(15)
    assert options(house) == before
    assert house.mode == HOLDING


async def test_the_message_stays_until_the_battery_is_given_back(
    house: House, sky: Any
) -> None:
    """HECS stops and cannot end its hold. A start alone does not make that good."""
    await on_hold(house, sky)
    works = refusing(house, NORMAL)
    await house.control(on=False)
    await stop(house)
    assert house.mode == HOLDING
    told = notes(house.hass)[HAND_BACK]
    assert told.startswith("HECS stopped, but could not put the battery back")
    await start_again(house)
    await house.minutes(3)
    assert house.mode == HOLDING
    assert notes(house.hass).get(HAND_BACK) == told
    works()
    await house.minutes(15)
    assert house.mode == NORMAL
    assert HAND_BACK not in notes(house.hass)


async def test_the_message_goes_when_the_battery_let_go_by_itself(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The release had arrived, but the charge went on. By the next start it is over.

    HECS then has nothing left to send, so the old message goes without an order.
    """
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    assert house.entry
    key = f"{DOMAIN}.{house.entry.entry_id}"
    await stop(house)
    owed = {"mode": "self_use", "kw": 0.0, "owned": True, "unsent": False}
    hass_storage[key]["data"]["battery"] = owed
    persistent_notification.async_create(
        house.hass, "HECS stopped", "Check your battery", HAND_BACK
    )
    before = options(house)
    await start_again(house)
    await house.minutes(5)
    assert not house.hub.battery.owned
    assert options(house) == before
    assert HAND_BACK not in notes(house.hass)
