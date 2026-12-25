# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS owes when it goes, and when it may not buy or sell for the battery."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import care

from .common import House
from .insight_helpers import notes
from .test_audit_clife3_b import LEFT_CHARGING, STOPPED, drop_car
from .test_audit_clife_a import edit
from .test_audit_coord_life import OFF, start_again, stop, wrap
from .test_cars import AMPS, SWITCH, Charger, begin

SET_AMPS = "input_number.set_value"
LEFT_ON = "hecs_left_on"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop that is about to be seen is not waited for: the clock stands still."""
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0)


# ------------------------------------------------------------------ lead-178


async def slowed_car(house: House) -> Charger:
    """HECS charges at 21 A on a charger that its owner had at 32 A.

    The house may buy 6 kW and uses 1 kW. The other 5 kW is 21.7 A at 230 V.
    """
    charger = Charger(house)
    charger.soc = 20
    house.load, house.battery = 1.0, 0.0
    await charger.add()
    assert charger.amps == 32
    limits = {"import_limit": 6, "has_battery": False}
    await begin(house, "2026-06-10T20:00", "now", options=limits)
    await house.minutes(4)
    assert charger.on
    assert charger.amps == 21
    house.calls.clear()
    return charger


def amps(value: float) -> tuple[str, dict[str, Any]]:
    """The order that sets the charger to this current."""
    return (SET_AMPS, {"entity_id": AMPS, "value": value})


def takes_a_second(house: House) -> None:
    """The charger is off a second after the order, so later than HECS began."""

    async def wait(_call: ServiceCall) -> None:
        house.freezer.tick(1)

    wrap(house, OFF, wait)


@pytest.mark.parametrize("change", ["deleted", "another_switch"])
async def test_lead_178_the_old_charger_gets_the_owners_current_back(
    house: House, change: str
) -> None:
    """A car that is deleted or changed while HECS is off leaves its charger as it was.

    HECS lowered the charger from 32 A to 21 A. So after the stop it owes 32 A, as
    soon as the charger shows that it is off.
    """
    charger = await slowed_car(house)
    await stop(house)
    if change == "deleted":
        drop_car(house)
    else:
        edit(house, "car", switch="input_boolean.other_charger")
    takes_a_second(house)
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == [STOPPED, amps(32.0)]
    assert not charger.on
    assert charger.amps == 32
    assert LEFT_CHARGING not in notes(house.hass)
    assert LEFT_ON not in notes(house.hass)


async def test_lead_178_control_a_current_the_owner_changed_is_left(
    house: House,
) -> None:
    """The owner sets 16 A while HECS is off. Then it is no charge of HECS any more."""
    charger = await slowed_car(house)
    await stop(house)
    drop_car(house)
    house.freezer.tick(30)
    await house.call(SET_AMPS, AMPS, value=16)
    house.calls.clear()
    await start_again(house)
    await house.minutes(3)
    assert amps(32.0) not in house.sent()
    assert charger.amps == 16


async def test_lead_178_control_nothing_is_sent_in_watch_only(house: House) -> None:
    """With Watch only on, HECS sends nothing and says what it left."""
    charger = await slowed_car(house)
    await stop(house)
    drop_car(house)
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await start_again(house)
    await house.minutes(3)
    assert house.written() == []
    assert charger.on
    assert LEFT_CHARGING in notes(house.hass)


async def test_lead_178_a_current_that_cannot_be_put_back_is_told(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """The charger stops but refuses the owner's current, and the owner reads that."""
    charger = await slowed_car(house)
    await stop(house)
    drop_car(house)

    async def refuse(_call: ServiceCall) -> None:
        raise HomeAssistantError("The charger refuses")

    takes_a_second(house)
    wrap(house, SET_AMPS, refuse)
    await start_again(house)
    await house.minutes(3)
    assert not charger.on
    assert charger.amps == 21
    assert notes(hass)[LEFT_ON] == (
        f"You deleted or changed the car at {SWITCH} in HECS, but HECS could not "
        "undo what it had started there. Please check that it is off, and that its "
        "temperature or charging current is set as you want it."
    )
    caplog.clear()
