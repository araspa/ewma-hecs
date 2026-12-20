# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What one more kWh in the battery is worth to the plan."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.const import DOMAIN

from .common import SOC, House, at


async def test_the_value_of_a_stored_kwh(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T13:00"))
    await house.start()
    await house.tick()
    value = float(house.state("sensor", "stored_value"))
    assert value == pytest.approx(house.hub.data.plan.stored_value)
    # The evening peak is 0.60 and selling earns 0.05: a stored kWh sits between.
    assert 0.0 <= value <= 0.60
    assert house.sent() == []


async def test_the_words(house: House) -> None:
    await house.start()
    await house.tick()
    attrs = house.attributes("sensor", "stored_value")
    assert attrs["friendly_name"].endswith("Value of a stored kWh")
    assert attrs["unit_of_measurement"] == "AUD/kWh"


async def test_no_sensor_without_a_battery(house: House) -> None:
    entry = await house.start({"has_battery": False})
    found = er.async_get(house.hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_stored_value"
    )
    assert found is None


async def test_an_upgrade_and_a_restart(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Nothing is stored for it: the plan works it out again after a restart."""
    entry = await house.start()
    await house.tick()
    before = house.state("sensor", "stored_value")
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"].pop("foresight", None)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert float(house.state("sensor", "stored_value")) == pytest.approx(
        float(before), rel=0.01
    )


async def test_an_unknown_level(house: House) -> None:
    await house.start()
    house.silent = True
    house.hass.states.async_set(SOC, "unavailable")
    await house.minutes(2)
    state = house.state("sensor", "stored_value")
    assert state == "unknown" or float(state) >= 0
    assert house.sent() == []
