# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Set-up pages must refuse settings that fight each other and survive bad luck."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN

from .common import BASE
from .test_config_flow import EN, Walk, part  # noqa: F401


def _made(
    hass: HomeAssistant, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    """HECS, already set up but not running."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options=dict(BASE if options is None else options)
    )
    entry.add_to_hass(hass)
    return entry


def _add(hass: HomeAssistant, entry: MockConfigEntry, what: str, **data: Any) -> str:
    """A car, load or appliance that is already there. Returns its id."""
    made = ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type=what,
        title=str(data["name"]),
        unique_id=None,
    )
    hass.config_entries.async_add_subentry(entry, made)
    return made.subentry_id


async def _change(
    hass: HomeAssistant, entry: MockConfigEntry, kind: str, subentry_id: str
) -> Walk:
    """The form for a car, load or appliance that is already there."""
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (entry.entry_id, kind),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id},
    )
    return Walk(manager, EN["config_subentries"][kind], result)


# ------------------------------------------------------------------- setup-05


def _garage(hass: HomeAssistant) -> tuple[MockConfigEntry, str]:
    """One car with its own charger switch and one pool pump. Returns the pool's id."""
    entry = _made(hass)
    _add(
        hass,
        entry,
        "car",
        name="Car",
        switch="switch.charger",
        start_actions=[
            {"action": "switch.turn_on", "target": {"entity_id": "switch.relay"}}
        ],
    )
    pool = _add(hass, entry, "load", name="Pool", kind="pool", entity="switch.pool")
    return entry, pool


@pytest.mark.parametrize("taken", ["switch.charger", "switch.relay", "switch.pool"])
async def test_setup_05_a_load_cannot_share_a_switch(
    hass: HomeAssistant, place: str, taken: str
) -> None:
    """A load is refused a switch that a car or another load already switches."""
    entry, _ = _garage(hass)
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Heater", kind="other")
    await walk.answer("details", entity=taken)
    assert walk.result.get("errors") == {"entity": "switch_in_use"}
    assert len(entry.subentries) == 2
    # Control: a switch of its own is fine.
    await walk.answer("details", entity="switch.heater")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY


async def test_setup_05_aircon_cannot_share_a_switch(
    hass: HomeAssistant, place: str
) -> None:
    """Air-con follows the same one-switch rule as other loads."""
    entry, _ = _garage(hass)
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Lounge", kind="ac")
    await walk.answer("aircon", entity="switch.charger")
    assert walk.result.get("errors") == {"entity": "switch_in_use"}


async def test_setup_05_a_car_cannot_take_a_load_switch(
    hass: HomeAssistant, place: str
) -> None:
    """A car is refused a charger switch that a load already switches."""
    entry, _ = _garage(hass)
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Second")
    answers = {
        "name": "Second",
        "plugged": "binary_sensor.second_plug",
        "tracker": "device_tracker.second",
    }
    await walk.answer("charger", switch="switch.pool", **answers)
    assert walk.result.get("errors") == {"switch": "vehicle_mapping"}
    # Control: a switch of its own is fine.
    await walk.answer("charger", switch="switch.second", **answers)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY


async def test_setup_05_control_a_load_keeps_its_own_switch(
    hass: HomeAssistant, place: str
) -> None:
    """Changing a load does not count its own switch against it."""
    entry, pool = _garage(hass)
    walk = await _change(hass, entry, "load", pool)
    await walk.answer("details", name="Pool pump")
    assert walk.result["type"] is FlowResultType.ABORT
    assert walk.result["reason"] == "reconfigure_successful"
