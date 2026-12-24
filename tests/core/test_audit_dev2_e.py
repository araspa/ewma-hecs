# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The race, the pretend house's numbers and the developer guide."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOON = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def _load(monkeypatch: pytest.MonkeyPatch, name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _model(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    path = ROOT / "dev" / "custom_components" / "sim_house" / "model.py"
    return _load(monkeypatch, "sim_model_e", path)


def _hot_water_kwh(monkeypatch: pytest.MonkeyPatch, tank: float) -> float:
    house = _model(monkeypatch).House(-35.31, 149.12)
    house.tank = tank
    house.switches.hot_water = True
    used = 0.0
    for _ in range(60):
        house.step(NOON, 60)
        used += house.water / 60
    return used


def test_gapdev_09_a_hot_tank_takes_only_what_it_loses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tank that is already hot draws its 0.25 kW of losses, no more."""
    # One hour of 0.25 kW is 0.25 kWh.
    assert _hot_water_kwh(monkeypatch, 0.0) == pytest.approx(0.25)


def test_gapdev_09_a_cold_tank_heats_at_full_power(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A half cold tank (2.5 kWh) takes the full 2.4 kW for an hour."""
    assert _hot_water_kwh(monkeypatch, 0.5) == pytest.approx(2.4)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (8.0, 8.0),
        (20.1, 20.0),
        # A minute of 14 percent an hour is 0.2333 percent.
        (50.0, 50.0 - 14 / 60),
    ],
)
def test_gapdev_10_driving_never_charges_the_car(
    monkeypatch: pytest.MonkeyPatch, before: float, after: float
) -> None:
    """The noon drive takes energy from the car or leaves it, and never adds any."""
    model = _model(monkeypatch)
    house = model.House(-35.31, 149.12)
    house.car_soc = before
    model.habits(house, NOON, 60)
    assert house.car_soc == pytest.approx(after)


@pytest.mark.parametrize(
    ("soc", "mode", "kw"),
    [
        (100.0, "charge_from_grid", 0.0),
        (5.0, "discharge_to_grid", 0.0),
        (50.0, "charge_from_grid", 5.0),
        (50.0, "discharge_to_grid", -5.0),
    ],
)
def test_sim_15_the_first_sample_keeps_to_full_and_empty(
    monkeypatch: pytest.MonkeyPatch, soc: float, mode: str, kw: float
) -> None:
    """A full battery takes nothing and an empty one gives nothing, from the start."""
    house = _model(monkeypatch).House(-35.31, 149.12)
    house.soc = soc
    house.switches.mode = mode
    house.step(NOON, 0)
    assert house.battery == kw
    assert house.soc == soc
