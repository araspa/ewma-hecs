# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The pretend house keeps a list of what was written to it."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse

PACKAGE = Path(__file__).resolve().parents[2] / "dev" / "custom_components"


def _sim_house(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    name = "sim_house_under_test"
    folder = PACKAGE / "sim_house"
    spec = importlib.util.spec_from_file_location(
        name, folder / "__init__.py", submodule_search_locations=[str(folder)]
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


async def test_sim_02_sim_house_lists_every_write_to_the_house(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writes to the house's devices are listed; reads and other devices are not."""
    assert await _sim_house(monkeypatch).async_setup(hass, {})

    async def nothing(_call: ServiceCall) -> None:
        return None

    for action in (
        "switch.turn_on",
        "climate.set_hvac_mode",
        "input_number.set_value",
        "homeassistant.update_entity",
    ):
        hass.services.async_register(*action.split("."), nothing)
    hass.services.async_register(
        "weather", "get_forecasts", nothing, supports_response=SupportsResponse.OPTIONAL
    )

    async def call(action: str, entity: str | list[str]) -> None:
        domain, service = action.split(".")
        await hass.services.async_call(
            domain, service, {"entity_id": entity}, blocking=True
        )

    await call("switch.turn_on", ["switch.sim_hot_water", "switch.hecs_control"])
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"hvac_mode": "cool"},
        blocking=True,
        target={"entity_id": "climate.sim_air_conditioner"},
    )
    await call("input_number.set_value", "input_number.demo_export_limit")
    await call("homeassistant.update_entity", "sensor.sim_battery_level")
    await call("weather.get_forecasts", "weather.sim_weather")

    answer = await hass.services.async_call(
        "sim_house", "writes", {}, blocking=True, return_response=True
    )
    assert answer is not None
    written = answer["writes"]
    assert isinstance(written, list)
    # Each line begins with the time of day.
    assert [str(line).partition(" ")[2] for line in written] == [
        "switch.turn_on switch.sim_hot_water",
        "climate.set_hvac_mode climate.sim_air_conditioner",
        "input_number.set_value input_number.demo_export_limit",
    ]
