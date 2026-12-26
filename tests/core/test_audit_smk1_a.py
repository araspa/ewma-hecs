# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The smoke check of a car on spare sun, with a pump and a heater that came first."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


class Clock:
    """Time that only passes when the check sleeps."""

    def __init__(self) -> None:
        self.now = 0

    async def sleep(self, seconds: float) -> None:
        self.now += int(seconds)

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


def _house(smoke: ModuleType, clock: Clock, *, loads_until: int, car_from: int) -> Any:
    """A HECS whose loads run until one second and whose car starts at another."""

    class House(smoke.Smoke):  # type: ignore[misc, name-defined]
        def __init__(self) -> None:
            self.dark = False

        async def sim(self, **data: Any) -> None:
            self.dark = bool(data.get("dark"))

        async def state(self, name: str) -> str:
            if name in ("switch.sim_pool_pump", "switch.sim_hot_water"):
                return "on" if clock.now < loads_until else "off"
            if name == "switch.sim_car_charge":
                return "off" if self.dark else "on"
            return "The plan expects solar to supply the house"

        async def number(self, name: str) -> float:
            started = clock.now >= car_from
            return 2000.0 if name == "sensor.sim_car_power" and started else 0.0

    return House()


async def test_lead_336_a_car_may_wait_for_a_pump_that_has_to_stay_on(
    smoke: ModuleType, clock: Clock
) -> None:
    """In a winter sun the pump and the heater hold it for a quarter of an hour."""
    await smoke.check_car_follows_sun(
        _house(smoke, clock, loads_until=960, car_from=1060)
    )


async def test_lead_336_a_car_that_waits_for_nothing_still_fails(
    smoke: ModuleType, clock: Clock
) -> None:
    """With both loads off there is no reason to wait longer than 8 minutes."""
    with pytest.raises(AssertionError, match="not within 8 min: the car starts"):
        await smoke.check_car_follows_sun(
            _house(smoke, clock, loads_until=60, car_from=1060)
        )


async def test_lead_336_a_car_that_never_starts_fails_with_loads_on(
    smoke: ModuleType, clock: Clock
) -> None:
    """The longer wait has an end as well."""
    with pytest.raises(AssertionError, match="not within 12 min"):
        await smoke.check_car_follows_sun(
            _house(smoke, clock, loads_until=9999, car_from=9999)
        )
