# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks of dev/smoke.py, each run against a pretend HECS, right and wrong."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml

from custom_components.hecs.core.loads import SOLAR, LoadController, LoadSpec

ROOT = Path(__file__).resolve().parents[2]


class Clock:
    """Time that only passes when the check sleeps."""

    def __init__(self) -> None:
        self.now = 0
        self.every_second: Callable[[], None] = lambda: None

    async def sleep(self, seconds: float) -> None:
        for _ in range(int(seconds)):
            self.now += 1
            self.every_second()

    def monotonic(self) -> float:
        return float(self.now)


def _load(monkeypatch: pytest.MonkeyPatch, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "dev" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def smoke(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> ModuleType:
    """dev/smoke.py, which imports dev/demo.py by its bare name, on a pretend clock."""
    _load(monkeypatch, "demo")
    module = _load(monkeypatch, "smoke")
    monkeypatch.setattr(module, "asyncio", SimpleNamespace(sleep=clock.sleep))
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=clock.monotonic))
    return module


# --- sim-02: watch only ----------------------------------------------------


def _watched(smoke: ModuleType, clock: Clock, hecs: str) -> Any:
    """A house with control off, and a HECS that does `hecs` anyway."""
    pool = "switch.sim_pool_pump"
    water = "switch.sim_hot_water"

    class Watched(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.written: list[str] = []
            self.started = 0
            self.restarts: list[float] = []  # the battery level at each restart
            self.level = 85.0
            self.states = {
                "control": "off",
                smoke.MODE: "auto",
                "switch.sim_car_charge": "off",
                pool: "off",
                water: "off",
                "climate.sim_air_conditioner": "off",
                smoke.EXPORT_LIMIT: "10000.0",
                "why": "",
            }

        def write(self, action: str, entity: str, value: str) -> None:
            self.written.append(f"{action} {entity}")
            self.states[entity] = value

        def second(self) -> None:
            age = clock.now - self.started
            if hecs == "starts the loads" and age == 120:
                self.write("switch.turn_on", pool, "on")
                self.write("switch.turn_on", water, "on")
            if hecs == "sets the rest" and age == 1:
                self.write("switch.turn_on", water, "on")
                self.write(
                    "climate.set_hvac_mode", "climate.sim_air_conditioner", "cool"
                )
                self.write("input_number.set_value", smoke.EXPORT_LIMIT, "0.0")
            if hecs == "charges, then lets go" and clock.now in (1, 60):
                mode = "charge_from_grid" if clock.now == 1 else "auto"
                self.write("select.select_option", smoke.MODE, mode)
            if hecs == "switches an off pump off" and age == 200:
                self.write("switch.turn_off", pool, "off")

        async def state(self, name: str) -> str:
            return self.states[name]

        async def sim(self, **data: Any) -> None:
            self.level = data.get("soc", self.level)

        async def writes(self) -> list[str]:
            return list(self.written)

        async def reconfigure(self, **changes: Any) -> dict[str, Any]:
            assert changes == {}
            self.restarts.append(self.level)
            self.written.clear()  # the simulator's list starts again with it
            self.started = clock.now
            return {}

    house = Watched()
    clock.every_second = house.second
    return house


@pytest.mark.parametrize(
    ("hecs", "age"),  # how long HECS has been running when the check starts
    [
        ("starts the loads", 10),
        ("sets the rest", 10),
        ("charges, then lets go", 70),
        ("switches an off pump off", 10),
    ],
)
async def test_sim_02_watch_only_fails_a_hecs_that_writes(
    smoke: ModuleType, clock: Clock, hecs: str, age: int
) -> None:
    """With control off, any write to any device since the start fails the check."""
    house = _watched(smoke, clock, hecs)
    await clock.sleep(age)
    with pytest.raises(AssertionError):
        await smoke.check_watch_only(house)


async def test_sim_02_control_watch_only_passes_a_hecs_that_only_watches(
    smoke: ModuleType, clock: Clock
) -> None:
    """A HECS that writes nothing passes."""
    house = _watched(smoke, clock, "nothing")
    await clock.sleep(10)
    await smoke.check_watch_only(house)


async def test_sim_02_watch_only_gives_the_battery_level_back(
    smoke: ModuleType, clock: Clock
) -> None:
    """Loads are tempted with a full battery, and the checks after start at 60%."""
    house = _watched(smoke, clock, "starts the loads")
    with pytest.raises(AssertionError):
        await smoke.check_watch_only(house)
    # HECS doubts a jump of more than 15 points for 5 minutes, so each change of
    # level is followed by a restart, also when the check has failed.
    assert house.restarts == [96, 60]


# --- sim-03 and sim-04: loads -----------------------------------------------

# The loads of dev/hecs_settings.json: kW, minutes a day, at least on, at least off.
POOL = LoadSpec("pool", "Pool pump", 1.1, 240, 15 * 60, 10 * 60)
WATER = LoadSpec("water", "Hot water", 2.4, 150, 15 * 60, 10 * 60)


def _sunny(smoke: ModuleType, clock: Clock, hecs: str, *, night: bool = False) -> Any:
    """A house with 6.5 kW of sun and a HECS made of its own load rules.

    `hecs` names what is wrong with it. The rest of the house takes 0.6 kW, and the
    battery takes or gives up to 5 kW before the grid does.
    """

    class Sunny(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.loads = {
                "switch.sim_pool_pump": LoadController(POOL),
                "switch.sim_hot_water": LoadController(WATER),
            }
            self.on = dict.fromkeys(self.loads, False)
            self.dark = night
            self.ac = "off"
            self.api = SimpleNamespace(login=self.login)
            self.logged_in = clock.now

        async def login(self) -> None:
            self.logged_in = clock.now

        def meters(self) -> dict[str, float]:
            load = 0.6 + sum(c.spec.kw for n, c in self.loads.items() if self.on[n])
            sun = 0.0 if self.dark or night else 6.5
            battery = min(max(sun - load, -5.0), 5.0)
            return {
                "sensor.sim_grid_power": (load + battery - sun) * 1000,
                "sensor.sim_battery_power": battery * 1000,
                "sensor.sim_dishwasher_power": 0.0,
            }

        def second(self) -> None:
            if clock.now % 30:  # HECS looks every half minute
                return
            if hecs == "switches them on and never off":
                if clock.now == 30:
                    self.on = dict.fromkeys(self.on, True)
                return
            spare = (0.0 if self.dark else 6.5) - 0.6
            for name, control in self.loads.items():
                if hecs == "fights a person":
                    control.hands_off = False
                control.observe(clock.now, self.on[name])
                command = control.decide(SOLAR, clock.now, self.on[name], spare)
                kept = hecs == "never stops the pump" and control.spec is POOL
                if command.on or (command.on is False and not kept):
                    self.on[name] = command.on
                if command.on or (self.on[name] and control.ours):
                    spare -= control.spec.kw

        async def state(self, name: str) -> str:
            if clock.now - self.logged_in > 30 * 60:
                raise RuntimeError("the login ran out")  # it lasts half an hour
            if name == "why":
                return ""
            if name == "climate.sim_air_conditioner":
                return self.ac
            if name in self.on:
                return "on" if self.on[name] else "off"
            return str(self.meters()[name])

        async def sim(self, **data: Any) -> None:
            self.dark = data.get("dark", self.dark)

        async def act(self, action: str, **data: Any) -> None:
            if action == "switch.turn_off":
                self.on[data["entity_id"]] = False
            elif action == "hecs.run_load":
                self.ac = "cool"
            else:
                assert action == "hecs.back_to_auto"
                self.ac = "off"
                for control in self.loads.values():
                    control.hands_off = False
                if hecs == "switches them on and never off":
                    self.on = dict.fromkeys(self.on, True)

    house = Sunny()
    house.devices = dict.fromkeys(smoke.PARTS.values(), "device")
    clock.every_second = house.second
    return house


@pytest.mark.parametrize(
    ("night", "found"),
    [(True, "not on spare sun"), (False, "the loads stop when the sun goes")],
)
async def test_sim_03_loads_that_ignore_the_sun_fail(
    smoke: ModuleType, clock: Clock, night: bool, found: str
) -> None:
    """Loads must run on sun that is not bought, and stop when the sun goes."""
    house = _sunny(smoke, clock, "switches them on and never off", night=night)
    with pytest.raises(AssertionError, match=found):
        await smoke.check_loads_follow_sun(house)


async def test_sim_03_a_pump_that_never_stops_fails(
    smoke: ModuleType, clock: Clock
) -> None:
    """One load left running in the dark is enough to fail."""
    house = _sunny(smoke, clock, "never stops the pump")
    with pytest.raises(AssertionError, match="the loads stop when the sun goes"):
        await smoke.check_loads_follow_sun(house)


async def test_sim_04_a_hecs_that_fights_a_person_fails(
    smoke: ModuleType, clock: Clock
) -> None:
    """A pump switched off by hand is watched until HECS could switch it on again."""
    house = _sunny(smoke, clock, "fights a person")
    with pytest.raises(AssertionError, match="fought a person"):
        await smoke.check_loads_follow_sun(house)


async def test_sim_03_04_control_hecs_own_load_rules_pass(
    smoke: ModuleType, clock: Clock
) -> None:
    """A HECS that follows its own minimum times and holds passes the check."""
    house = _sunny(smoke, clock, "nothing")
    await smoke.check_loads_follow_sun(house)


# --- gapdev-08: the power flow figures -------------------------------------


def _card_house(smoke: ModuleType, clock: Clock, hecs: str) -> Any:
    """Simulated meters, and a HECS that reads them, rightly or not."""
    flows = [
        "solar_house",
        "solar_battery",
        "solar_grid",
        "battery_house",
        "battery_grid",
        "grid_house",
        "grid_battery",
    ]
    ids = {f"flow_{name}": f"sensor.hecs_flow_{name}" for name in flows}
    ids["house_power"] = "sensor.hecs_house_power"
    devices = []
    for key, kind, meter, status, extra in (
        (
            smoke.PARTS["car"],
            "car",
            "car",
            "car_status",
            {
                "soc": "sensor.sim_car_level",
                "plugged": "binary_sensor.sim_car_plugged",
            },
        ),
        (smoke.PARTS["pool"], "pool", "pool", "load_status", {}),
        (smoke.PARTS["water"], "water", "hot_water", "load_status", {}),
        (
            smoke.PARTS["ac"],
            "hvac",
            "ac",
            "load_status",
            {
                "climate": "climate.sim_air_conditioner",
                "temperature": "sensor.sim_indoor",
            },
        ),
        ("demo04", "appliance", "dishwasher", "running", {}),
    ):
        ids[f"{key}_{status}"] = f"sensor.hecs_{key}_{status}"
        devices.append(
            {
                "key": key,
                "kind": kind,
                "name": key,
                "power": f"sensor.sim_{meter}_power",
                "status": ids[f"{key}_{status}"],
                **extra,
            }
        )
    card = {
        "type": "custom:hecs-power-flow",
        "solar": True,
        "battery": True,
        "entities": {
            **{k: v for k, v in ids.items() if k.startswith("flow_")},
            "house_power": ids["house_power"],
            "level": "sensor.sim_battery_level",
        },
        "devices": devices,
    }

    class Cards(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.ids = ids
            self.dark = self.car_on = False
            self.api = SimpleNamespace(call=self.house_state)
            self.sample = self.read()

        def meters(self) -> dict[str, float]:
            """The simulated meters, in W."""
            load = 600.0 + (7360.0 if self.car_on else 0.0)
            sun = 0.0 if self.dark else 6500.0
            battery = min(max(sun - load, -5000.0), 5000.0)
            return {
                "sensor.sim_solar_power": sun,
                "sensor.sim_house_power": load,
                "sensor.sim_battery_power": battery,
                "sensor.sim_grid_power": load + battery - sun,
            }

        def read(self) -> tuple[dict[str, float], float]:
            """What HECS makes of them, in kW, and the house use it works out."""
            meters = {k: v / 1000 for k, v in self.meters().items()}
            grid = meters["sensor.sim_grid_power"]
            battery = meters["sensor.sim_battery_power"]
            if hecs == "grid sign flipped":
                grid = -grid
            if hecs == "battery sign flipped":
                battery = -battery
            power = {
                "solar": meters["sensor.sim_solar_power"],
                "grid_in": max(grid, 0.0),
                "grid_out": max(-grid, 0.0),
                "battery_in": max(battery, 0.0),
                "battery_out": max(-battery, 0.0),
            }
            if hecs == "bought power lost":
                power["grid_in"] = 0.0
            if hecs == "solar counted twice":
                power["solar"] *= 2
            supply = power["solar"] + power["grid_in"] + power["battery_out"]
            return power, supply - power["grid_out"] - power["battery_in"]

        def second(self) -> None:
            if not clock.now % 30:
                self.sample = self.read()

        async def house_state(self, method: str, path: str) -> dict[str, Any]:
            assert (method, path) == ("GET", "/api/states/sensor.hecs_house_power")
            power, house = self.sample
            attrs = {
                "flow_power_valid": house >= 0,
                "flow_power_kw": power if house >= 0 else {},
                "flow_sample_time": "2030-01-02T03:04:05",
            }
            return {"state": str(house), "attributes": attrs}

        async def state(self, name: str) -> str:
            return "" if name == "why" else str(self.meters()[name])

        async def sim(self, **data: Any) -> None:
            self.dark = data.get("dark", self.dark)
            self.car_on = data.get("car_on", self.car_on)

        async def ask(self, action: str, **data: Any) -> Any:
            assert action == "get_power_flow_card"
            return {"yaml": yaml.safe_dump(card)}

    house = Cards()
    clock.every_second = house.second
    return house


@pytest.mark.parametrize(
    "hecs",
    [
        "grid sign flipped",
        "battery sign flipped",
        "bought power lost",
        "solar counted twice",
    ],
)
async def test_gapdev_08_power_figures_that_differ_from_the_meters_fail(
    smoke: ModuleType, clock: Clock, hecs: str
) -> None:
    """HECS's power figures are held against the meters, not only against itself."""
    house = _card_house(smoke, clock, hecs)
    with pytest.raises(AssertionError):
        await smoke._power_flow_answer(house)


async def test_gapdev_08_control_figures_that_match_the_meters_pass(
    smoke: ModuleType, clock: Clock
) -> None:
    """A HECS that reads the meters rightly passes, and the sim is put back."""
    house = _card_house(smoke, clock, "nothing")
    await smoke._power_flow_answer(house)
    assert house.dark is False
    assert house.car_on is False
