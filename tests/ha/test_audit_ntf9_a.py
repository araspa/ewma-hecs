# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a hold that is seen to work ends the message about the battery."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.planner import CHARGE, HOLD

from .common import FLAT, FRONIUS, HOLDING, House, at
from .test_audit_ntf3_c import TAG, give_up_on, order_arrives
from .test_push import Mobile, chosen


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


async def test_lead_193_a_hold_the_battery_follows_at_last_ends_the_message(
    house: House, phone: Mobile, sky: Any
) -> None:
    """A battery that gave power in a hold and then stops is seen to follow.

    The house uses 1 kW with the battery at its reserve of 40 %, so HECS holds it.
    """
    sky.peak = 0
    house.soc, house.load, house.obeys = 40.0, 1.0, False
    house.freezer.move_to(at("2026-06-10T18:00:10"))
    await house.add_inverter()
    await house.start({**FRONIUS, **chosen("safety", alerts=["health"]), "plan": FLAT})
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.control()
    await house.minutes(45)
    assert house.mode == HOLDING
    assert house.hub.battery.problem == "The battery did not hold when asked"
    # The control test was not done either, and that is a message of its own.
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_health", TAG]
    assert phone.cleared == []
    house.obeys = True
    await house.minutes(2)
    assert house.mode == HOLDING  # still the same hold, and now nothing comes out
    assert house.hub.data.meters.batt_out == 0
    assert "inverter" not in house.hub.data.problems
    assert phone.cleared == [TAG]


@pytest.mark.parametrize(
    ("powers", "cleared"),
    [
        # What the battery gives at each look, half a minute apart, in kW.
        pytest.param([1.0, 0.0], [TAG], id="gave_and_stopped"),
        pytest.param([0.0, 0.0], [], id="control-at_rest"),
        pytest.param([1.0, None], [], id="control-power_unknown"),
        pytest.param([1.0, 1.0], [], id="control-still_giving"),
        pytest.param([1.0, "new hold", 0.0], [], id="control-seen_in_another_hold"),
    ],
)
async def test_lead_193_only_a_hold_that_is_seen_to_work_counts(
    hass: HomeAssistant,
    house: House,
    phone: Mobile,
    powers: list[Any],
    cleared: list[str],
) -> None:
    """The message about a charge stays until a hold shows on the meters."""
    await house.start(chosen("safety", alerts=["health"]))
    battery = house.hub.battery
    give_up_on(house, CHARGE, "The battery did not charge when asked")
    await house.minutes(31)
    assert [c["data"]["tag"] for c in phone.got] == [TAG]
    order_arrives(house)
    await house.minutes(30)
    assert phone.cleared == []  # let go, and nothing on the meters shows it
    now = dt_util.utcnow().timestamp()

    def hold(ts: float) -> None:
        """A hold that was sent a minute before this moment."""
        battery.mode, battery.owned, battery.confirmed = HOLD, True, False
        battery.tries, battery.since, battery.sent_at = 1, ts - 60, ts - 60

    hold(now)
    for power in powers:
        now += 30
        if power == "new hold":
            hold(now)
            continue
        data = house.hub.data
        data.meters = replace(data.meters, batt_in=0.0, batt_out=power)
        battery.check(now, 0.0, power or 0.0, 40)
        house.hub.async_update_listeners()
        await hass.async_block_till_done()
    assert phone.cleared == cleared
