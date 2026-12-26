# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Solar or a battery added in settings must not leave sold power unmeasured."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN

from .common import BASE
from .test_config_flow import (  # noqa: F401
    Walk,
    _do_not_start,
    meters,
    settings,
)
from .test_links import SAVED

BOUGHT = "sensor.test_bought"
SOLD = "sensor.test_sold"


def _buying_only(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    """Two grid meters chosen as far as buying: enough without solar or a battery."""
    meters(hass)
    for entity_id, value in ((BOUGHT, "1.2"), (SOLD, "0")):
        hass.states.async_set(
            entity_id, value, {"unit_of_measurement": "kW", "device_class": "power"}
        )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="HECS",
        options={
            **BASE,
            "has_solar": False,
            "has_battery": False,
            "grid_layout": "split",
            "grid_power": [],
            "grid_import": [BOUGHT],
            "grid_export": [],
            **options,
        },
    )
    entry.add_to_hass(hass)
    return entry


async def _add(hass: HomeAssistant, entry: MockConfigEntry, **parts: bool) -> Walk:
    """Tick something new on the page for what the house has."""
    walk = await (await settings(hass, entry)).choose("init", "parts")
    return await walk.answer("parts", **parts)


async def test_cardsflow_02_solar_added_later_asks_for_the_export_sensor(
    hass: HomeAssistant, place: str
) -> None:
    """Panels added in settings bring back the grid page, and lose no other page."""
    entry = _buying_only(hass)
    walk = await _add(hass, entry, has_solar=True)
    assert walk.step == "grid"
    await walk.answer("grid")
    assert walk.errors == {"grid_export": "meter_needed"}
    await walk.answer("grid", grid_export=[SOLD])
    await walk.answer("solar")
    await walk.answer("check")
    await walk.answer("forecast")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["has_solar"] is True
    assert entry.options["grid_export"] == [SOLD]


async def test_cardsflow_02_a_battery_added_later_asks_for_the_export_sensor(
    hass: HomeAssistant, place: str
) -> None:
    """A battery added in settings brings back the grid page, and its own pages."""
    entry = _buying_only(hass)
    walk = await _add(hass, entry, has_battery=True)
    assert walk.step == "grid"
    await walk.answer("grid", grid_export=[SOLD])
    await walk.answer("battery")
    await walk.answer("check")
    assert walk.step == "inverter"


async def test_cardsflow_02_parts_found_by_a_connection_ask_for_the_export_sensor(
    hass: HomeAssistant, place: str
) -> None:
    """Solar and a battery that an inverter brings need the second meter too."""
    entry = _buying_only(hass, links=[SAVED])
    walk = await (await settings(hass, entry)).choose("init", "connect")
    await walk.choose("connect", "connect_done")
    assert walk.step == "grid"
    await walk.answer("grid", grid_export=[SOLD])
    assert walk.step == "solar"


@pytest.mark.parametrize(
    "options",
    [
        pytest.param({"grid_export": [SOLD]}, id="control_both_sensors"),
        pytest.param(
            {"grid_layout": "net", "grid_power": ["sensor.test_grid_power"]},
            id="control_one_meter",
        ),
    ],
)
async def test_cardsflow_02_a_complete_grid_set_up_is_not_asked_again(
    hass: HomeAssistant, place: str, options: dict[str, Any]
) -> None:
    """When both directions are measured, new panels bring only their own pages."""
    entry = _buying_only(hass, **options)
    walk = await _add(hass, entry, has_solar=True)
    assert walk.step == "solar"


async def test_cardsflow_02_a_saved_set_up_is_repaired_on_the_grid_page(
    hass: HomeAssistant, place: str
) -> None:
    """An owner who already saved only the buying meter can add the other one."""
    entry = _buying_only(hass, has_solar=True)
    walk = await (await settings(hass, entry)).choose("init", "grid")
    await walk.answer("grid")
    assert walk.errors == {"grid_export": "meter_needed"}
    await walk.answer("grid", grid_export=[SOLD])
    await walk.answer("check")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["grid_export"] == [SOLD]
