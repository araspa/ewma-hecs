# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Each night the finished day is planned again with everything known."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .test_learning import saved_day, start_with

NO_BATTERY = {"has_battery": False, "battery_power": [], "battery_soc": None}


def peak_day(day: date, soc: float = 10.0) -> list[HourRow]:
    """A day with no sun where the battery sat empty and everything was bought."""
    return saved_day(day, load=1.0, grid_in=1.0, soc=soc)


async def test_yesterday_is_judged_at_midnight(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    await start_with(house, hass_storage, peak_day(date(2026, 6, 10)))
    assert house.state("sensor", "missed_saving") == "unknown"
    assert house.state("sensor", "plan_score") == "unknown"
    assert house.state("sensor", "review") == "unknown"
    await house.minutes(4)
    lost = float(house.state("sensor", "missed_saving"))
    assert lost > 0.5
    marks = house.attributes("sensor", "missed_saving")
    assert marks["day"] == "2026-06-10"
    assert marks["paid"] == pytest.approx(marks["best_possible"] + lost, abs=0.02)
    assert marks["from_running_short"] > marks["from_buying_too_much"]
    assert marks["days_judged"] == 1
    # Not quite nothing: the last minutes of the day ran live, with a fuller battery.
    assert float(house.state("sensor", "plan_score")) < 15
    assert house.state("sensor", "review").startswith("The battery ran short")
    # The day was spent watching, so it says nothing about how careful HECS is.
    assert house.attributes("sensor", "plan_score")["caution"] == 1.0
    assert house.hub.trim.days == 0
    # Something other than HECS ran the battery that day, and it is scored as such.
    assert house.hub.hindsight[-1].run_by == "other"
    marks = house.attributes("sensor", "plan_score")
    assert (marks["days_others_ran"], marks["days_hecs_ran"]) == (1, 0)
    assert marks["score_when_others_ran"] == marks["score_over_days_judged"]
    assert marks["score_when_hecs_ran"] is None


async def test_days_it_ran_teach_it_how_careful_to_be(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-09T20:00"))
    await start_with(house, hass_storage, [])
    await house.control()
    await house.jump(at("2026-06-10T00:05"))
    await house.minutes(1)
    assert house.hub.expect["control"] is True
    await house.jump(at("2026-06-10T23:50"))
    hub = house.hub
    for row in peak_day(date(2026, 6, 10)):
        hub.ledger.rows[row.ts] = row
    await house.minutes(12)
    assert hub.hindsight[-1].day == "2026-06-10"
    assert hub.trim.days == 1
    assert hub.trim.value > 1.0
    assert house.attributes("sensor", "plan_score")["caution"] > 1.0
    assert hub.hindsight[-1].run_by == "hecs"
    assert house.attributes("sensor", "plan_score")["days_hecs_ran"] == 1


async def test_the_verdicts_survive_a_restart(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    await start_with(house, hass_storage, peak_day(date(2026, 6, 10)))
    await house.minutes(4)
    before = house.state("sensor", "missed_saving")
    text = house.state("sensor", "review")
    entry = house.entry
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.state("sensor", "missed_saving") == before
    assert house.state("sensor", "review") == text


async def test_days_missed_while_it_was_off_are_caught_up(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-13T10:00"))
    rows = [
        row
        for back in (3, 2, 1)
        for row in peak_day(date(2026, 6, 13) - timedelta(days=back))
    ]
    await start_with(house, hass_storage, rows)
    days = [look.day for look in house.hub.hindsight]
    assert days == ["2026-06-10", "2026-06-11", "2026-06-12"]
    assert house.attributes("sensor", "missed_saving")["days_judged"] == 3
    # Catching up tells nothing about caution. The newest day gets a review, so a
    # score is never shown without words. No forecast was kept for it, so the
    # review cannot speak about the sun or the use.
    assert house.hub.trim.days == 0
    assert house.state("sensor", "review").startswith("The battery ran short")
    review = house.attributes("sensor", "review")
    assert review["day"] == "2026-06-12"
    assert review["sun_against_forecast"] is None
    assert review["use_against_forecast"] is None


async def test_a_day_with_holes_gets_no_verdict(
    house: House, hass_storage: dict[str, Any]
) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = peak_day(date(2026, 6, 10))[:12]
    await start_with(house, hass_storage, rows)
    await house.minutes(4)
    assert house.state("sensor", "missed_saving") == "unknown"
    assert dt_util.now().date() == date(2026, 6, 11)


async def test_a_house_without_a_battery_has_no_verdict(house: House) -> None:
    await house.start(NO_BATTERY)
    for key in ("missed_saving", "plan_score", "review"):
        with pytest.raises(AssertionError, match="no sensor called"):
            house.entity("sensor", key)


async def test_watch_only_never_takes_control(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """Monitoring mode: HECS plans and scores, and something else runs the battery."""
    entry = await house.start({"watch_only": True})
    assert house.state("sensor", "stage") == "watching"
    with pytest.raises(HomeAssistantError, match="watch only"):
        await house.control()
    assert house.state("switch", "control") == "off"
    assert house.hub.control is False
    # A control setting saved before watch only was chosen is not obeyed.
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["settings"]["control"] = True
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.control is False
    assert house.state("sensor", "why") not in ("unknown", "unavailable", "")


async def test_a_sensor_can_set_the_export_limit(
    hass: HomeAssistant, house: House
) -> None:
    """Flexible exports: the network moves the limit through the day."""
    hass.states.async_set("sensor.dynamic_export", "1500", {"unit_of_measurement": "W"})
    await house.start(
        {"export_limit": 5.0, "export_limit_entity": "sensor.dynamic_export"}
    )
    assert house.hub.limits().export_kw == 1.5
    hass.states.async_set("sensor.dynamic_export", "8", {"unit_of_measurement": "kW"})
    assert house.hub.limits().export_kw == 5.0  # the fixed number still caps it
    hass.states.async_set("sensor.dynamic_export", "unavailable")
    assert house.hub.limits().export_kw == 5.0


async def test_a_sensor_limit_alone_can_hold_the_panels_back(
    hass: HomeAssistant, house: House
) -> None:
    """With no fixed limit, the sensor's limit still counts as a limit."""
    hass.states.async_set("sensor.dynamic_export", "1.5", {"unit_of_measurement": "kW"})
    await house.start({"export_limit_entity": "sensor.dynamic_export"})
    hub = house.hub
    meters = replace(hub.data.meters, pv=4.0, soc=100.0, grid_out=1.45)
    assert hub._throttled(meters)
    hass.states.async_set("sensor.dynamic_export", "5", {"unit_of_measurement": "kW"})
    assert not hub._throttled(meters)


async def test_an_export_limit_in_percent_is_left_out(
    hass: HomeAssistant, house: House
) -> None:
    """A percentage could mean anything. The fixed limit is used and Repairs says why."""
    hass.states.async_set("sensor.dynamic_export", "50", {"unit_of_measurement": "%"})
    await house.start(
        {"export_limit": 5.0, "export_limit_entity": "sensor.dynamic_export"}
    )
    await house.tick()
    assert house.hub.limits().export_kw == 5.0
    assert "not W, kW or MW" in house.hub.data.problems["export_limit"]
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "export_limit")
    assert issue is not None
    assert issue.translation_key == "export_limit"
    hass.states.async_set("sensor.dynamic_export", "2", {"unit_of_measurement": "kW"})
    await house.tick()
    assert house.hub.limits().export_kw == 2.0
    assert ir.async_get(hass).async_get_issue(DOMAIN, "export_limit") is None


async def test_a_lowest_level_of_zero_is_kept(house: House) -> None:
    """0 % is a real choice, not a blank that falls back to 10 %."""
    await house.start({"min_soc": 0})
    hub = house.hub
    assert hub.min_soc == 0.0
    assert hub.battery_spec().min_soc == 0.0
    assert hub.reserve_soc == 5.0
    reserve = house.hass.states.get(house.entity("number", "reserve"))
    assert reserve is not None
    assert reserve.attributes["min"] == 5.0


async def test_backup_time_and_week_attributes(
    hass: HomeAssistant, house: House
) -> None:
    """How long the battery would carry the house, and what has been learned per day."""
    await house.start()
    await house.tick(3)
    hours = house.state("sensor", "backup_time")
    assert hours not in ("unknown", "unavailable")
    assert float(hours) > 0
    attrs = house.attributes("sensor", "trust")
    assert attrs["days_by_weekday"] == [0] * 7
    assert attrs["today_so_far_on"] is False
    assert attrs["today_so_far_ratio"] == 1.0
    assert attrs["load_vs_simple_guess"] is None
