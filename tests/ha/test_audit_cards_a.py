# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The cards still work when the owner turned a HECS sensor off."""

from __future__ import annotations

import yaml
from homeassistant.helpers import entity_registry as er

from custom_components.hecs import dashboard

from .common import SOC, House


async def test_cards_02_the_generator_leaves_only_the_turned_off_sensor_out(
    house: House,
) -> None:
    """A turned off Home sensor is left out of the YAML and every flow stays in it.

    The card has to accept this YAML: dev/power_flow_check.py and dev/home_check.py
    render it without house_power.
    """
    await house.start()
    er.async_get(house.hass).async_update_entity(
        house.entity("sensor", "house_power"),
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    assert card["entities"] == {
        **{key: house.entity("sensor", key) for key in dashboard.FLOW_KEYS},
        "level": SOC,
    }
    assert house.sent() == []
