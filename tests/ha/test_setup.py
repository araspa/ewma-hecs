# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Setting up, reloading, unloading and removing."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, STATE_UNAVAILABLE
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.hecs.const import DOMAIN

from .common import CHARGING, FLAT, FRONIUS, HOLDING, MODE, NORMAL, House, at


async def test_setup_and_unload(hass: HomeAssistant, house: House) -> None:
    entry = await house.start()
    assert house.state("switch", "control") == "off"
    assert house.state("sensor", "house_power") == "0.5"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert house.state("sensor", "house_power") == STATE_UNAVAILABLE


async def test_watch_only_sends_nothing(house: House) -> None:
    house.soc = 15
    await house.add_inverter()
    await house.start(FRONIUS)
    await house.minutes(60)
    assert house.hub.data.plan.slots
    assert house.sent() == []
    assert "control is off" in house.state("sensor", "why")


async def test_watch_only_says_so_in_the_reason(house: House) -> None:
    house.soc = 15
    await house.add_inverter()
    await house.start({**FRONIUS, "watch_only": True})
    await house.minutes(60)
    assert house.sent() == []
    why = house.state("sensor", "why")
    assert "watching only" in why
    assert "control is off" not in why


async def test_watch_only_hands_back_once_then_sends_nothing(
    hass: HomeAssistant, house: House
) -> None:
    """Turning Watch only on gives back what HECS started, once, then sends nothing."""
    house.soc = 15
    await house.add_inverter()
    entry = await house.start(FRONIUS)
    await house.control()
    await house.minutes(10)
    assert house.hub.battery.owned
    house.calls.clear()
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "watch_only": True}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.sent()  # the battery goes back to self-use
    assert not house.hub.battery.owned
    house.calls.clear()
    await house.minutes(60)
    assert house.sent() == []


async def test_the_log_names_no_missing_translation(
    hass: HomeAssistant, house: House
) -> None:
    """Every entity has a name of its own, not just the device name."""
    entry = await house.start()
    registry = er.async_get(hass)
    found = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert len(found) > 35
    assert [e.entity_id for e in found if not e.translation_key] == []


# Every number HECS shows, with its unit. "money" means the currency Home Assistant
# is set to. A number with no unit cannot be explained to the person reading it.
NUMBERS = {
    "battery_spare": "kWh",
    "capacity": "kWh",
    "coast_time": "h",
    "field_comparison": "money",
    "cost_gap": "money",
    "cost_month": "money",
    "cost_today": "money",
    "flow_battery_grid": "kW",
    "flow_battery_house": "kW",
    "flow_grid_battery": "kW",
    "flow_grid_house": "kW",
    "flow_solar_battery": "kW",
    "flow_solar_grid": "kW",
    "flow_solar_house": "kW",
    "house_holds": "h",
    "house_power": "kW",
    "load_error": "%",
    "load_tomorrow": "kWh",
    "margin": "kWh",
    "missed_saving": "money",
    "plan_cost": "money",
    "plan_score": "%",
    "round_trip": "%",
    "saved_month": "money",
    "saved_today": "money",
    "solar_error": "%",
    "solar_left": "kWh",
    "solar_today": "kWh",
    "solar_tomorrow": "kWh",
    "spare_power": "kW",
    "trust": "%",
}


# The places each kind of number is shown with.
PLACES = {"money": {2}, "kWh": {1, 2}, "kW": {2, 3}, "%": {0, 1}, "h": {1}}


async def test_every_number_has_a_unit(hass: HomeAssistant, house: House) -> None:
    """Each number is a number, or not known yet, and carries the unit it is in."""
    hass.states.async_set("sensor.test_indoor", "22", {"unit_of_measurement": "°C"})
    await house.start({"indoor_temp": ["sensor.test_indoor"]})
    await house.minutes(30)
    registry = er.async_get(hass)
    for key, unit in NUMBERS.items():
        state = hass.states.get(house.entity("sensor", key))
        assert state is not None, key
        want = hass.config.currency if unit == "money" else unit
        assert state.attributes.get("unit_of_measurement") == want, key
        # Shown rounded, stored as it is.
        shown = registry.async_get(state.entity_id)
        assert shown is not None
        assert shown.options["sensor"]["suggested_display_precision"] in PLACES[unit]
        if state.state != "unknown":
            float(state.state)
    for key in ("battery_runs_low", "solar_limited", "problem", "cheap_power"):
        assert house.state("binary_sensor", key) in ("on", "off"), key
    before = house.hub.data.plan
    await house.call("button.press", house.entity("button", "replan"))
    assert house.hub.data.plan is not before


async def test_changed_settings_reload(hass: HomeAssistant, house: House) -> None:
    entry = await house.start()
    first = house.hub
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "capacity": 20.0}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert house.hub is not first
    assert house.hub.rated == 20.0


async def charging(house: House, sky: Any) -> None:
    """Get HECS to charge from the grid: it needs all of the cheap time left."""
    sky.peak = 40
    house.soc = 20
    house.freezer.move_to(at("2026-06-10T04:25:10"))
    await house.add_inverter()
    await house.start(FRONIUS)
    await house.control()
    await house.minutes(6)
    assert house.mode == CHARGING
    house.calls.clear()


async def test_unload_gives_the_battery_back(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await charging(house, sky)
    assert house.entry
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    assert house.mode == NORMAL
    # Only the release: one change, nothing twice.
    assert house.sent() == [
        ("input_select.select_option", {"entity_id": MODE, "option": NORMAL})
    ]


async def test_stop_gives_the_battery_back(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await charging(house, sky)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.mode == NORMAL


async def test_stop_leaves_a_battery_it_does_not_hold(
    hass: HomeAssistant, house: House
) -> None:
    """Somebody else's setting is never touched."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("input_select.select_option", MODE, option=HOLDING)
    house.calls.clear()
    assert house.entry
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    assert house.sent() == []
    assert house.mode == HOLDING


async def test_reload_keeps_control_and_waits_before_charging(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """A restart must not slam the battery into grid charging."""
    await charging(house, sky)
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.state("switch", "control") == "on"
    assert house.mode == NORMAL
    await house.tick(2)
    assert house.mode == NORMAL
    assert "after the start" in house.state("sensor", "why")
    await house.minutes(6)
    assert house.mode == CHARGING


async def test_nothing_is_sent_while_home_assistant_starts(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    await charging(house, sky)
    assert house.entry
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    house.calls.clear()
    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await house.minutes(5)
    assert house.sent() == []
    hass.set_state(CoreState.running)
    await house.minutes(1)
    assert house.sent() == []
    await house.minutes(6)
    assert house.mode == CHARGING


async def test_remove_deletes_what_was_learned(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    entry = await house.start()
    await house.minutes(2)
    ir.async_create_issue(
        hass,
        DOMAIN,
        "sums",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="sums",
        translation_placeholders={"detail": "x"},
    )
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    ours = [k for k in hass_storage if k.startswith("hecs.")]
    assert len(ours) == 2
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [k for k in hass_storage if k.startswith("hecs.")] == []
    assert ir.async_get(hass).async_get_issue(DOMAIN, "sums") is None
