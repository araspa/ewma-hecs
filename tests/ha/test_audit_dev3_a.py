# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The pretend house keeps its list of writes over a restart."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import CoreState, HomeAssistant, ServiceCall

FOLDER = Path(__file__).resolve().parents[2] / "dev" / "custom_components" / "sim_house"


def _sim_house(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The sim_house integration, loaded afresh as each start of Home Assistant does."""
    name = "sim_house_under_test"
    spec = importlib.util.spec_from_file_location(
        name, FOLDER / "__init__.py", submodule_search_locations=[str(FOLDER)]
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


async def _written(hass: HomeAssistant) -> list[str]:
    answer = await hass.services.async_call(
        "sim_house", "writes", {}, blocking=True, return_response=True
    )
    assert answer is not None
    lines = answer["writes"]
    assert isinstance(lines, list)
    # Each line begins with the time of day.
    return [str(line).partition(" ")[2] for line in lines]


async def test_lead_161_a_write_made_while_stopping_is_listed_after_the_restart(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pump switched off during a stop is still in the list at the next start."""

    async def nothing(_call: ServiceCall) -> None:
        return None

    assert await _sim_house(monkeypatch).async_setup(hass, {})
    hass.services.async_register("switch", "turn_off", nothing)
    hass.set_state(CoreState.stopping)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.sim_pool_pump"}, blocking=True
    )
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    hass.set_state(CoreState.running)

    assert await _sim_house(monkeypatch).async_setup(hass, {})
    assert await _written(hass) == ["switch.turn_off switch.sim_pool_pump"]


async def test_lead_161_control_a_new_house_has_no_writes(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing saved means an empty list."""
    assert await _sim_house(monkeypatch).async_setup(hass, {})
    assert await _written(hass) == []
