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
