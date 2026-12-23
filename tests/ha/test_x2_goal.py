# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Battery goals: every day by a set time, or once by a given moment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.planner import CHARGE, Slot
from custom_components.hecs.foresight import Foresight

from .common import CHARGING, FRONIUS, MODE, SOC, House, at


async def set_goal(house: House, level: float) -> None:
    """Move the goal slider on the dashboard."""
    await house.call(
        "number.set_value", house.entity("number", "battery_goal"), value=level
    )


async def grid_charging(house: House, on: bool) -> None:
    """Flip the grid charging switch on the dashboard."""
    switch = house.entity("switch", "grid_charging")
    await house.call(f"switch.turn_{'on' if on else 'off'}", switch)


async def test_no_goal_at_first(house: House) -> None:
    await house.start()
    await house.tick()
    assert float(house.state("number", "battery_goal")) == 0
    assert house.state("time", "battery_goal_by") == "17:00:00"
    assert house.state("sensor", "battery_goal_status") == "No goal"
    attrs = house.attributes("sensor", "battery_goal_status")
    assert attrs["level"] is None
    assert attrs["by"] is None
    assert attrs["planned_level"] is None


async def test_future_goal_outside_plan_does_not_authorise_early_buy(
    house: House,
) -> None:
    await house.start()
    await grid_charging(house, False)
    hub = house.hub
    at_time = dt_util.now() + timedelta(hours=60)
    hub.foresight.set_once(85, at_time)
    await house.tick()
    assert hub.slots
    assert not any(s.may_charge or s.goal_soc for s in hub.slots)
    assert not any(s.action == CHARGE for s in hub.data.plan.slots)
    assert house.state("sensor", "battery_goal_status").startswith("Not planned yet")
    assert hub.foresight.once == (85, at_time)


def test_deadline_uses_elapsed_time_across_repeated_hour():
    zone = ZoneInfo("America/New_York")
    begin = datetime(2026, 11, 1, 4, 30, tzinfo=UTC)
    slots = [
        Slot((begin + timedelta(minutes=i * 30)).astimezone(zone), 0.5, 0, 0, 0.55, 0)
        for i in range(5)
    ]
    first = datetime(2026, 11, 1, 1, 30, tzinfo=zone)
    assert Foresight.goal_slot(slots, first) == 1
    assert Foresight.goal_slot(slots, first.replace(fold=1)) == 3
    assert Foresight.goal_slot(slots, begin + timedelta(minutes=150)) == 4
    assert Foresight.goal_slot(slots, begin + timedelta(minutes=151)) is None


async def test_a_daily_goal_is_planned(house: House) -> None:
    await house.start()
    await set_goal(house, 80)
    await house.tick()
    assert float(house.state("number", "battery_goal")) == 80
    text = house.state("sensor", "battery_goal_status")
    assert text == "On track: 80% by 17:00"
    attrs = house.attributes("sensor", "battery_goal_status")
    assert attrs["level"] == 80
    assert attrs["by"].startswith("2026-06-10T17:00")
    assert attrs["planned_level"] >= 79
    await house.call(
        "time.set_value", house.entity("time", "battery_goal_by"), time="15:30:00"
    )
    await house.tick()
    assert house.state("sensor", "battery_goal_status") == "On track: 80% by 15:30"


async def test_the_goal_moves_in_steps_of_five(house: House) -> None:
    await house.start()
    await set_goal(house, 80)
    house.hub.foresight.restore_settings({"goal": 83, "goal_by": "nonsense"})
    assert house.hub.foresight.goal == 85
    assert house.hub.foresight.goal_by.isoformat("minutes") == "17:00"


async def test_tomorrow_is_said(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T18:00"))
    await house.start()
    await set_goal(house, 60)
    await house.tick()
    assert house.state("sensor", "battery_goal_status").endswith(
        "60% by 17:00 tomorrow"
    )


async def test_a_goal_out_of_reach(house: House) -> None:
    house.soc = 20
    house.freezer.move_to(at("2026-06-10T01:00:10"))
    await house.start()
    await house.call(
        "hecs.charge_battery", target=100, by=at("2026-06-10T01:45").isoformat()
    )
    await house.tick()
    text = house.state("sensor", "battery_goal_status")
    assert text.startswith("Out of reach: about ")
    assert text.endswith("% by 01:45")


async def test_a_one_off_goal_buys_even_with_grid_charging_off(house: House) -> None:
    """Grid charging is off, but the goal is before sunrise, so it must buy."""
    await house.add_inverter()
    house.soc = 50
    await house.start({**FRONIUS})
    await grid_charging(house, False)
    await house.minutes(2)
    hub = house.hub
    goal = at("2026-06-10T03:00")
    assert not any(s.action == CHARGE for s in hub.data.plan.slots)
    await house.call("hecs.charge_battery", target=80, by=goal.isoformat())
    await house.tick()
    before = [s for s in hub.data.plan.slots if s.start < goal]
    assert any(s.action == CHARGE for s in before)
    assert house.state("sensor", "battery_goal_status") == "On track: 80% by 03:00"
    # Watch only plans the charge but never sends it.
    assert house.sent() == []
    await house.control()
    await house.minutes(110)
    assert ("input_select.select_option", {"entity_id": MODE, "option": CHARGING}) in (
        house.sent()
    )
    assert house.soc >= 79


async def test_the_goal_ends_on_its_own_and_with_back_to_auto(house: House) -> None:
    await house.start()
    await house.call(
        "hecs.charge_battery", target=90, by=at("2026-06-10T01:30").isoformat()
    )
    await house.tick()
    assert house.hub.foresight.once is not None
    await house.minutes(31)
    assert house.hub.foresight.once is None
    assert house.state("sensor", "battery_goal_status") == "No goal"
    await house.call(
        "hecs.charge_battery", target=90, by=at("2026-06-10T05:00").isoformat()
    )
    await house.control()
    await house.call("hecs.back_to_auto")
    assert house.hub.foresight.once is None


async def test_a_goal_in_the_past_or_without_a_battery(house: House) -> None:
    await house.start()
    with pytest.raises(ServiceValidationError, match="after now"):
        await house.call(
            "hecs.charge_battery", target=90, by=at("2026-06-10T00:30").isoformat()
        )
    assert house.hub.foresight.once is None


async def test_no_goal_without_a_battery(house: House) -> None:
    await house.start({"has_battery": False})
    with pytest.raises(ServiceValidationError, match="no home battery"):
        await house.call(
            "hecs.charge_battery", target=90, by=at("2026-06-10T05:00").isoformat()
        )


async def test_goals_survive_a_restart(house: House) -> None:
    entry = await house.start()
    await set_goal(house, 70)
    await house.call(
        "hecs.charge_battery", target=95, by=at("2026-06-11T05:00").isoformat()
    )
    await house.tick()
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    hub = house.hub
    assert hub.foresight.goal == 70
    assert hub.foresight.once == (95.0, at("2026-06-11T05:00"))
    assert float(house.state("number", "battery_goal")) == 70


async def test_an_upgrade_plans_as_before(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A store saved by v1.5.0 has no goals. The plan is exactly as before."""
    entry = await house.start()
    await house.tick()
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    saved.pop("foresight", None)
    saved.get("settings", {}).pop("foresight", None)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    hub = house.hub
    now = dt_util.utcnow().timestamp()
    limits = hub.limits()
    assert hub.foresight.goal == 0
    assert hub.foresight.once is None
    assert hub.foresight.limits(limits, now) is limits
    assert hub.foresight.shape(hub.slots, now, limits) is hub.slots
    assert all(s.may_charge is None and s.goal_soc == 0 for s in hub.slots)


async def test_an_unknown_level_still_plans(house: House) -> None:
    await house.start()
    await set_goal(house, 80)
    house.silent = True
    house.hass.states.async_set(SOC, "unavailable")
    await house.minutes(2)
    assert house.state("sensor", "battery_goal_status").endswith("80% by 17:00")


async def test_the_words(house: House) -> None:
    await house.start()
    names = {
        ("number", "battery_goal"): "Battery goal",
        ("time", "battery_goal_by"): "Battery goal by",
        ("sensor", "battery_goal_status"): "Battery goal status",
    }
    for (domain, key), name in names.items():
        assert house.attributes(domain, key)["friendly_name"].endswith(name)
