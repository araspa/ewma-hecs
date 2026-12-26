# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Phase monitoring is a separate, optional observation of a site's grid meter."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.detect import guess_phases

from .common import BASE, GRID
from .test_config_flow import EN, Walk, part, settings

STEP = "phase_monitoring"


@pytest.fixture
def site(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="HECS", options=dict(BASE))
    entry.add_to_hass(hass)
    return entry


def channel(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    name: str,
    unit: str,
    *,
    meter: str = "grid",
    value: str = "4",
    disabled: bool = False,
) -> str:
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("meter", meter)}
    )
    row = er.async_get(hass).async_get_or_create(
        "sensor",
        "meter",
        name,
        suggested_object_id=name,
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.USER if disabled else None,
    )
    hass.states.async_set(row.entity_id, value, {"unit_of_measurement": unit})
    return row.entity_id


async def test_confirm_review_edit_clear(
    hass: HomeAssistant, site: MockConfigEntry
) -> None:
    """No write until submit, including when a strong grid match exists."""
    assert channel(hass, site, "test_grid_power", "W") == GRID
    one = channel(hass, site, "test_grid_current_phase_1", "A")
    two = channel(hass, site, "test_grid_l2_current", "mA")
    volts = channel(hass, site, "test_grid_voltage_phase_1", "V", value="230")
    watts = channel(hass, site, "test_grid_real_power_phase_1", "kW", value="-2")
    channel(hass, site, "test_grid_current_phase_3", "A", disabled=True)
    channel(hass, site, "test_grid_l3_voltage", "V")
    channel(hass, site, "test_grid_power_phase_2", "W", meter="car")
    channel(hass, site, "test_grid_export_power_l2", "W")
    channel(hass, site, "test_grid_voltage_l2", "V", value="unavailable")
    picks = {
        "phase_current_1": one,
        "phase_current_2": two,
        "phase_voltage_1": volts,
        "phase_power_1": watts,
    }
    walk = await settings(hass, site)
    await walk.choose("init", STEP)
    assert walk.offered() == picks
    assert site.options == BASE
    await walk.answer(STEP, phase_current_2=None, phase_limit=40)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    del picks["phase_current_2"]
    assert site.options == BASE | picks | {"phase_limit": 40.0}
    walk = await settings(hass, site)
    await walk.choose("init", STEP)
    assert walk.offered() == picks | {"phase_limit": 40.0}
    await walk.answer(STEP, **dict.fromkeys(walk.offered()))
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert site.options == BASE


async def test_no_guess_without_one_unambiguous_meter(
    hass: HomeAssistant, site: MockConfigEntry
) -> None:
    channel(hass, site, "test_grid_current_phase_1", "A")
    assert not guess_phases(hass, BASE)
    channel(hass, site, "test_grid_power", "W")
    other = channel(hass, site, "test_grid_import", "W", meter="other")
    assert not guess_phases(hass, BASE | {"grid_power": [GRID, other]})
    channel(hass, site, "test_grid_current_l1", "A")
    assert not guess_phases(hass, BASE)


async def test_manual_validation_and_no_inferred_limit(
    hass: HomeAssistant, site: MockConfigEntry
) -> None:
    walk = await settings(hass, site)
    await walk.choose("init", STEP)
    assert not walk.offered()
    await walk.answer(STEP, phase_limit=40)
    assert walk.errors == {"phase_limit": "phase_limit"}
    amps = "sensor.clamp"
    volts = "sensor.voltage"
    hass.states.async_set(volts, "240", {"unit_of_measurement": "V"})
    await walk.answer(STEP, phase_limit=None, phase_voltage_2=volts)
    assert walk.errors == {"phase_current_2": "phase_needs_current"}
    for value, unit, restored in (
        ("9", "W", False),
        ("unknown", "A", False),
        ("nan", "A", False),
        ("9", "A", True),
    ):
        hass.states.async_set(
            amps, value, {"unit_of_measurement": unit, "restored": restored}
        )
        await walk.answer(STEP, phase_current_2=amps)
        assert walk.errors == {"phase_current_2": "phase_reading"}
    hass.states.async_set(amps, "0", {"unit_of_measurement": "A"})
    await walk.answer(STEP, phase_current_3=amps)
    assert walk.errors == {"phase_current_3": "phase_duplicate"}
    assert site.options == BASE
    await walk.answer(STEP, phase_current_3=None)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert site.options == BASE | {"phase_current_2": amps, "phase_voltage_2": volts}


async def test_one_phase_car_on_three_phase_supply(
    hass: HomeAssistant, site: MockConfigEntry
) -> None:
    walk = await part(hass, site, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer("charger", plugged="binary_sensor.cable", supply_phase="3")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    car = next(iter(site.subentries.values()))
    assert car.data["phases"] == 1
    assert car.data["supply_phase"] == 3
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (site.entry_id, "car"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": car.subentry_id},
    )
    walk = Walk(manager, EN["config_subentries"]["car"], result)
    assert walk.offered()["supply_phase"] == "3"
    await walk.answer("charger", phases="3")
    assert walk.errors == {"supply_phase": "single_phase_only"}
    await walk.answer("charger", supply_phase="unknown")
    assert walk.result["reason"] == "reconfigure_successful"
    changed = site.subentries[car.subentry_id]
    assert changed.data["phases"] == 3
    assert "supply_phase" not in changed.data
