# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Paid off and this year against last: sensors, settings and the saved days."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.daybook import Day
from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import House

COST = {"solar_cost": 5000.0, "solar_since": "2020-01-01"}


def _keys(house: House) -> set[str]:
    assert house.entry is not None
    registry = er.async_get(house.hass)
    found = er.async_entries_for_config_entry(registry, house.entry.entry_id)
    return {e.unique_id.removeprefix(f"{house.entry.entry_id}_") for e in found}


async def test_no_paid_off_sensor_without_a_cost(house: House) -> None:
    await house.start()
    assert not _keys(house) & {"payback", "solar_payback", "battery_payback"}


async def test_the_solar_sensor_adds_up_the_days(house: House) -> None:
    await house.start(COST)
    assert "solar_payback" in _keys(house)
    assert "battery_payback" not in _keys(house)
    today = dt_util.now().date()
    for ago in range(1, 101):
        line = Day(86400, 1, 1, 0, 2, 1, 0.3, 2.0, 0.5)
        house.hub.daybook.days[today - timedelta(days=ago)] = line
    house.hub.forget_bills()
    await house.tick()
    state = house.hass.states.get(house.entity("sensor", "solar_payback"))
    assert state
    assert float(state.state) == 3.0  # 150 of 5000
    assert state.attributes["saved"] == 150.0
    assert state.attributes["left"] == 4850.0
    assert state.attributes["days_measured"] == 100
    page = await house.call("hecs.get_dashboard")
    assert page
    assert "Paid off" in page["yaml"]


async def test_a_damaged_day_book_does_not_stop_hecs(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    entry = await house.start(COST)
    await hass.config_entries.async_unload(entry.entry_id)
    key = f"hecs.{entry.entry_id}.days"
    hass_storage[key] = {"version": 1, "key": key, "data": {"days": ["broken"]}}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.daybook.days == {}


async def test_the_settings_page_asks_for_a_start_day(
    hass: HomeAssistant, house: House
) -> None:
    entry = await house.start()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "payback" in result["menu_options"]
    flow = result["flow_id"]
    result = await hass.config_entries.options.async_configure(
        flow, {"next_step_id": "payback"}
    )
    result = await hass.config_entries.options.async_configure(
        flow, {"solar_cost": 5000}
    )
    assert result["errors"] == {"solar_since": "payback_date_needed"}
    result = await hass.config_entries.options.async_configure(flow, COST)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.options["solar_cost"] == 5000
    assert "solar_payback" in _keys(house)


async def test_the_settings_page_refuses_a_day_ahead_and_two_kinds_of_sum(
    hass: HomeAssistant, house: House
) -> None:
    entry = await house.start()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    await hass.config_entries.options.async_configure(flow, {"next_step_id": "payback"})
    result = await hass.config_entries.options.async_configure(
        flow, {"solar_cost": 5000, "solar_since": "2999-01-01"}
    )
    assert result["errors"] == {"solar_since": "payback_date_future"}
    result = await hass.config_entries.options.async_configure(
        flow, COST | {"payback_cost": 9000}
    )
    assert result["errors"] == {"payback_cost": "payback_one_or_both"}
    assert "solar_cost" not in entry.options


async def test_diagnostics_leave_out_the_costs_and_days(
    hass: HomeAssistant, house: House
) -> None:
    entry = await house.start(COST | {"solar_cost": 8642713.0})
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    assert "8642713" not in text
    assert "2020-01-01" not in text


async def test_this_year_is_set_against_last_year(house: House) -> None:
    await house.start()
    entity = house.entity("sensor", "year_comparison")
    state = house.hass.states.get(entity)
    assert state
    assert state.state == "unknown"
    today = dt_util.now().date()
    yesterday = today - timedelta(days=1)
    house.hub.daybook.days[yesterday] = Day(86400, 1, 8, 0, 8, 0, 2.4, 0, 0)
    before = yesterday.replace(year=yesterday.year - 1)
    house.hub.daybook.days[before] = Day(86400, 1, 10, 0, 10, 0, 3.0, 0, 0)
    house.hub.forget_bills()
    await house.tick()
    state = house.hass.states.get(entity)
    assert state
    assert float(state.state) == -0.6
    assert state.attributes["days_compared"] == 1
    assert state.attributes["this_year"]["bought_kwh"] == 8
    assert state.attributes["last_year"]["bought_kwh"] == 10
