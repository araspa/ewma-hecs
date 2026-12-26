# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what counts as house use, and readings that say nothing about now."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, House, at, part
from .test_car_timer import TIMER
from .test_cars import CAR, Charger
from .test_curtail import LIMIT, prices, sunny
from .test_learning import saved_day

DAY = date(2026, 6, 10)
WATTS = {"unit_of_measurement": "W", "device_class": "power"}
WATCHED = {"switch": "", "current": ""}
HEATER = "input_boolean.test_hot_water"
HEATER_METER = "sensor.test_hot_water_power"
WASHER = "sensor.test_washer"


@pytest.fixture
async def charger(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    result = Charger(house)
    house.soc = 100
    await result.add()
    return result


def each_report(house: House, extra: Callable[[], None]) -> None:
    """Report some more sensors each time the meters report."""
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        extra()

    house.report = report  # type: ignore[method-assign]


def learned_at_11(house: House) -> float:
    """Teach the day with the measured hour from 11:00 in it. What 11:00 now holds."""
    hub = house.hub
    ts = int(at("2026-06-10T11:00").timestamp())
    # Without the outdoor temperature, so no part of the hour is put down to heat.
    real = [
        replace(r, t_out=None) for r in hub.ledger.between(ts, ts + 3600) if r.complete
    ]
    assert len(real) == 1
    rest: list[HourRow] = [
        r for r in saved_day(DAY, load=1.0, grid_in=1.0) if r.ts != ts
    ]
    hub.learn_day(DAY, sorted(rest + real, key=lambda r: r.ts))
    assert hub.load_model.work[12].value == pytest.approx(1.0)  # the day was learned
    value = hub.load_model.work[11].value
    assert value is not None
    return value


# ----------------------------------------------------- energy-07: a car without a switch


async def charge_from(house: House, charger: Charger, when: str, **data: str) -> None:
    """A car charges at 32 A x 230 V = 7.36 kW next to 1 kW of house use."""
    house.load = 1.0
    charger.stuck_on = True  # started at the car, not by HECS
    house.freezer.move_to(at(when))
    parts = [part("car", "car", "Test car", {**CAR, **data})]
    await house.start({"plan": FLAT}, parts)
    await house.minutes(62)
    assert house.hub.cars["car"].state.home_kw == pytest.approx(7.36)


async def test_energy_07_a_car_hecs_only_watches_stays_in_the_forecast(
    house: House, charger: Charger
) -> None:
    """Charging that HECS cannot plan is part of the use the plan must expect."""
    await charge_from(house, charger, "2026-06-10T10:59:40", **WATCHED)
    # By hand: 1 kW house + 7.36 kW car = 8.36 kWh in the hour. No job books the car.
    assert learned_at_11(house) == pytest.approx(8.36, abs=0.1)
    assert house.hub.data.base_kw == pytest.approx(8.36, abs=0.01)


@pytest.mark.parametrize(
    "data", [{}, {**TIMER, "current": ""}], ids=["switch", "timer"]
)
async def test_energy_07_control_a_car_hecs_books_is_taken_out(
    house: House, charger: Charger, data: dict[str, str]
) -> None:
    """A car with a switch or a timer is booked on its own, so it is not house use."""
    await charge_from(house, charger, "2026-06-10T10:59:40", **data)
    assert learned_at_11(house) == pytest.approx(1.0, abs=0.05)
    assert house.hub.data.base_kw == pytest.approx(1.0, abs=0.01)


async def test_energy_07_a_watched_car_is_not_always_on(
    house: House, charger: Charger
) -> None:
    """A car that charges at night is no fridge: always-on use leaves it out."""
    await charge_from(house, charger, "2026-06-10T00:59:40", **WATCHED)
    # The hour from 01:00 is one of the four that set the always-on figure.
    # It may be left out or read 1 kW, but not the 8.36 kW of house and car.
    first = house.hub.insight.baseload.hours.get(DAY, {}).get(1)
    assert first is None or first == pytest.approx(1.0, abs=0.05)
    charger.stuck_on = False
    await house.minutes(120)
    # 02:00 to 03:00 held the last minutes of the car. 03:00 to 04:00 is clean.
    assert house.hub.insight.baseload.hours[DAY][3] == pytest.approx(1.0, abs=0.01)


# --------------------------------------------- lead-07: a lost switch, a working meter


@pytest.mark.parametrize("switch", ["on", "unavailable"])
async def test_lead_07_a_metered_load_without_its_switch_is_not_house_use(
    hass: HomeAssistant, house: House, switch: str
) -> None:
    """Hot water with its own meter is taken out while its switch cannot be read."""
    house.freezer.move_to(at("2026-06-10T10:59:40"))
    house.soc, house.load, house.battery = 100.0, 4.6, 0.0  # 1 kW + 3.6 kW hot water

    def heater() -> None:
        hass.states.async_set(HEATER, switch)
        hass.states.async_set(HEATER_METER, "3600", WATTS, force_update=True)

    each_report(house, heater)
    data = {
        "name": "Hot water",
        "kind": "hot_water",
        "kw": 3.6,
        "entity": HEATER,
        "power": HEATER_METER,
    }
    await house.start({"plan": FLAT}, [part("load", "water", "Hot water", data)])
    await house.minutes(62)
    # By hand: 4.6 kW in all, less the 3.6 kW on the heater's meter, is 1.0 kW.
    assert learned_at_11(house) == pytest.approx(1.0, abs=0.05)
    assert house.hub.data.base_kw == pytest.approx(1.0, abs=0.01)


async def test_lead_07_control_a_load_nobody_can_see_is_not_guessed(
    hass: HomeAssistant, house: House
) -> None:
    """Without a switch or a meter nothing is taken out for a load."""
    house.load, house.battery = 1.0, 0.0
    each_report(house, lambda: hass.states.async_set(HEATER, "unavailable"))
    data = {"name": "Hot water", "kind": "hot_water", "kw": 3.6, "entity": HEATER}
    await house.start({"plan": FLAT}, [part("load", "water", "Hot water", data)])
    await house.minutes(2)
    assert house.hub.data.base_kw == pytest.approx(1.0)


# ------------------------------------------------- lead-02: a plug that stops reporting


async def washer_run(house: House, reports: int, silent: int) -> None:
    """2 kW for some minutes with a report each tick, then silence, then off."""
    put = house.hass.states.async_set
    house.battery = 0.0
    put(WASHER, "1", WATTS)
    await house.start(
        {"plan": FLAT}, [part("appliance", "wash", "Test washer", {"power": WASHER})]
    )
    await house.minutes(2)
    for _ in range(reports * 2):
        put(WASHER, "2000", WATTS, force_update=True)
        await house.tick()
    await house.minutes(silent)
    for _ in range(16):
        put(WASHER, "1", WATTS, force_update=True)
        await house.tick()
    assert house.state("binary_sensor", "wash_running") == "off"


@pytest.mark.parametrize(
    ("reports", "silent", "kwh"),
    [
        # Known: 10 minutes and the 15 a report may be old. 2 kW x 25 / 60 = 0.83.
        # The other 25 minutes at 2 kW, 0.83 kWh, were never measured.
        (10, 40, 0.83),
        pytest.param(50, 0, 1.67, id="control-it-kept-reporting"),
    ],
)
async def test_lead_02_a_silent_plug_does_not_go_on_counting(
    house: House, reports: int, silent: int, kwh: float
) -> None:
    """A plug that has not reported for 15 minutes is unknown, not still running."""
    await washer_run(house, reports, silent)
    used = float(house.state("sensor", "wash_last_run_energy"))
    assert used == pytest.approx(kwh, abs=0.05)
    # Half a measurement says nothing about what a run usually takes.
    learned = house.hub.appliances["wash"][2].typical_kwh.n
    assert learned == (0 if silent else 1)


async def test_lead_02_control_an_idle_plug_may_be_quiet(house: House) -> None:
    """A plug that only reports changes still has its next run learned."""
    put = house.hass.states.async_set
    house.battery = 0.0
    put(WASHER, "1", WATTS)
    await house.start(
        {"plan": FLAT}, [part("appliance", "wash", "Test washer", {"power": WASHER})]
    )
    await house.minutes(30)  # idle, and not one report
    for _ in range(60):
        put(WASHER, "2000", WATTS, force_update=True)
        await house.tick()
    put(WASHER, "1", WATTS)
    await house.minutes(8)
    # 2 kW for half an hour is 1 kWh.
    usual = float(house.state("sensor", "wash_usual_run_energy"))
    assert usual == pytest.approx(1.0, abs=0.05)


@pytest.mark.parametrize("silent", [True, False], ids=["silent", "control"])
async def test_lead_02_a_silent_string_does_not_accuse_the_others(
    house: House, silent: bool
) -> None:
    """A string sensor stuck at noon power does not make the dark ones look broken."""
    put = house.hass.states.async_set
    east, west = "sensor.test_string_east", "sensor.test_string_west"
    house.freezer.move_to(at("2026-06-10T16:00:10"))
    put(west, "2000", WATTS)

    def strings() -> None:
        # The sun is gone for both. Only one of the two sensors says so.
        put(east, "0", WATTS, force_update=True)
        if not silent:
            put(west, "0", WATTS, force_update=True)

    each_report(house, strings)
    await house.start({"solar_strings": [east, west]})
    await house.tick(62, seconds=120)  # over the 90 minutes that make a dead string
    assert house.state("binary_sensor", "panel_fault") == "off"
    assert "panels" not in house.hub.data.problems


# ------------------------------------------------- lead-08: sun that HECS holds back


def held_by_the_limit(hass: HomeAssistant, house: House) -> None:
    """A full battery and no way out: the panels make only what the house uses."""

    def panels() -> float:
        state = hass.states.get(LIMIT)
        stopped = state is not None and float(state.state) == 0
        house.pv = house.load if stopped else 3.0
        return 0.0

    house.extra = panels


def bent(house: House, now: float) -> float:
    """What is left of the forecast of the next hours after the live correction."""
    solar = house.hub.solar
    plain = {int(now) + 1800: 1.5, int(now) + 3600: 1.5}
    return sum(solar.live(now, plain).values()) / sum(plain.values())


async def test_lead_08_stopped_selling_does_not_bend_the_forecast(
    hass: HomeAssistant, house: House
) -> None:
    """While HECS holds the panels back, today's forecast stays what it was."""
    await sunny(hass, house)
    held_by_the_limit(hass, house)
    await house.control()
    for _ in range(6):
        prices(house, "-0.05")
        await house.minutes(5)
    assert house.hub.guard.curtail.active
    assert house.pv == 0.5
    # The sun would give 3 kW. Not one of the held back 0.5 kW readings may count.
    assert [made for _, made, _ in house.hub.solar.recent if made < 2.9] == []


async def test_lead_08_a_limit_that_is_not_back_yet_still_holds_the_sun(
    hass: HomeAssistant, house: House
) -> None:
    """Until the owner's limit is really back, little power is not little sun."""
    await sunny(hass, house)
    held_by_the_limit(hass, house)
    await house.control()
    await house.minutes(5)
    assert house.hub.guard.curtail.active

    async def refused(_entity_id: str, _value: float) -> None:
        return None

    house.hub.guard._write = refused  # type: ignore[method-assign]
    await house.control(on=False)
    await house.minutes(40)
    assert house.hub.guard.curtail.pending == 5000.0
    assert float(hass.states.get(LIMIT).state) == 0
    assert house.pv == 0.5
    now = at("2026-06-10T12:45").timestamp()
    assert [made for _, made, _ in house.hub.solar.recent if made < 2.9] == []
    assert bent(house, now) > 0.6  # with 0.5 of about 4 kW seen it falls far lower
