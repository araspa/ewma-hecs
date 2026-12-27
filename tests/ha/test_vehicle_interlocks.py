# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Home charging interlocks using only simulated equipment."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs import readings
from custom_components.hecs.core import ev, planner
from custom_components.hecs.foresight import Foresight
from custom_components.hecs.sensor import _home_charge_power

from . import test_cars, test_morning_transfer
from .test_cars import AMPS, CAR, LEVEL, PLUG, POWER, TRACKER, begin
from .test_morning_transfer import setup_hub

car = test_cars.car
parked = test_morning_transfer.parked


async def setup_vehicle(hass, house):
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T12:00", "solar", tracker=TRACKER)
    house.calls.clear()
    return house.hub.cars["car"]


@pytest.mark.parametrize("location", ["home", "not_home", "unknown"])
async def test_four_hour_old_plug_must_not_authorise_start(hass, house, car, location):
    vehicle = await setup_vehicle(hass, house)
    house.freezer.move_to(dt_util.now() + timedelta(hours=4))
    hass.states.async_set(TRACKER, location)
    now = dt_util.now().timestamp()
    vehicle.read(now)
    age = readings.age(hass, [PLUG])
    assert age is not None
    assert age >= 14400
    with pytest.raises(HomeAssistantError):
        await house.hub.async_charge_car(vehicle.key, 95)
    await house.hub._run_car(now, vehicle, ev.SiteState(now, 0, 0), 0, False, 0, 0)
    await hass.async_block_till_done()
    assert not vehicle.can_start
    assert not car.on
    assert not car.said()


@pytest.mark.parametrize(
    ("location", "plug"),
    [("not_home", "on"), ("unknown", "on"), ("home", "off"), ("home", "on")],
)
async def test_public_power_must_never_reach_home_balance(
    hass, house, car, location, plug
):
    vehicle = await setup_vehicle(hass, house)
    hass.states.async_set(TRACKER, location)
    hass.states.async_set(PLUG, plug)
    hass.states.async_set(POWER, "180000", {"unit_of_measurement": "W"})
    state = vehicle.read(dt_util.now().timestamp())
    displayed = _home_charge_power(vehicle)
    assert (state.home_kw, displayed) in [(0, None), (0, 0)], (state.home_kw, displayed)


@pytest.mark.parametrize("mode", [ev.CHEAP, ev.SMART, ev.SOLAR])
async def test_do_not_adopt_existing_manual_session(hass, house, car, mode):
    vehicle = await setup_vehicle(hass, house)
    controller = ev.CarController(vehicle.control.spec)
    manual = ev.CarState(True, True, kw=1.38, soc=40, home=True, tracked=True)
    site = ev.SiteState(1200, 0, 1.38)
    command = controller.decide(mode, manual, site, 0, cheap=True, booked=True)
    adopted = controller.ours
    later = controller.decide(
        ev.OFF, manual, replace(site, ts=1300), 0, cheap=False, booked=False
    )
    assert command.on is None
    assert not adopted
    assert later.on is None


async def test_device_minimum_must_never_raise_budget(hass, house, car):
    vehicle = await setup_vehicle(hass, house)
    vehicle.read(dt_util.now().timestamp())
    old = hass.states.get(AMPS)
    hass.states.async_set(AMPS, old.state, {**old.attributes, "min": 16, "max": 32})
    vehicle.command = ev.CarCommand(True, 6, "bounded test")
    await vehicle.apply(dt_util.now().timestamp(), Context())
    await hass.async_block_till_done()
    assert not car.on
    assert not car.said()


@pytest.mark.parametrize("silent", [PLUG, LEVEL])
async def test_silent_ev_sensor_blocks_automatic_top_up(house, parked, silent):
    await setup_hub(house)
    hass = house.hass
    previous = hass.states.get(silent)
    when = dt_util.now()
    house.freezer.move_to(when - timedelta(hours=4))
    hass.states.async_remove(silent)
    hass.states.async_set(silent, previous.state, dict(previous.attributes))
    house.freezer.move_to(when)

    def partial_report(seconds=0):
        parked.report(seconds)
        hass.states.async_set(CAR["tracker"], "home")
        hass.states.async_set(
            CAR["power"], str(parked.kw() * 1000), {"unit_of_measurement": "W"}
        )
        if silent != PLUG:
            hass.states.async_set(PLUG, "on")
        if silent != LEVEL:
            hass.states.async_set(LEVEL, str(parked.soc), {"unit_of_measurement": "%"})

    house.report = partial_report
    await house.minutes(3)
    age = readings.age(hass, [silent])
    assert age is not None
    assert age > 14400
    assert not parked.on, (silent, age, parked.said(), house.hub.cars["car"].command)


async def test_recheck_interrupted_charge_at_deadline(house, parked):
    await setup_hub(house)
    await house.minutes(3)
    assert parked.on
    assert house.hub._morning_active == "car"
    house.calls.clear()
    report = house.report

    def gap(seconds=0):
        report(seconds)
        house.hass.states.async_set(CAR["tracker"], "unknown")

    house.report = gap
    await house.minutes(0.5)
    assert not parked.said(), parked.said()
    house.report = report
    await house.minutes(2.5)
    assert dt_util.now().hour == 5
    assert house.hub.cars["car"].state.location_ok
    assert not parked.on, (dt_util.now(), parked.said(), house.hub.cars["car"].command)


def test_no_premature_goal():
    now = datetime(2026, 6, 1, 12, tzinfo=UTC)
    slots = [
        planner.Slot(now + timedelta(minutes=30 * i), 0.5, 0, 0, 0.55, 0)
        for i in range(72)
    ]
    assert Foresight.goal_slot(slots, now + timedelta(hours=48)) is None


@pytest.mark.parametrize("mode", [ev.SOLAR, ev.CHEAP])
async def test_evening_is_a_separate_opt_in_and_stops_at_deadline(house, parked, mode):
    house.freezer.move_to(dt_util.now().replace(hour=22, minute=54))
    house.soc = 92  # the night, the reserve and the small surplus, with some over
    await setup_hub(house)
    await house.call("switch.turn_off", house.entity("switch", "car_morning_solar"))
    assert house.state("switch", "car_evening_solar") == "off"
    house.hub.cars["car"].mode = mode
    await house.call("switch.turn_on", house.entity("switch", "car_evening_solar"))
    await house.minutes(3)
    assert parked.on, house.hub.cars["car"].command
    assert "Evening" in house.hub.cars["car"].command.reason
    await house.minutes(2)
    assert dt_util.now().hour == 23
    assert not parked.on
    assert house.hub._morning_active is None


@pytest.mark.parametrize(("soc", "charges"), [(85, False), (91, True)])
async def test_evening_keeps_the_small_surplus_for_the_house(
    house, parked, soc, charges
):
    """At 85% the car could only charge by using the 5% kept for the house."""
    house.freezer.move_to(dt_util.now().replace(hour=22, minute=54))
    house.soc = soc
    await setup_hub(house)
    await house.call("switch.turn_on", house.entity("switch", "car_evening_solar"))
    await house.minutes(3)
    assert parked.on is charges, house.hub.cars["car"].command


async def test_evening_preview_cannot_authorise_control(house, parked):
    house.freezer.move_to(dt_util.now().replace(hour=22, minute=54))
    house.soc = 92  # the night, the reserve and the small surplus, with some over
    await setup_hub(house, watch=True)
    await house.call("switch.turn_on", house.entity("switch", "car_evening_solar"))
    await house.minutes(1)
    assert "this evening" in house.hub.cars["car"].command.reason
    # A preview cannot prime the start timer. At 22:59 it's too late.
    await house.minutes(2)
    assert "Too little spare power or time" in house.hub.cars["car"].command.reason
    assert not parked.said()
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": False}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert not house.hub.evening_solar
    assert not parked.said()


async def test_evening_conserves_storage_when_refill_is_uncertain(house, parked):
    house.freezer.move_to(dt_util.now().replace(hour=19, minute=0))
    await setup_hub(house)
    await house.call("switch.turn_on", house.entity("switch", "car_evening_solar"))
    await house.minutes(3)
    assert not parked.on
    assert not parked.said()
