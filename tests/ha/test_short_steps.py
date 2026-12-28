# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A plan that follows live prices inside the half hour, when the owner asks for it."""

from __future__ import annotations

from datetime import timedelta
from itertools import pairwise
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.coordinator import SHORT_SLOTS

from .common import House, at
from .test_amber_price_shapes import PLAN, amber_home, rows
from .test_config_flow import to_plan

START = at("2026-06-10T01:00")
SHORT = {**PLAN, "short_steps": True}
PRICES = (0.30, 0.10, 0.30, 0.50, 0.30, 0.20)


def _five(count: int) -> list[tuple[int, int, Any]]:
    return [(1, 5, PRICES[i % 6]) for i in range(count)]


async def _plan(
    hass: HomeAssistant, house: House, plan: dict[str, Any], *runs: Any, **more: Any
) -> list[Any]:
    """Start with these prices, and give the steps of the first plan."""
    amber_home(hass, rows(START, *runs))
    house.freezer.move_to(START + timedelta(seconds=30))
    await house.start({"plan": plan, **more})
    return list(house.hub.data.plan.slots)


async def test_five_minute_prices_get_five_minute_steps(
    hass: HomeAssistant, house: House
) -> None:
    """Near prices are per 5 minutes, later ones per half hour, and so is the plan."""
    slots = await _plan(hass, house, SHORT, *_five(12), (70, 30, 0.3))
    assert [round(s.hours * 60, 1) for s in slots[:14]] == [4.5, *[5] * 11, 30, 30]
    assert [s.buy for s in slots[:12]] == pytest.approx(list(PRICES) * 2)
    for one, two in pairwise(slots):
        assert one.start + timedelta(hours=one.hours) == two.start
    assert sum(s.hours for s in slots) >= 36


async def test_off_the_plan_stays_in_half_hours(
    hass: HomeAssistant, house: House
) -> None:
    """The setting is off unless the owner turns it on."""
    slots = await _plan(hass, house, PLAN, *_five(12), (70, 30, 0.3))
    assert [round(s.hours * 60, 1) for s in slots[:3]] == [29.5, 30, 30]
    assert not house.hub.short_steps


async def test_quarter_hour_prices(hass: HomeAssistant, house: House) -> None:
    """Day-ahead prices per quarter: many steps, and never more than the limit."""
    slots = await _plan(hass, house, SHORT, (160, 15, 0.3))
    lengths = [round(s.hours * 60, 1) for s in slots]
    assert lengths[1:SHORT_SLOTS] == [15] * (SHORT_SLOTS - 1)
    assert set(lengths[SHORT_SLOTS + 1 :]) == {30}
    assert len(slots) <= 200  # what a saved plan can hold
    assert sum(s.hours for s in slots) >= 36


async def test_five_minute_prices_all_day_stop_at_the_limit(
    hass: HomeAssistant, house: House
) -> None:
    """A long list of short prices makes no endless plan."""
    slots = await _plan(hass, house, SHORT, *_five(440))
    assert SHORT_SLOTS < len(slots) <= 200
    assert {round(s.hours * 60) for s in slots[SHORT_SLOTS + 6 :]} == {30}
    assert sum(s.hours for s in slots) >= 36
    # The half hours after the limit still have the true average price.
    assert slots[-1].buy == pytest.approx(sum(PRICES) / 6)


async def test_a_demand_charge_keeps_half_hours(
    hass: HomeAssistant, house: House
) -> None:
    """The network counts that peak in half hours."""
    demand = {
        "demand_rate": 0.4,
        "demand_windows": [{"start": "15:00", "end": "21:00"}],
    }
    await _plan(hass, house, {**SHORT, **demand}, *_five(12), (70, 30, 0.3))
    if house.hub.foresight.demand is None:
        pytest.fail("the demand charge of this test is not read")
    assert not house.hub.short_steps


async def test_a_fixed_plan_ignores_the_setting(
    hass: HomeAssistant, house: House
) -> None:
    """Without live prices there is nothing to follow."""
    plan = {"plan_type": "flat", "base_rate": 0.3, "windows": [], "short_steps": True}
    await house.start({"plan": plan})
    assert not house.hub.short_steps
    assert {round(s.hours * 60) for s in house.hub.data.plan.slots[1:]} == {30}


async def test_the_form_offers_it_and_keeps_only_yes(
    hass: HomeAssistant, place: str
) -> None:
    """Off is how it was, so off leaves nothing behind."""
    hass.states.async_set("sensor.price", "0.28", {"unit_of_measurement": "AUD/kWh"})
    for chosen in (False, True):
        walk = await to_plan(hass)
        await walk.answer("plan", template="live", price_unit="small")
        assert walk.offered()["short_steps"] is False
        await walk.answer(
            "plan_live", live_import="sensor.price", base_rate=30, short_steps=chosen
        )
        await walk.answer("house")
        await walk.answer("alerts")
        await walk.answer("ai")
        assert walk.done["plan"].get("short_steps", False) is chosen
        for entry in hass.config_entries.async_entries("hecs"):
            await hass.config_entries.async_remove(entry.entry_id)
