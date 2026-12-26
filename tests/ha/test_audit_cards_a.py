# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The dashboard answers when a sensor is off, or when HECS itself is not running."""

from __future__ import annotations

import logging

import pytest
import yaml
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.hecs import dashboard

from .common import SOC, House
from .test_home import request


async def test_cards_01_a_waiting_tab_does_not_fill_the_error_log(
    house: House,
    hass_ws_client: WebSocketGenerator,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An open tab asks again until HECS is back, so "not running" is no error."""
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    await house.start()
    entry_id = house.hub.config_entry.entry_id
    client = await hass_ws_client(hass)
    assert (await request(client, type="hecs/home"))["success"]

    assert await hass.config_entries.async_unload(entry_id)
    await hass.async_block_till_done()
    caplog.clear()
    reply = await request(client, type="hecs/home")
    assert not reply["success"]
    assert reply["error"]["message"] == "HECS is not running"
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []

    assert await hass.config_entries.async_setup(entry_id)
    await hass.async_block_till_done()
    assert (await request(client, type="hecs/home"))["success"]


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
