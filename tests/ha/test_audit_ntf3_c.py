# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: messages and sensors that said more than HECS had seen."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.core.savings import Bill

from .common import FLAT, SOC, House, at
from .test_push import Mobile, chosen

TAG = "hecs_problem_inverter"


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


def give_up_on(house: House, mode: str, problem: str) -> None:
    """An order the battery has ignored for an hour."""
    battery = house.hub.battery
    now = dt_util.utcnow().timestamp()
    battery.mode, battery.owned, battery.confirmed = mode, True, False
    battery.tries, battery.since, battery.sent_at = 5, now - 3600, now - 3600
    battery.problem = problem


def order_arrives(house: House) -> None:
    """From now on orders get through. This house has no inverter set up."""

    async def arrives(*_: Any) -> None:
        """Take the order."""

    house.hub.inverter.send = arrives


async def test_lead_159_a_release_nobody_saw_keeps_the_message(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """The message about an ignored order stays until the battery is seen to follow."""
    await house.start(chosen("safety", alerts=["health"]))
    battery = house.hub.battery
    give_up_on(house, CHARGE, "The battery did not charge when asked")
    await house.minutes(31)
    assert [c["data"]["tag"] for c in phone.got] == [TAG]
    # The order is let go and the release arrives. The meters show nothing by it.
    order_arrives(house)
    await house.minutes(30)
    assert (battery.mode, battery.owned, battery.missed) == (SELF_USE, False, CHARGE)
    assert phone.cleared == []
    # A hold on a battery at rest shows nothing either.
    battery.mode, battery.owned, battery.confirmed = HOLD, True, True
    house.hub.async_update_listeners()
    await hass.async_block_till_done()
    assert phone.cleared == []
    # A sale the battery is seen to make does show it.
    now = dt_util.utcnow().timestamp()
    battery.mode, battery.kw, battery.target_soc = EXPORT, 2.0, 10.0
    battery.owned, battery.confirmed = True, False
    battery.since = battery.sent_at = now - 3600
    battery.check(now, 0.0, 2.0, 40)
    house.hub.async_update_listeners()
    await hass.async_block_till_done()
    assert phone.cleared == [TAG]


async def test_lead_159_a_stuck_charge_seen_to_end_takes_the_message_away(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A release the meters show arriving is the battery following."""
    await house.start(chosen("safety", alerts=["health"]))
    battery = house.hub.battery
    # The grid still fills the battery after the release.
    house.battery = 3.0
    await house.tick()
    give_up_on(house, SELF_USE, "The battery did not return to normal")
    battery.ending = (CHARGE, None)
    await house.minutes(31)
    assert [c["data"]["tag"] for c in phone.got] == [TAG]
    order_arrives(house)
    await house.minutes(30)
    assert phone.cleared == []  # the release arrived, but the battery still fills
    # The grid stops filling the battery.
    house.battery = 0.0
    await house.minutes(2)
    assert phone.cleared == [TAG]


async def test_lead_160_a_part_of_a_cent_is_not_minus_zero(house: House) -> None:
    """Money that shows as zero with two decimals carries no minus sign."""
    await house.start({})
    await house.tick(2)
    hub = house.hub
    # Saved is the cost without solar and battery less the real cost: -0.003.
    hub.data.today = hub.data.month = Bill(1.003, 1.0, 1.0, 0.0, 1)
    hub.async_update_listeners()
    for key in ("saved_today", "saved_month"):
        shown = f"{float(house.state('sensor', key)):.2f}"
        assert shown == "0.00", key
    # A loss of 0.6 of a cent shows as 0.01 and keeps its sign.
    hub.data.today = Bill(1.006, 1.0, 1.0, 0.0, 1)
    hub.async_update_listeners()
    assert f"{float(house.state('sensor', 'saved_today')):.2f}" == "-0.01"


async def test_lead_103_the_battery_low_message_goes_once_it_will_last(
    house: House, phone: Mobile
) -> None:
    """A warning goes away when its cause is over."""
    house.freezer.move_to(at("2026-06-10T16:30"))
    house.soc, house.load = 30, 0.8
    await house.start(
        chosen("battery", alerts=["battery_low"], plan=FLAT, capacity=30.0)
    )
    await house.minutes(10)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_battery_low"]
    # The battery is filled again, so it now lasts the night.
    for level in range(32, 101, 2):  # a level that jumps is not believed
        house.soc = level
        await house.tick()
    low_at = house.hub.data.runs_low_at
    assert low_at is None or low_at > at("2026-06-11T06:00")
    assert phone.cleared == []  # a forecast can flap, so not at the first good look
    await house.minutes(30)
    assert phone.cleared == ["hecs_battery_low"]
    assert len(phone.got) == 1


async def test_lead_103_the_battery_low_message_stays_while_the_level_is_unknown(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    """A level that cannot be read is not good news."""
    house.freezer.move_to(at("2026-06-10T16:30"))
    house.soc, house.load = 30, 0.8
    await house.start(
        chosen("battery", alerts=["battery_low"], plan=FLAT, capacity=30.0)
    )
    await house.minutes(10)
    assert [c["data"]["tag"] for c in phone.got] == ["hecs_battery_low"]
    house.silent = True
    hass.states.async_set(SOC, "unavailable")
    await house.minutes(40)
    assert house.hub.data.meters.soc is None
    assert phone.cleared == []
