# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Check the same supply limit through planning, dispatch and reporting."""

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs import readings
from custom_components.hecs.core import ev, loads
from custom_components.hecs.core.planner import CHARGE
from custom_components.hecs.core.thermal import Thermal, advise

from . import test_order
from .common import FLAT, House, at, part
from .test_cars import CAR
from .test_loads import INDOOR, PUMP, add_pump, pump

car = test_order.car


@pytest.mark.parametrize("first", ["pump", "car"])
async def test_an_ev_and_a_pump_share_one_import_budget(house: House, car, first):
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.soc, house.pv, house.load = 100, 0, 0.5
    house.battery = (
        0.0  # no inverter in this scenario, including in the simulated meter
    )
    order = ["car", "pump"] if first == "car" else ["pump", "car"]
    await house.start(
        {"plan": FLAT, "spare_order": order, "import_limit": 3.0, "has_battery": False},
        [part("car", "car", "Test car", CAR), pump(kw=1)],
    )
    await house.control()
    hub = house.hub
    assert hub.data.meters.grid_in == pytest.approx(house.load)
    hub.cars["car"].mode = ev.CHEAP
    hub.loads["pump"].mode = loads.CHEAP
    hub.data.cheap = True
    now = dt_util.now()
    await hub._act(now.timestamp(), now, hub.data.meters, hub.data)
    await house.hass.async_block_till_done()
    assert car.on
    started = house.hass.states.is_state(PUMP, "on")
    assert started is (first == "pump")
    assert house.load + car.kw() + int(started) <= 3.0


async def test_inverter_reserves_an_unconfirmed_start(house: House):
    await add_pump(house)
    house.load, house.pv = 0.5, 0
    await house.start({"import_limit": 4.0}, [pump(kw=2)])
    hub = house.hub
    state = hub.loads["pump"].control
    meters = hub.data.meters
    before = hub.battery_room(CHARGE, meters)
    assert before > 2
    assert state.decide(loads.CHEAP, 10, False, 0, cheap=True).on
    assert hub.battery_room(CHARGE, meters) == pytest.approx(before - 2)
    state.observe(131, False)
    assert not state.ours
    assert hub.battery_room(CHARGE, meters) == pytest.approx(before)


async def test_pump_runtime_needs_motor_power_when_metered(house: House):
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T11:00"))
    meter = "sensor.test_motor_power"
    set_state = house.hass.states.async_set
    set_state(meter, "0", {"unit_of_measurement": "W"})
    await house.start(parts=[pump(power=meter, daily_minutes=240)])
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(3)
    load = house.hub.loads["pump"]
    assert load.is_on
    assert load.control.minutes_today == 0
    assert (
        house.attributes("sensor", "pump_load_status")["pump_power_confirmed"] is False
    )
    set_state(meter, "840", {"unit_of_measurement": "W"})
    await house.minutes(3)
    minutes = load.control.minutes_today
    assert 2 <= minutes <= 3
    set_state(meter, "unavailable")
    await house.minutes(2)
    assert load.control.minutes_today == minutes
    assert "unconfirmed" in house.hub.data.problems["load_pump"]
    assert house.hass.states.is_state(PUMP, "on")


async def test_only_recent_room_readings_count(house: House):
    set_state = house.hass.states.async_set
    set_state(INDOOR, "31")
    house.freezer.move_to(dt_util.now() + timedelta(hours=2))
    assert readings.average_temperature(house.hass, [INDOOR]) is None
    set_state("sensor.other_room", "20")
    assert readings.average_temperature(house.hass, [INDOOR, "sensor.other_room"]) == 20
    set_state(INDOOR, "32", {"restored": True})
    assert readings.average_temperature(house.hass, [INDOOR]) is None


async def test_export_price_alone_triggers_replanning(house: House, monkeypatch):
    await house.start({"plan": FLAT})
    hub = house.hub
    here = dt_util.now()
    hub._prices(here, hub.data)
    hub._replan = False
    before = hub.data.sell
    monkeypatch.setattr(
        type(hub.tariff), "export_price", lambda _self, _here: before + 0.1
    )
    hub._prices(here, hub.data)
    assert hub._replan


def test_run_now_waits_for_physical_capacity_without_taking_ownership():
    state = loads.LoadController(loads.LoadSpec("pump", "Pump", 2))
    state.run_for(100, 10)
    assert state.decide(loads.OFF, 101, False, 0, room_kw=1.9).on is None
    assert not state.ours
    assert state.decide(loads.OFF, 102, False, 0, room_kw=2).on


def test_stable_house_rejects_poor_forecasts_across_restart():
    model = Thermal()
    for _ in range(64):
        assert model.learn_idle(21, 21, 35, 0.6, 0.5)
    assert model.skill.n == 64
    assert model.skill.get(0.0) < 0
    assert not model.ready
    restored = Thermal()
    restored.load(model.dump())
    assert restored.skill.n == model.skill.n
    assert not restored.ready


def test_preconditioning_must_keep_enough_heat_or_cooling_to_pay():
    # Rapid heat exchange makes most of the apparent price spread disappear.
    model = Thermal(n=100, k=0.48)
    advice = advise(
        model,
        cooling=True,
        t_in=24,
        comfort=25,
        pre_target=23.6,
        weather=[(27.5, 0)] * 8,
        prices=[0.30] * 3 + [0.42] * 5,
        surplus_kw=0,
        ac_kw=3,
        step_h=0.5,
    )
    assert advice.action == "idle"
    assert "would last" in advice.reason
