# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An optional sensor says the grid is off."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import support

from . import test_car_limit as car_limit
from .common import FLAT, House, at, part
from .test_car_limit import LIMIT, LimitCharger
from .test_cars import CAR, POWER, SWITCH, Charger, choose
from .test_cars import begin as car_begin
from .test_config_flow import settings
from .test_loads import PUMP, add_pump, device, pump, set_mode

GRID_SENSOR = "binary_sensor.test_grid_ok"
OPTIONS = {"grid_sensor": GRID_SENSOR, "grid_off_state": "off"}
WHY = "Waiting: the grid is off"


@pytest.fixture
async def car(house: House) -> Charger:
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


async def grid(house: House, state: str) -> None:
    house.hass.states.async_set(GRID_SENSOR, state)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def begin(
    house: House,
    parts: list[Any],
    *,
    state: str = "on",
    control: bool = True,
    **options: Any,
) -> None:
    house.freezer.move_to(at("2026-06-10T11:00:10"))
    house.soc = 100
    house.hass.states.async_set(GRID_SENSOR, state)
    await house.start({"plan": FLAT, **OPTIONS, **options}, parts)
    if control:
        await house.control()


def the_car() -> Any:
    return part("car", "car", "Test car", CAR)


def car_status(house: House) -> str:
    return house.state("sensor", "car_car_status")


def pump_status(house: House) -> str:
    return house.state("sensor", "pump_load_status")


async def test_a_charge_hecs_started_stops_and_starts_again(
    house: House, car: Charger
) -> None:
    house.pv = 5.0
    await begin(house, [the_car()])
    await house.minutes(6)
    assert car.on
    await grid(house, "off")
    await house.tick()
    assert not car.on
    assert car_status(house) == WHY
    assert house.state("sensor", "why").startswith(WHY)
    count = len(car.said())
    await house.minutes(20)
    assert len(car.said()) == count
    await grid(house, "on")
    await house.minutes(4)
    assert not car.on  # it has not held for long enough
    await house.minutes(10)
    assert car.on
    assert not house.state("sensor", "why").startswith(WHY)


async def test_charge_now_waits_for_the_grid(house: House, car: Charger) -> None:
    house.pv = 0.0
    await begin(house, [the_car()], state="off")
    await house.call("button.press", house.entity("button", "car_charge_now"))
    await house.minutes(10)
    assert car.said() == []
    assert car_status(house) == WHY
    await grid(house, "on")
    await house.minutes(7)
    assert car.on


async def test_a_charge_somebody_else_started_is_left_alone(
    house: House, car: Charger
) -> None:
    await begin(house, [the_car()])
    await choose(house, "off")
    await house.call("input_boolean.turn_on", SWITCH)
    await choose(house, "solar")
    house.calls.clear()
    await grid(house, "off")
    await house.minutes(10)
    assert car.said() == []
    assert car.on
    assert "else" in car_status(house).lower()


@pytest.mark.parametrize("state", ["unknown", "unavailable"])
async def test_no_answer_changes_nothing_and_is_reported(
    house: House, car: Charger, state: str
) -> None:
    house.pv = 5.0
    await begin(house, [the_car()])
    await house.minutes(6)
    assert car.on
    count = len(car.said())
    await grid(house, state)
    await house.minutes(10)
    assert "grid_sensor" not in house.hub.data.problems
    await house.minutes(7)
    assert car.on
    assert len(car.said()) == count
    assert "gives no answer" in house.hub.data.problems["grid_sensor"]
    await grid(house, "on")
    await house.tick()
    assert "grid_sensor" not in house.hub.data.problems


async def test_a_load_hecs_started_finishes_its_shortest_run(house: House) -> None:
    await add_pump(house)
    house.pv = 4.0
    await begin(house, [pump()])
    await house.minutes(5)
    assert house.hass.states.is_state(PUMP, "on")
    await grid(house, "off")
    await house.tick()
    assert house.hass.states.is_state(PUMP, "on")
    assert pump_status(house) == "The grid is off. Finishing its shortest run"
    await house.minutes(15)
    assert house.hass.states.is_state(PUMP, "off")
    assert pump_status(house) == WHY
    await house.minutes(30)
    assert house.hass.states.is_state(PUMP, "off")
    await grid(house, "on")
    await house.minutes(20)
    assert house.hass.states.is_state(PUMP, "on")


async def test_a_load_switched_on_by_hand_is_left_on(house: House) -> None:
    await add_pump(house)
    await begin(house, [pump()])
    await house.call("input_boolean.turn_on", PUMP)
    house.calls.clear()
    await grid(house, "off")
    await house.minutes(30)
    assert house.sent() == []
    assert pump_status(house) == "Switched on by hand, so leaving it on"


async def test_a_run_asked_for_waits(house: House) -> None:
    await add_pump(house)
    await begin(house, [pump()], state="off")
    await house.call(
        "hecs.run_load",
        device_id=device(house, "pump"),
        minutes=60,
    )
    await house.minutes(10)
    assert house.sent() == []
    assert pump_status(house) == WHY
    await grid(house, "on")
    await house.minutes(7)
    assert house.hass.states.is_state(PUMP, "on")


async def test_nothing_is_booked_while_the_grid_is_off(house: House) -> None:
    await add_pump(house)
    await begin(house, [pump(daily_minutes=180)])
    await set_mode(house, "smart")
    await house.tick()
    assert house.hub.bookings
    await grid(house, "off")
    await house.tick(2)
    assert house.hub.bookings == {}
    assert house.hub.loads["pump"].next_start is None
    await grid(house, "on")
    await house.minutes(7)
    assert house.hub.bookings


async def test_the_outage_is_remembered_over_a_restart(
    house: House, car: Charger
) -> None:
    house.pv = 5.0
    await begin(house, [the_car()], state="off")
    await house.tick()
    assert house.entry
    await grid(house, "unavailable")
    assert await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(10)
    assert car.said() == []
    assert car_status(house) == WHY


async def test_watch_only_says_the_grid_is_off_and_sends_nothing(
    house: House, car: Charger
) -> None:
    house.hass.states.async_set(PUMP, "off")
    house.pv = 5.0
    await begin(house, [the_car(), pump()], state="off", control=False, watch_only=True)
    house.calls.clear()
    await house.minutes(10)
    assert house.written() == []
    assert car_status(house) == "Watching only: the grid is off"
    assert pump_status(house) == "Watching only: the grid is off"


async def test_the_sensor_can_say_on_for_an_outage(house: House, car: Charger) -> None:
    house.pv = 5.0
    await begin(house, [the_car()], state="off", grid_off_state="on")
    await house.minutes(6)
    assert car.on
    await grid(house, "on")
    await house.tick()
    assert not car.on


async def test_without_the_option_the_sensor_is_not_looked_at(
    house: House, car: Charger
) -> None:
    house.pv = 5.0
    house.freezer.move_to(at("2026-06-10T11:00:10"))
    house.hass.states.async_set(GRID_SENSOR, "off")
    await house.start({"plan": FLAT}, [the_car()])
    await house.control()
    await house.minutes(6)
    assert car.on
    assert WHY not in house.state("sensor", "why")
    assert "grid_sensor" not in house.hub.data.problems
    assert house.hub.grid.entity is None


async def test_without_meters_the_charge_still_stops(
    house: House, car: Charger
) -> None:
    house.pv = 5.0
    await begin(house, [the_car()])
    await house.minutes(6)
    assert car.on
    report = house.report

    def blind(seconds: float = 0.0) -> None:
        report(seconds)
        house.hass.states.async_set("sensor.test_grid_power", "unavailable")

    house.report = blind  # type: ignore[method-assign]
    await grid(house, "off")
    await house.tick(2)
    assert not house.hub.data.ok
    assert not car.on
    assert car_status(house) == WHY
    assert house.state("sensor", "why").startswith(WHY)


async def test_a_car_limit_is_not_raised_in_an_outage(house: House) -> None:
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    house.hass.states.async_set(GRID_SENSOR, "off")
    await car_begin(
        house, "2026-06-10T20:00", limit_entity=LIMIT, options=dict(OPTIONS)
    )
    await car_limit.target(house, 92)
    await house.minutes(5)
    assert car_limit.writes(house) == []
    await grid(house, "on")
    await house.minutes(8)
    assert car_limit.writes(house) == [95.0]
    await grid(house, "off")
    await house.minutes(5)
    assert car_limit.writes(house)[-1] == 80.0  # the owner's own limit again


async def test_the_sensor_is_chosen_in_the_settings(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(GRID_SENSOR, "on")
    await house.start({"plan": FLAT})
    entry = house.entry
    assert entry
    walk = await (await settings(hass, entry)).choose("init", "house")
    assert "grid_sensor" not in walk.offered()
    assert "grid_off_state" not in walk.offered()
    await walk.answer("house", grid_sensor=GRID_SENSOR)
    assert walk.errors == {"grid_off_state": "grid_state_needed"}
    await walk.answer("house", grid_sensor=GRID_SENSOR, grid_off_state="Islanded")
    assert walk.errors == {"grid_off_state": "grid_state_on_off"}
    await walk.answer("house", grid_sensor=GRID_SENSOR, grid_off_state="off")
    assert walk.done
    assert entry.options["grid_sensor"] == GRID_SENSOR
    assert entry.options["grid_off_state"] == "off"


async def test_without_meters_a_load_hecs_started_still_stops(house: House) -> None:
    await add_pump(house)
    house.pv = 4.0
    await begin(house, [pump()])
    await house.minutes(20)
    assert house.hass.states.is_state(PUMP, "on")
    report = house.report

    def blind(seconds: float = 0.0) -> None:
        report(seconds)
        house.hass.states.async_set("sensor.test_grid_power", "unavailable")

    house.report = blind  # type: ignore[method-assign]
    await grid(house, "off")
    await house.tick(2)
    assert not house.hub.data.ok
    assert house.hass.states.is_state(PUMP, "off")
    assert pump_status(house) == WHY


async def test_a_load_hecs_cannot_switch_says_the_grid_is_off(house: House) -> None:
    meter = "sensor.test_pump_power"
    house.freezer.move_to(at("2026-06-10T11:00:00"))
    house.hass.states.async_set(meter, "0", {"unit_of_measurement": "W"})
    await begin(house, [pump(entity=None, power=meter)], state="off")
    await house.tick()
    assert "the grid is off" in pump_status(house).lower()


def moving_car(house: House) -> list[str]:
    """Let a test say where the car is."""
    where = ["home"]
    report = house.report

    def told(seconds: float = 0.0) -> None:
        report(seconds)
        house.hass.states.async_set(CAR["tracker"], where[0])

    house.report = told  # type: ignore[method-assign]
    return where


@pytest.mark.parametrize("plugs_in", [True, False])
async def test_our_switch_left_on_is_turned_off_in_an_outage(
    house: House, car: Charger, plugs_in: bool
) -> None:
    where = moving_car(house)
    house.pv = 5.0
    await begin(house, [the_car()])
    await house.minutes(6)
    assert car.on
    where[0], car.plugged = "not_home", False  # drives off, the switch stays on
    await house.minutes(5)
    await grid(house, "off")
    where[0], car.plugged = "home", plugs_in
    await house.minutes(10)
    assert not car.on


async def test_a_charger_slow_to_stop_is_still_ours(house: House, car: Charger) -> None:
    house.pv = 5.0
    await begin(house, [the_car()])
    await house.minutes(6)
    car.stuck_on = True  # goes on drawing after it is told to stop
    await grid(house, "off")
    for _ in range(8):
        await house.tick()
        assert car_status(house) == WHY


async def test_an_outage_does_not_hide_a_charger_fault(
    house: House, car: Charger
) -> None:
    house.pv = 5.0
    await begin(house, [the_car()])
    await house.minutes(6)
    report = house.report

    def quiet_meter(seconds: float = 0.0) -> None:
        report(seconds)
        house.hass.states.async_set(POWER, "unavailable")

    house.report = quiet_meter  # type: ignore[method-assign]
    await house.tick(2)
    assert house.hub.cars["car"].control.power_fault
    await grid(house, "off")
    await house.tick(5)
    assert car_status(house) == "Check charger power and reconnect the car"


async def test_a_silent_sensor_in_an_outage_says_hecs_still_waits(
    house: House, car: Charger
) -> None:
    await begin(house, [the_car()], state="off")
    await grid(house, "unavailable")
    await house.minutes(17)
    assert "still waits" in house.hub.data.problems["grid_sensor"]
    told = support.report(house.hub, "0")
    assert "grid_sensor" in str(told)
    assert GRID_SENSOR not in str(told)


async def test_the_settings_refuse_no_answer_and_can_be_emptied(
    hass: HomeAssistant, house: House
) -> None:
    hass.states.async_set(GRID_SENSOR, "on")
    await house.start({"plan": FLAT, **OPTIONS})
    entry = house.entry
    assert entry
    walk = await (await settings(hass, entry)).choose("init", "house")
    await walk.answer(
        "house", grid_sensor="sensor.test_grid_word", grid_off_state="unavailable"
    )
    assert walk.errors == {"grid_off_state": "grid_state_needed"}
    await walk.answer("house", grid_sensor=None, grid_off_state=None)
    assert walk.done
    assert "grid_sensor" not in entry.options
    assert "grid_off_state" not in entry.options


async def test_without_meters_somebody_elses_charge_keeps_its_words(
    house: House, car: Charger
) -> None:
    await begin(house, [the_car()])
    await choose(house, "off")
    await house.call("input_boolean.turn_on", SWITCH)
    await choose(house, "solar")
    report = house.report

    def blind(seconds: float = 0.0) -> None:
        report(seconds)
        house.hass.states.async_set("sensor.test_grid_power", "unavailable")

    house.report = blind  # type: ignore[method-assign]
    await grid(house, "off")
    await house.tick(3)
    assert car.on
    assert "else" in car_status(house).lower()
