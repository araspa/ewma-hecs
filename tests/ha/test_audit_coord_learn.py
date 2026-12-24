# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a bad day of readings may teach: missing hours, held back sun, silent devices."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import House, at
from .test_curtail import LIMIT, limits, prices, sunny
from .test_learning import saved_day, start_with

DAY = date(2026, 6, 10)
SUN_HOURS = range(7, 17)  # ten hours


def hour_of(row: HourRow) -> int:
    """The local clock hour of a row."""
    return dt_util.as_local(dt_util.utc_from_timestamp(row.ts)).hour


def sun_day(kw: float, **values: Any) -> list[HourRow]:
    """A finished day with the same sun in each of ten hours."""
    return [
        replace(r, pv=kw if hour_of(r) in SUN_HOURS else 0.0)
        for r in saved_day(DAY, load=1.0, grid_in=1.0, **values)
    ]


def with_hole(rows: list[HourRow], hours: set[int], seconds: float) -> list[HourRow]:
    """The same day with only part of some hours measured, or none when 0."""
    result = []
    for row in rows:
        if hour_of(row) not in hours:
            result.append(row)
        elif seconds:
            part = seconds / 3600
            names = ("pv", "load", "grid_in", "grid_out", "batt_in", "batt_out")
            some = {n: getattr(row, n) * part for n in names}
            result.append(replace(row, seconds=seconds, **some))
    return result


def morning(house: House, kw: float) -> None:
    """A forecast made before sunrise that says `kw` in each of the ten hours."""
    house.hub.morning = {
        "day": DAY.isoformat(),
        "fair": True,
        "total": 10 * kw,
        "tables": {"test": {str(h): kw for h in SUN_HOURS}},
    }


# --------------------------------------------- learn-01 and energy-01: the sun ratio


async def score_with_hole(house: House, hours: set[int], seconds: float) -> None:
    """Teach one perfect day, then the same day with a hole in the readings."""
    await house.start({"battery_soc": "sensor.test_battery_level"})
    morning(house, 2.0)
    hub = house.hub
    # Forecast 20 kWh and 20 kWh made: right on, so the ratio is 1 and the error 0.
    hub.learn_day(DAY, sun_day(2.0))
    assert hub.solar.skill("test").ratio.n == 1
    assert hub.solar.skill("test").multiplier == pytest.approx(1.0)
    hub.learn_day(DAY, with_hole(sun_day(2.0), hours, seconds))


@pytest.mark.parametrize(
    ("hours", "seconds"),
    [
        ({10, 11, 12, 13}, 600),  # measured 12 of 20 kWh
        ({10, 11, 12, 13}, 0),  # the rows are not there at all
        pytest.param({0, 1, 2, 3}, 600, id="control-night"),
    ],
)
async def test_learn_01_missing_sun_hours_are_not_a_dull_day(
    house: House, hours: set[int], seconds: float
) -> None:
    """Hours the meters missed must not be scored as sun that did not shine."""
    await score_with_hole(house, hours, seconds)
    solar = house.hub.solar
    # Every measured hour matched its forecast, so nothing may move.
    assert solar.skill("test").multiplier == pytest.approx(1.0)
    assert solar.day_error.get(0.0) == pytest.approx(0.0)


async def test_energy_01_one_short_hour_is_not_a_miss(house: House) -> None:
    """Ten minutes without readings at noon must not cost the forecast an hour of sun."""
    await score_with_hole(house, {12}, 3000)
    # 19.67 of 20 kWh was measured. Without the noon row only 18 is counted.
    assert house.hub.solar.skill("test").multiplier == pytest.approx(1.0, abs=0.02)


@pytest.mark.parametrize("hours", [{7}, {16}])
async def test_a_missing_edge_of_the_sun_is_seen(house: House, hours: set[int]) -> None:
    """A gap at dawn or dusk has no row at all, and only the forecast knows of it."""
    await score_with_hole(house, hours, 0)
    assert house.hub.solar.skill("test").multiplier == pytest.approx(1.0)
    # The house load of the measured hours is still learned.
    assert house.hub.load_model.days_learned == 2


async def test_sun_hours_that_start_at_half_past(house: House) -> None:
    """In Adelaide a saved hour covers two halves of the forecast's clock hours."""
    await house.start({"battery_soc": "sensor.test_battery_level"})
    await house.hass.config.async_update(time_zone="Australia/Adelaide")
    morning(house, 2.0)  # sun from 7:00 to 17:00
    first = int(at("2026-06-10T00:30").timestamp())
    rows = [HourRow(ts=first + i * 3600, seconds=3600.0) for i in range(24)]
    rows = [replace(r, pv=1.0 if hour_of(r) in SUN_HOURS else 0.0) for r in rows]
    assert house.hub.sun_measured(DAY, rows)
    for gone, whole in {5: True, 6: False, 16: False, 17: True}.items():
        some = [r for r in rows if hour_of(r) != gone]
        assert house.hub.sun_measured(DAY, some) is whole, gone


# ------------------------------------------------- learn-02: selling stopped by HECS


@pytest.mark.parametrize(
    "options",
    [
        pytest.param({}, id="curtail"),
        pytest.param({"export_limit": 0.0}, id="control-limit-set"),
    ],
)
async def test_learn_02_sun_held_back_by_hecs_is_not_weak_sun(
    hass: HomeAssistant, house: House, options: dict[str, Any]
) -> None:
    """An hour in which HECS itself held the panels back says nothing about the sun."""
    await sunny(hass, house, options)

    def panels() -> float:
        # A full battery and no way out: the panels make only what the house uses.
        state = hass.states.get(LIMIT)
        stopped = state is not None and float(state.state) == 0
        house.pv = house.load if stopped else 3.0
        return 0.0

    house.extra = panels
    await house.control()
    for _ in range(13):
        prices(house, "-0.05")
        await house.minutes(5)
    assert limits(house) == [0.0]
    assert house.state("binary_sensor", "selling_stopped") == "on"
    hub = house.hub
    noon = at("2026-06-10T12:00").timestamp()
    real = [r for r in hub.ledger.between(noon, noon + 3600) if r.complete]
    assert len(real) == 1
    # 3 kW for the first minutes, then 0.5 kW for the rest of the hour.
    assert 0.4 < real[0].pv < 1.0
    morning(house, 3.0)
    hub.solar.skill("test").score_day(30.0, 30.0, throttled=False)
    rows = [real[0] if r.ts == int(noon) else r for r in sun_day(3.0)]
    hub.learn_day(DAY, rows)
    assert hub.solar.skill("test").multiplier == pytest.approx(1.0)
    assert hub.solar.day_error.get(0.0) == pytest.approx(0.0)


async def test_learn_02_the_owner_sees_the_panels_are_held_back(
    hass: HomeAssistant, house: House
) -> None:
    """While HECS holds the panels back, the sensor for that says so."""
    await sunny(hass, house)

    def panels() -> float:
        state = hass.states.get(LIMIT)
        stopped = state is not None and float(state.state) == 0
        house.pv = house.load if stopped else 3.0
        return 0.0

    house.extra = panels
    await house.control()
    assert house.state("binary_sensor", "solar_limited") == "off"
    await house.minutes(5)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    assert house.state("binary_sensor", "solar_limited") == "on"


# ------------------------------------------------- learn-05: yesterday's explanation


@pytest.mark.parametrize(
    ("kw", "holes", "less_sun"),
    [
        (1.0, {10, 11, 12, 13}, False),
        pytest.param(1.0, set(), False, id="control-whole-day"),
        pytest.param(0.5, set(), True, id="control-dull-day"),
    ],
)
async def test_learn_05_missing_hours_are_not_blamed_on_the_weather(
    house: House,
    hass_storage: dict[str, Any],
    kw: float,
    holes: set[int],
    less_sun: bool,
) -> None:
    """The review says "less sun" only when the sun was measured, not when it was not."""
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = with_hole(sun_day(kw, soc=10.0), holes, 600)
    house.load, house.soc = 1.0, 10.0
    await start_with(house, hass_storage, rows)
    hub = house.hub
    hub.expect = {
        "day": DAY.isoformat(),
        "fair": True,
        "solar": 10.0,  # ten hours of 1 kW
        "load": 24.0,
        "control": False,
    }
    await house.minutes(4)
    text = house.state("sensor", "review")
    assert text.startswith(("The battery ran short", "More was bought")), text
    assert ("less sun" in text) is less_sun, text
    assert "less than expected" not in text


def test_audit_helpers() -> None:
    """The oracle itself: ten sun hours, and a hole takes out four of them."""
    assert sum(r.pv for r in sun_day(2.0)) == 20.0
    holed = with_hole(sun_day(2.0), {10, 11, 12, 13}, 600)
    assert sum(r.pv for r in holed if r.complete) == 12.0
