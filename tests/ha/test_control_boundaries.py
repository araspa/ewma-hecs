# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Control limits that can change between planning and sending the next order."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .common import (
    CHARGE_POWER,
    CHARGING,
    FLAT,
    FRONIUS,
    GRID,
    HOLDING,
    NORMAL,
    SELLING,
    House,
    at,
    part,
)
from .test_selftest import modes, press, ready


async def test_charge_car_service_refuses_a_read_only_car(house: House) -> None:
    """The service must not change the target or mode when a car cannot start."""
    entry = await house.start(
        {"plan": FLAT}, [part("car", "car", "Parked", {"name": "Parked"})]
    )
    await house.control()
    device = next(
        d.id
        for d in dr.async_entries_for_config_entry(
            dr.async_get(house.hass), entry.entry_id
        )
        if ("hecs", f"{entry.entry_id}_car") in d.identifiers
    )
    car = house.hub.cars["car"]
    before = car.mode, car.target_soc
    with pytest.raises(HomeAssistantError, match="cannot start"):
        await house.call("hecs.charge_car", device_id=device, target=95)
    assert (car.mode, car.target_soc) == before


async def test_grid_meter_counts_a_load_outside_the_house_sensor(house: House) -> None:
    """A 2 kW separate load is visible at the grid meter. It still uses grid room."""
    house.hass.states.async_set(
        "sensor.partial_load", "1000", {"unit_of_measurement": "W"}
    )
    house.extra = lambda: 2.0
    await ready(house, {"load_power": ["sensor.partial_load"], "import_limit": 6})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=5)
    await house.tick()
    assert float(house.hass.states.get(CHARGE_POWER).state) == 3000


async def test_restarted_partial_test_cannot_start_trial(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await press(house, "try_control")
    await house.minutes(2)
    assert house.hub.guard.selftest.results[0].result == "passed"
    assert house.hub.guard.selftest.active
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await house.minutes(3)
    assert house.mode == NORMAL
    assert not house.hub.control
    assert house.hub.guard.trial_until is None
    assert house.state("sensor", "control_test") == "unclear"


async def test_expired_trial_cannot_dispatch_one_last_charge(house: House) -> None:
    await ready(house)
    await press(house, "try_control")
    await house.minutes(15)
    assert house.hub.control
    house.calls.clear()
    house.hub.guard.trial_until = dt_util.utcnow().timestamp()
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.tick()
    assert not house.hub.control
    assert CHARGING not in modes(house)


async def test_test_cannot_sell_after_permission_revoked(house: House) -> None:
    await ready(house)
    control = house.entity("switch", "battery_export")
    await house.call("switch.turn_on", control)
    await press(house, "test_control")
    await house.minutes(1)
    await house.call("switch.turn_off", control)
    await house.minutes(10)
    assert SELLING not in modes(house)
    assert house.mode == NORMAL


async def test_test_does_not_ignore_the_grid_limit(house: House) -> None:
    await ready(house, {"import_limit": 1.5})
    await press(house, "try_control")
    await house.minutes(10)
    assert CHARGING not in modes(house)
    assert not house.hub.control
    assert house.state("sensor", "control_test") == "unclear"


async def test_small_loss_of_grid_room_reduces_charging_now(house: House) -> None:
    await ready(house, {"import_limit": 6})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=5)
    await house.minutes(3)
    assert float(house.hass.states.get(CHARGE_POWER).state) == 5000
    house.load = 1.4
    await house.tick()
    assert float(house.hass.states.get(CHARGE_POWER).state) == 4600


async def test_a_stale_phase_cannot_hide_behind_a_fresh_one(
    hass: HomeAssistant, house: House
) -> None:
    second = "sensor.second_grid_phase"
    watts = {"unit_of_measurement": "W"}
    hass.states.async_set(second, "1000", watts)
    await house.start({"plan": FLAT, "grid_power": [GRID, second]})
    await house.minutes(17)
    assert "stale_grid" in house.hub.data.problems
    assert not house.hub.data.ok
    assert house.hub.data.meters.grid_in is None
    hass.states.async_set(second, "900", watts)
    await house.tick()
    assert house.hub.data.ok


async def test_two_simultaneous_cars_share_the_same_grid_limit(
    hass: HomeAssistant, house: House
) -> None:
    requested: list[float] = []

    async def record(call: ServiceCall) -> None:
        requested.append(float(call.data["amps"]) * 0.23)

    hass.services.async_register("test_charger", "go", record)

    def charger(key: str) -> Any:
        hass.states.async_set(f"sensor.{key}_plug", "connected")
        hass.states.async_set(f"device_tracker.{key}", "home")
        data = {
            "name": key,
            "tracker": f"device_tracker.{key}",
            "plugged": f"sensor.{key}_plug",
            "start_actions": [
                {"action": "test_charger.go", "data": {"amps": "{{ amps }}"}}
            ],
            "stop_actions": [{"action": "test_charger.go", "data": {"amps": 0}}],
            "max_amps": 32,
            "volts": 230,
        }
        return part("car", key, key, data)

    house.load = 0.5
    house.battery = 0.0  # the simulator's default battery would mask the house load
    await house.start(
        {"plan": FLAT, "has_battery": False, "import_limit": 10},
        [charger("one"), charger("two")],
    )
    await house.control()
    for car in house.hub.cars.values():
        car.charge_now()
    await house.tick()
    assert len(requested) == 2
    assert sum(requested) + house.load <= 10
    assert sum(requested) + house.load > 9.7


async def test_jump_to_target_releases_manual_charge_now(house: House) -> None:
    await ready(house)
    await house.control()
    await house.call("hecs.charge_battery", target=70, power=3)
    await house.tick()
    assert house.mode == CHARGING
    house.soc = 70.2
    await house.tick()
    assert house.hub.guard.jump.doubted
    assert house.hub.data.meters.soc < 60
    assert house.hub.override is None
    assert house.mode == NORMAL
    await house.minutes(1)
    assert house.mode == NORMAL


@pytest.mark.parametrize(("floor", "reported"), [(10, 5), (50, 45)])
async def test_jump_below_sale_floor_stops_selling_now(
    house: House, sky: Any, floor: int, reported: int
) -> None:
    house.soc = 100
    house.pv, house.load = 2.0, 1.0
    plan = {**FLAT, "export_rate": 2.0, "base_rate": 0.1}
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": plan, "export_limit": 3})
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.minutes(8)
    assert house.mode == SELLING
    # A pending sale might have promised a higher finish than the reserve.
    house.hub.battery.target_soc = floor
    house.soc = reported
    await house.tick()
    assert house.hub.guard.jump.doubted
    assert house.mode == NORMAL
    await house.minutes(1)
    assert house.mode != SELLING


async def test_jump_below_owner_reserve_blocks_house_discharge(house: House) -> None:
    house.soc = 90
    await ready(house)
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=30)
    await house.minutes(8)
    assert house.mode == NORMAL
    house.soc = 20
    await house.tick()
    assert house.hub.guard.jump.doubted
    assert house.mode == HOLDING
