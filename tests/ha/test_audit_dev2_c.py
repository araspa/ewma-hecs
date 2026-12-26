# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The pretend house keeps to the export limit that is set on it."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant

FOLDER = Path(__file__).resolve().parents[2] / "dev" / "custom_components" / "sim_house"


def _sim_house(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    name = "sim_house_at_the_limit"
    spec = importlib.util.spec_from_file_location(
        name, FOLDER / "__init__.py", submodule_search_locations=[str(FOLDER)]
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


async def test_sim_08_the_pretend_house_sells_no_more_than_the_limit(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inverter at its export limit turns the panels down."""
    hass.config.latitude = -35.3
    hass.config.longitude = 149.1
    sim = _sim_house(monkeypatch).SimHouse(hass)
    sim.store = SimpleNamespace(async_delay_save=lambda *_args: None)
    sim.model.switches.cloud = 0.0
    sim.model.soc = 100.0  # no room: all the spare sun is sold
    when = datetime(2026, 1, 15, 2, tzinfo=UTC)  # about noon at this place
    sim.tick(when)

    def sold(limit: str | None) -> float:
        nonlocal when
        if limit is not None:
            hass.states.async_set("input_number.demo_export_limit", limit)
        when += timedelta(seconds=5)
        sim.tick(when)
        return -float(sim.model.grid)

    assert sold(None) > 2.5  # kW: two 5 kW groups of panels at noon, about 1 used
    assert sold("2000") == pytest.approx(2.0)  # watts on the helper
    assert sold("0") == pytest.approx(0.0, abs=1e-9)
    assert sim.model.pv == pytest.approx(sim.model.load)  # only what the house takes
    assert sold("unavailable") > 2.5
