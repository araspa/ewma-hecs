"""Each night the finished day is planned again with everything known."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.util import dt as dt_util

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
