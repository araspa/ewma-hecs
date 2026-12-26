# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the developer guide says the pretend house does, against what it does."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _sim_house(monkeypatch: pytest.MonkeyPatch) -> str:
    name = "sim_house_in_the_guide"
    folder = ROOT / "dev" / "custom_components" / "sim_house"
    spec = importlib.util.spec_from_file_location(
        name, folder / "__init__.py", submodule_search_locations=[str(folder)]
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return name


def _part(name: str, part: str) -> ModuleType:
    return importlib.import_module(f"{name}.{part}")


def _row(field: str) -> str:
    """The line of the guide's table about one field of sim_house.set."""
    guide = (ROOT / "dev" / "README.md").read_text(encoding="utf-8")
    return next(x for x in guide.splitlines() if x.startswith(f"| `{field}` |"))


async def test_sim_06_the_guide_says_the_forecast_sees_the_cloud(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cloud set by hand is in the solar forecast, so the guide must not deny it."""
    name = _sim_house(monkeypatch)
    house = _part(name, "model").House(-35.31, 149.12)
    entry = SimpleNamespace(runtime_data=SimpleNamespace(model=house))
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_get_entry=lambda _id: entry)
    )
    energy = _part(name, "energy")
    totals = []
    for cloud in (0.0, 0.8):
        house.switches.cloud = cloud
        forecast = await energy.async_get_solar_forecast(hass, "x")
        totals.append(sum(forecast["wh_hours"].values()))
    # The forecast follows the cloud: well under three quarters of the clear sky.
    assert totals[1] < totals[0] * 0.75
    row = _row("cloud")
    assert "does not know" not in row
    assert "80% of the sun" not in row


def test_sim_07_the_guide_says_what_stays_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dead meters and a pulled cable leave levels and "car at home" as they were."""
    name = _sim_house(monkeypatch)
    model = _part(name, "model")
    sensor = _part(name, "sensor")
    plugs = _part(name, "binary_sensor")
    sim = SimpleNamespace(model=model.House(-35.31, 149.12))
    sim.model.switches.meters = False
    sim.model.switches.plugged = False
    meters = {row[0]: sensor.SimSensor(sim, *row) for row in sensor.SENSORS}
    assert not meters["grid_power"].available
    assert meters["battery_level"].available
    assert meters["car_level"].available
    assert plugs.SimParked(sim, "charger", "car_home", "Car at home").is_on
    assert "drives off" not in _row("plugged")
    assert "Every meter goes dead" not in _row("meters")
