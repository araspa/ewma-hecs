# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The answers that set-up fills in by itself must be the right ones."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import detect
from custom_components.hecs.inverters import PRESETS

# ------------------------------------------------------------------- gaplink-07


@pytest.mark.parametrize(
    ("names", "found"),
    [
        pytest.param(
            ("Wireless dongle", "Batteries LUNA2000-10"),
            "Batteries LUNA2000-10",
            id="wireless",
        ),
        pytest.param(("Access point", "Battery 1"), "Battery 1", id="access"),
        pytest.param(("Wireless dongle",), None, id="no_battery"),
        pytest.param(("Dongle", "Home ESS"), "Home ESS", id="control_ess"),
        pytest.param(("Dongle", "ESS1"), "ESS1", id="control_ess_numbered"),
    ],
)
async def test_gaplink_07_a_dongle_is_not_taken_for_the_battery(
    hass: HomeAssistant, names: tuple[str, ...], found: str | None
) -> None:
    """Letters inside another word do not make a device the battery."""
    entry = MockConfigEntry(domain="huawei_solar")
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    made = {
        name: registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("huawei_solar", name)},
            name=name,
        ).id
        for name in names
    }
    preset = next(
        p
        for p in PRESETS.values()
        if p.integration == "huawei_solar" and any(r.key == "battery" for r in p.roles)
    )
    assert detect.guess_roles(hass, preset).get("battery") == made.get(found or "")
