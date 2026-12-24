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
