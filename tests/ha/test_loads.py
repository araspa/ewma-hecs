# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Pool pumps, hot water, air-con and appliances."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.hecs import readings
from custom_components.hecs.const import DOMAIN

from .common import House, at, part

PUMP = "input_boolean.test_pump"
CLIMATE = "climate.test_air"
INDOOR = "sensor.test_indoor"


async def add_pump(house: House) -> None:
    """Something to switch that uses 1 kW."""
    assert await async_setup_component(
        house.hass, "input_boolean", {"input_boolean": {"test_pump": {}}}
    )
    house.extra = lambda: 1.0 if house.hass.states.is_state(PUMP, "on") else 0.0


def pump(**data: Any) -> Any:
    """A pool pump."""
    return part(
        "load",
        "pump",
        "Test pump",
        {"name": "Test pump", "kind": "pool", "entity": PUMP, "kw": 1.0, **data},
    )


async def set_mode(house: House, mode: str, key: str = "pump") -> None:
    """Pick a mode on the dashboard."""
    await house.call(
        "select.select_option", house.entity("select", f"{key}_load_mode"), option=mode
    )


def device(house: House, key: str) -> str:
    """The device of a load or car."""
    assert house.entry
    registry = dr.async_get(house.hass)
    wanted = (DOMAIN, f"{house.entry.entry_id}_{key}")
    (found,) = [
        d
        for d in dr.async_entries_for_config_entry(registry, house.entry.entry_id)
        if wanted in d.identifiers
    ]
    return found.id


async def test_pump_runs_on_spare_sun_and_stops(house: House) -> None:
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc = 100
    house.pv = 0.6
    await house.start(parts=[pump()])
    await house.control()
    await house.minutes(20)
    assert house.sent() == []
    assert house.state("sensor", "pump_load_status") == "Waiting for spare sun"
    house.pv = 3.0
    await house.minutes(4)
    assert house.sent() == [("input_boolean.turn_on", {"entity_id": PUMP})]
    assert house.state("sensor", "pump_load_status") == "Running on spare sun"
    house.pv = 0.0
    await house.minutes(4)
    assert house.hass.states.is_state(PUMP, "on")  # it may only be a cloud
    await house.minutes(15)
    assert house.hass.states.is_state(PUMP, "off")
    assert 15 <= float(house.state("sensor", "pump_minutes_today")) <= 25


async def test_watch_only_never_switches(house: House) -> None:
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.pv, house.soc = 4.0, 100
    await house.start(parts=[pump()])
    await house.minutes(10)
    assert house.sent() == []
    assert "control is off" in house.state("sensor", "pump_load_status")


async def test_watch_only_says_it_is_only_watching(house: House) -> None:
    """In Watch only the status says so, and what HECS would have done."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.pv, house.soc = 4.0, 100
    await house.start({"watch_only": True}, [pump()])
    await house.minutes(10)
    assert house.sent() == []
    status = house.state("sensor", "pump_load_status")
    assert status == "Watching only: spare sun could run it now"
    await house.call("input_boolean.turn_on", PUMP)
    house.calls.clear()
    await house.minutes(2)
    status = house.state("sensor", "pump_load_status")
    assert status == "Watching only: running, 1.0 kW"
    assert house.sent() == []


@pytest.mark.parametrize(
    ("entity_id", "state", "home"),
    [
        ("person.someone", "home", True),
        ("person.someone", "Work", False),
        ("person.someone", "not_home", False),
        ("device_tracker.phone", "Gym", False),
        ("zone.home", "0", False),
        ("zone.home", "2", True),
        ("group.family", "home", True),
        ("group.family", "not_home", False),
    ],
)
async def test_who_is_home(
    hass: HomeAssistant, entity_id: str, state: str, home: bool
) -> None:
    """A person in another zone is away, not at home."""
    hass.states.async_set(entity_id, state)
    assert readings.on(hass, entity_id) is home


async def test_smart_mode_gets_its_minutes_in_the_cheap_time(house: House) -> None:
    await add_pump(house)
    await house.start(
        {"has_solar": False, "has_battery": False}, [pump(daily_minutes=120)]
    )
    await house.control()
    await set_mode(house, "smart")
    await house.tick(170, seconds=100)  # up to about 05:45
    assert house.hass.states.is_state(PUMP, "off")
    assert 115 <= float(house.state("sensor", "pump_minutes_today")) <= 130
    await house.tick(60, seconds=100)
    assert len(house.sent("input_boolean.turn_on")) <= 2


async def test_allowed_hours_are_kept(house: House) -> None:
    await add_pump(house)
    await house.start(parts=[pump(**{"from": "09:00", "to": "17:00"})])
    await house.control()
    await set_mode(house, "cheap")
    await house.minutes(10)
    assert house.sent() == []
    assert "allowed hours" in house.state("sensor", "pump_load_status")


async def test_a_person_wins(house: House) -> None:
    """Switched off by hand stays off. Switched on by hand stays on."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.pv, house.soc = 4.0, 100
    await house.start(parts=[pump()])
    await house.control()
    await house.minutes(5)
    assert house.hass.states.is_state(PUMP, "on")
    await house.call("input_boolean.turn_off", PUMP)
    house.calls.clear()
    await house.minutes(30)
    assert house.sent() == []
    assert "by hand" in house.state("sensor", "pump_load_status")
    house.pv = 0.0
    await house.jump(at("2026-06-11T00:01"))  # a new day, a new chance
    await house.call("input_boolean.turn_on", PUMP)
    house.calls.clear()
    await house.minutes(30)
    assert house.sent() == []


async def test_run_now(house: House) -> None:
    await add_pump(house)
    await house.start(parts=[pump(daily_minutes=60)])
    with pytest.raises(HomeAssistantError, match="control first"):
        await house.call("hecs.run_load", device_id=device(house, "pump"))
    await house.control()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=20)
    await house.tick()
    assert house.hass.states.is_state(PUMP, "on")
    await house.minutes(21)
    assert house.hass.states.is_state(PUMP, "off")
    await house.call("button.press", house.entity("button", "pump_run_now"))
    await house.tick()
    assert house.hass.states.is_state(PUMP, "on")
    await house.call("hecs.back_to_auto")
    await house.minutes(20)
    assert house.hass.states.is_state(PUMP, "off")


async def test_wrong_device_is_explained(house: House) -> None:
    await add_pump(house)
    await house.start(parts=[pump()])
    with pytest.raises(ServiceValidationError, match="Test pump"):
        await house.call("hecs.run_load", device_id="nothing")


async def test_hot_water_stops_when_hot(house: House) -> None:
    await add_pump(house)
    hot = "binary_sensor.test_hot"
    house.hass.states.async_set(hot, "off")
    await house.start(
        {"has_solar": False, "has_battery": False},
        [pump(kind="hot_water", done=hot)],
    )
    await house.control()
    await set_mode(house, "cheap")
    await house.minutes(20)
    assert house.hass.states.is_state(PUMP, "on")
    house.hass.states.async_set(hot, "on")
    await house.minutes(2)
    assert house.hass.states.is_state(PUMP, "off")
    assert house.state("sensor", "pump_load_status") == "Already done"


async def test_a_switch_that_fails_is_reported(house: House) -> None:
    house.hass.states.async_set("switch.test_gone", "off")
    await house.start(parts=[pump(entity="switch.test_gone")])
    await house.control()

    async def broken(call: ServiceCall) -> None:
        raise ServiceValidationError("No answer")

    house.hass.services.async_register("homeassistant", "turn_on", broken)
    house.hass.services.async_register("switch", "turn_on", broken)
    await set_mode(house, "cheap")
    await house.minutes(15)
    assert "Could not switch it" in house.hub.data.problems["load_pump"]
    assert house.state("binary_sensor", "problem") == "on"


# --------------------------------------------------------------------- air-con


class Air:
    """A pretend air conditioner."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Take the climate actions."""
        self.hass = hass
        self.mode = "off"
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.current: float | None = None
        self.extras: dict[str, Any] = {}  # fan speeds, features, limits
        self.fan_fails = False
        for name in ("set_hvac_mode", "set_temperature", "set_fan_mode", "turn_on"):
            hass.services.async_register("climate", name, self._call)
        self.show()

    def show(self) -> None:
        """Write the state."""
        attributes = dict(self.extras)
        if self.current is not None:
            attributes["current_temperature"] = self.current
        self.hass.states.async_set(CLIMATE, self.mode, attributes)

    async def _call(self, call: ServiceCall) -> None:
        data = {k: v for k, v in call.data.items() if k != "entity_id"}
        self.calls.append((call.service, data))
        if call.service == "set_hvac_mode":
            self.mode = data["hvac_mode"]
        if call.service == "turn_on":
            self.mode = "dry"
        if call.service == "set_fan_mode" and self.fan_fails:
            raise HomeAssistantError("the fan did not answer")
        self.show()


def air(**data: Any) -> Any:
    """An air conditioner with comfort limits."""
    comfort = {"cool_to": 22, "too_hot": 26, "heat_to": 21, "too_cold": 18}
    return part(
        "load",
        "air",
        "Test air",
        {
            "name": "Test air",
            "kind": "ac",
            "entity": CLIMATE,
            "kw": 2.0,
            **comfort,
            **data,
        },
    )


async def sunny(house: House, sky: Any, warm: float = 34.0) -> Air:
    """Plenty of spare sun on a hot day."""
    sky.warm = warm
    house.freezer.move_to(at("2026-06-10T11:00:10"))
    house.pv, house.soc = 6.0, 100
    unit = Air(house.hass)
    house.extra = lambda: 2.0 if unit.mode != "off" else 0.0
    return unit


async def test_air_con_never_runs_blindly(house: House, sky: Any) -> None:
    """Spare sun alone is no reason: without a room temperature nothing is known."""
    unit = await sunny(house, sky)
    await house.start(parts=[air()])
    await house.control()
    for mode in ("solar", "cheap", "smart"):
        await set_mode(house, mode, "air")
        await house.minutes(10)
        assert unit.calls == [], mode
        assert "indoor temperature" in house.state("sensor", "air_load_status")


async def test_air_con_without_weather_does_not_run(house: House, sky: Any) -> None:
    unit = await sunny(house, sky)
    sky.status = 500
    house.hass.states.async_set(INDOOR, "28", {"unit_of_measurement": "°C"})
    await house.start({"indoor_temp": [INDOOR]}, [air()])
    await house.control()
    await house.minutes(10)
    assert unit.calls == []
    assert "weather forecast" in house.state("sensor", "air_load_status")


async def test_air_con_cools_a_hot_house_with_spare_sun(house: House, sky: Any) -> None:
    unit = await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "28", {"unit_of_measurement": "°C"})
    await house.start({"indoor_temp": [INDOOR]}, [air()])
    await house.control()
    await house.minutes(5)
    assert unit.calls == [
        ("set_hvac_mode", {"hvac_mode": "cool"}),
        ("set_temperature", {"temperature": 22.0}),
    ]
    house.hass.states.async_set(INDOOR, "21.5", {"unit_of_measurement": "°C"})
    await house.minutes(20)
    assert unit.mode == "off"


async def test_air_con_heats_in_winter(house: House, sky: Any) -> None:
    unit = await sunny(house, sky, warm=3.0)
    house.hass.states.async_set(INDOOR, "16", {"unit_of_measurement": "°C"})
    await house.start({"indoor_temp": [INDOOR]}, [air()])
    await house.control()
    await house.minutes(5)
    assert unit.calls == [
        ("set_hvac_mode", {"hvac_mode": "heat"}),
        ("set_temperature", {"temperature": 21.0}),
    ]


async def test_air_con_leaves_a_comfortable_house_alone(house: House, sky: Any) -> None:
    """The house is not known yet, so it does not pre-cool on a guess."""
    unit = await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "24", {"unit_of_measurement": "°C"})
    await house.start({"indoor_temp": [INDOOR]}, [air()])
    await house.control()
    await house.minutes(10)
    assert unit.calls == []
    assert "learning" in house.state("sensor", "air_load_status")
    assert "learning" in house.state("sensor", "air_comfort_advice")


@pytest.mark.parametrize(
    ("current", "outside", "wanted"),
    [
        (16.0, None, "heat"),
        (29.0, None, "cool"),
        (None, "4", "heat"),
        (None, None, "dry"),
    ],
)
async def test_run_now_picks_the_right_direction(
    house: House, sky: Any, current: float | None, outside: str | None, wanted: str
) -> None:
    """Asked to run without advice, it never cools a cold house."""
    unit = await sunny(house, sky)
    sky.status = 500
    unit.current = current
    unit.show()
    options: dict[str, Any] = {}
    if outside:
        sensor = "sensor.test_outside"
        house.hass.states.async_set(sensor, outside, {"unit_of_measurement": "°C"})
        options["outdoor_temp"] = sensor
    await house.start(options, [air()])
    await house.control()
    await house.call("button.press", house.entity("button", "air_run_now"))
    await house.tick()
    assert unit.mode == wanted


async def test_default_comfort_limit(house: House) -> None:
    """The same 26 degrees the wizard shows."""
    Air(house.hass)
    bare = {"name": "Test air", "kind": "ac", "entity": CLIMATE, "kw": 2.0}
    await house.start(parts=[part("load", "air", "Test air", bare)])
    assert house.hub.loads["air"].comfort == (22, 26, 21, 18)


# ------------------------------------------------------------------ appliances


async def test_an_appliance_run_is_counted(house: House) -> None:
    plug = "sensor.test_washer"
    watts = {"unit_of_measurement": "W"}
    house.hass.states.async_set(plug, "1", watts)
    await house.start(parts=[part("appliance", "wash", "Test washer", {"power": plug})])
    assert house.state("binary_sensor", "wash_running") == "off"
    for _ in range(120):
        house.hass.states.async_set(plug, "1000", watts, force_update=True)
        await house.tick()
    assert house.state("binary_sensor", "wash_running") == "on"
    house.hass.states.async_set(plug, "1", watts)
    await house.minutes(8)
    assert house.state("binary_sensor", "wash_running") == "off"
    assert float(house.state("sensor", "wash_last_run_energy")) == pytest.approx(
        1, abs=0.05
    )
    assert float(house.state("sensor", "wash_last_run_cost")) == pytest.approx(
        0.08, abs=0.01
    )
    assert float(house.state("sensor", "wash_usual_run_energy")) == pytest.approx(
        1, abs=0.05
    )
