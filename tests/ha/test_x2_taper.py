# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery slows as it fills: learned from the meters, used by the plan."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN

from .common import SOC, House, at, part

PUMP = "input_boolean.test_pump"


async def charging_near_full(house: House) -> None:
    """A sunny late morning with the battery at 86% and taking only 2 kW."""
    house.freezer.move_to(at("2026-06-10T11:00"))
    house.pv, house.load, house.soc = 5.0, 0.5, 86.0
    house.battery = 2.0


async def test_the_slow_down_is_learned_and_planned_on(house: House) -> None:
    await charging_near_full(house)
    await house.start()
    assert house.state("sensor", "charge_slowdown") == "unknown"
    await house.minutes(10)
    hub = house.hub
    assert float(house.state("sensor", "charge_slowdown")) == 85
    attrs = house.attributes("sensor", "charge_slowdown")
    assert attrs["slices_known"] == 1
    assert attrs["curve"] == [{"level": 85.0, "kw": 2.0}]
    spec = hub.foresight.spec(hub.battery_spec())
    assert spec.taper[17] == 2.0
    assert spec.taper[10] == 5.0
    # Watch only learns, but never touches the house.
    assert house.sent() == []


async def test_the_words(house: House) -> None:
    await charging_near_full(house)
    await house.start()
    name = house.attributes("sensor", "charge_slowdown")["friendly_name"]
    assert name.endswith("Charging slows from")
    assert house.attributes("sensor", "charge_slowdown")["unit_of_measurement"] == "%"


async def test_no_sensor_without_a_battery(house: House) -> None:
    entry = await house.start({"has_battery": False})
    registry = er.async_get(house.hass)
    found = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_charge_slowdown"
    )
    assert found is None


async def test_an_upgrade_plans_as_before(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A store saved by v1.5.0 has no foresight. Nothing changes."""
    house.freezer.move_to(at("2026-06-10T11:00"))
    entry = await house.start()
    await house.minutes(2)
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]
    saved.pop("foresight", None)
    saved.get("settings", {}).pop("foresight", None)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    hub = house.hub
    spec = hub.battery_spec()
    assert hub.foresight.spec(spec) is spec
    assert hub.foresight.taper.known == 0
    assert house.state("sensor", "charge_slowdown") == "unknown"


async def test_what_was_learned_survives_a_restart(house: House) -> None:
    await charging_near_full(house)
    entry = await house.start()
    await house.minutes(10)
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.foresight.taper.known == 1
    assert float(house.state("sensor", "charge_slowdown")) == 85


async def test_an_unknown_level_teaches_nothing(house: House) -> None:
    await charging_near_full(house)
    await house.start()
    report = house.report

    def no_level(seconds: float = 0.0) -> None:
        report(seconds)
        house.hass.states.async_set(SOC, "unavailable")

    house.report = no_level  # type: ignore[method-assign]
    await house.minutes(10)
    assert house.hub.foresight.taper.known == 0
    assert house.state("sensor", "charge_slowdown") == "unknown"


async def test_a_busy_battery_teaches_nothing(house: House) -> None:
    """The hook for a self-test: readings meanwhile are not the battery's own."""
    await charging_near_full(house)
    await house.start()
    hub = house.hub
    hub.foresight.busy_until(dt_util.utcnow().timestamp() + 3600)
    await house.minutes(10)
    assert hub.foresight.taper.known == 0


async def test_a_load_starting_hides_two_minutes(house: House) -> None:
    assert await async_setup_component(
        house.hass, "input_boolean", {"input_boolean": {"test_pump": {}}}
    )
    await charging_near_full(house)
    pump = part(
        "load",
        "pump",
        "Test pump",
        {"name": "Test pump", "kind": "pool", "entity": PUMP, "kw": 1.0},
    )
    await house.start(parts=[pump])
    await house.minutes(1)
    hub = house.hub
    assert hub.foresight.free(dt_util.utcnow().timestamp())
    await house.call("input_boolean.turn_on", PUMP)
    await house.tick()
    assert not hub.foresight.free(dt_util.utcnow().timestamp())
    await house.minutes(2.5)
    assert hub.foresight.free(dt_util.utcnow().timestamp())
