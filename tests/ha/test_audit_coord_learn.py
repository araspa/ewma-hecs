# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a bad day of readings may teach: missing hours, held back sun, silent devices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import FRONIUS, House, at, part
from .conftest import Sky
from .test_cars import CAR, PLUG, POWER, TRACKER, Charger, begin
from .test_curtail import LIMIT, limits, prices, sunny
from .test_learning import saved_day, start_with

DAY = date(2026, 6, 10)
SUN_HOURS = range(7, 17)  # ten hours


@pytest.fixture
async def charger(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    result = Charger(house)
    house.soc = 100
    await result.add()
    return result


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


# ------------------------------- learn-04 and energy-03: a car nobody can see clearly


async def an_hour_of_charging(
    house: House, charger: Charger, lose: Callable[[], None] | None, **data: Any
) -> float:
    """Charge by hand for an hour at 7.36 kW, then what eleven o'clock is said to use."""
    house.load = 0.5
    charger.stuck_on = True  # started at the charger, 32 A x 230 V
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        if lose is not None:
            lose()

    house.report = report  # type: ignore[method-assign]
    await begin(house, "2026-06-10T10:59:40", "off", **data)
    await house.minutes(62)
    hub = house.hub
    ts = int(at("2026-06-10T11:00").timestamp())
    real = [r for r in hub.ledger.between(ts, ts + 3600) if r.complete]
    rows = [r for r in saved_day(DAY, load=0.5, grid_in=0.5) if r.ts != ts]
    hub.learn_day(DAY, sorted(rows + real, key=lambda r: r.ts))
    assert hub.load_model.work[12].value == pytest.approx(0.5)  # the day was learned
    return hub.load_model.base(11, rest_day=False)


@pytest.mark.parametrize("lost", ["nothing", POWER, PLUG, TRACKER])
async def test_learn_04_a_car_charge_never_becomes_house_use(
    hass: HomeAssistant, house: House, charger: Charger, lost: str
) -> None:
    """Car charging is taken out of house use, or the hour is not learned at all."""
    hass.states.async_set(TRACKER, "home")

    def lose() -> None:
        hass.states.async_set(TRACKER, "home", force_update=True)
        if lost != "nothing":
            hass.states.async_set(lost, "unavailable")

    kwh = await an_hour_of_charging(house, charger, lose, tracker=TRACKER)
    # The house used 0.5. The car took 7.36. A new house assumes 18 / 24 = 0.75.
    assert kwh < 1.0


@pytest.mark.parametrize("why", ["quiet-tracker", "power-out-of-range"])
async def test_energy_03_a_car_reading_that_is_not_trusted(
    hass: HomeAssistant, house: House, charger: Charger, why: str
) -> None:
    """A charge HECS cannot vouch for is unknown, which is not the same as house use."""
    hass.states.async_set(TRACKER, "home")

    def odd() -> None:
        # The tracker of a parked car says nothing for an hour. Or the meter reads
        # 8.2 kW where 32 A x 230 V x 1.1 = 8.1 kW is the most HECS believes.
        if why == "power-out-of-range":
            hass.states.async_set(TRACKER, "home", force_update=True)
            hass.states.async_set(POWER, "8200", {"unit_of_measurement": "W"})

    kwh = await an_hour_of_charging(house, charger, odd, tracker=TRACKER)
    assert kwh < 1.0


async def test_a_lost_switch_of_a_running_load_is_not_house_use(
    hass: HomeAssistant, house: House
) -> None:
    """A heater HECS started still draws its power while its switch is out of reach."""
    house.soc, house.load, house.pv = 100, 0.5, 0.0
    switch = "input_boolean.test_heater"
    await house.start(
        None,
        [
            part(
                "load",
                "heater",
                "Heater",
                {"name": "Heater", "kw": 3, "entity": switch},
            )
        ],
    )
    heater = house.hub.loads["heater"]
    hass.states.async_set(switch, "on")
    house.load = 3.5
    await house.tick()
    assert house.hub.data.base_kw == pytest.approx(0.5)
    heater.control.ours = True
    hass.states.async_set(switch, "unavailable")
    await house.tick()
    assert house.hub.data.load_kw == pytest.approx(3.5)
    assert house.hub.data.base_kw is None  # 0.5 or 3.5: nobody can tell
    house.load = 0.5  # too little to hold the heater, so it is off
    await house.tick()
    assert house.hub.data.base_kw == pytest.approx(0.5)


async def test_an_offline_charger_does_not_stop_learning(
    hass: HomeAssistant, house: House, charger: Charger
) -> None:
    """A house that uses too little to hold a charge is measured as before."""
    house.load = 1.5
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        for entity in (POWER, PLUG):
            hass.states.async_set(entity, "unavailable")

    house.report = report  # type: ignore[method-assign]
    await begin(house, "2026-06-10T10:59:40", "off", tracker=TRACKER)
    await house.minutes(10)
    assert house.hub.data.base_kw == pytest.approx(1.5)
    assert house.hub.unclear_s == {}


async def test_unclear_hours_outlive_a_restart(
    hass: HomeAssistant, house: House, charger: Charger
) -> None:
    """A restart in the middle of a charge does not turn it into house use."""
    hass.states.async_set(TRACKER, "home")

    def lose() -> None:
        hass.states.async_set(TRACKER, "home", force_update=True)
        hass.states.async_set(POWER, "unavailable")

    await an_hour_of_charging(house, charger, lose, tracker=TRACKER)
    hub = house.hub
    before = dict(hub.unclear_s)
    assert before[int(at("2026-06-10T11:00").timestamp())] == pytest.approx(
        3600, abs=60
    )
    await hub.async_save()
    hub.unclear_s = {}
    await hub.async_load()
    assert hub.unclear_s == before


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


# --------------------------------------------- learn-08: a thermometer that drops out


@pytest.mark.parametrize("drops", [pytest.param(False, id="control-both-report"), True])
async def test_learn_08_a_lost_thermometer_is_not_a_warmer_house(
    hass: HomeAssistant,
    house: House,
    sky: Sky,
    monkeypatch: pytest.MonkeyPatch,
    drops: bool,
) -> None:
    """The house physics learns from the house, not from which sensors answer."""
    sky.warm = 15.0  # 10 degrees outside at night
    cool, warm = "sensor.test_hall", "sensor.test_lounge"
    lost = False

    def rooms() -> float:
        unit = {"unit_of_measurement": "°C", "device_class": "temperature"}
        hall = "unavailable" if lost else "22"
        hass.states.async_set(cool, hall, unit, force_update=True)
        hass.states.async_set(warm, "24", unit, force_update=True)
        return 0.0

    house.extra = rooms
    await house.start({**FRONIUS, "inverter": "none", "indoor_temp": [cool, warm]})
    thermal = house.hub.thermal
    learned: list[float] = []
    real = thermal.learn_idle

    def spy(t_start: float, t_end: float, *rest: Any) -> Any:
        answer = real(t_start, t_end, *rest)
        learned.append(round(t_end - t_start, 3))
        return answer

    monkeypatch.setattr(thermal, "learn_idle", spy)
    await house.minutes(45)
    assert learned == [0.0]
    lost = drops
    await house.minutes(60)
    # Neither room changed by a tenth of a degree all night.
    assert set(learned) == {0.0}
    assert len(learned) >= 2
    lost = False
    await house.minutes(60)
    assert set(learned) == {0.0}
    assert len(learned) >= 3  # and it goes on learning


def test_audit_helpers() -> None:
    """The oracle itself: ten sun hours, and a hole takes out four of them."""
    assert sum(r.pv for r in sun_day(2.0)) == 20.0
    holed = with_hole(sun_day(2.0), {10, 11, 12, 13}, 600)
    assert sum(r.pv for r in holed if r.complete) == 12.0
    assert CAR["max_amps"] == 32
