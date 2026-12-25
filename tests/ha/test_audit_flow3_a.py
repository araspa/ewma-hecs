# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Settings pages that are not skipped, and bill prices that are asked about."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import Reading

from .common import FLAT, GRID
from .test_config_flow import (  # noqa: F401 - two of them are fixtures
    BILL,
    HYBRID,
    PLACE,
    Network,
    Reader,
    Walk,
    _do_not_start,
    meters,
    network,
    settings,
    to_plan,
)

# ------------------------------------------------------------------- lead-144


def _old_link(reads: list[str]) -> dict[str, Any]:
    """A solar inverter that was connected earlier, without a battery."""
    return {
        **PLACE.as_dict(),
        "model": "SolaX",
        "modes": [],
        "capacity": None,
        "max_charge": None,
        "max_discharge": None,
        "reads": reads,
    }


@pytest.mark.parametrize(
    ("reads", "grid", "pages"),
    [
        pytest.param(
            ["grid", "pv"],
            None,  # the new inverter does not read the grid, so a sensor is asked
            ["grid", "check", "battery", "check", "inverter"],
            id="lost_meter",
        ),
        pytest.param(
            ["pv"], 1.2, ["battery", "check", "inverter"], id="control_nothing_lost"
        ),
    ],
)
async def test_lead_144_a_new_battery_is_asked_about_after_a_lost_meter(
    hass: HomeAssistant,
    place: str,
    network: Network,  # noqa: F811
    reads: list[str],
    grid: float | None,
    pages: list[str],
) -> None:
    """Who controls a new battery is asked in the same visit as a lost meter."""
    meters(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="HECS",
        options={
            "has_solar": True,
            "has_battery": False,
            "links": [_old_link(reads)],
            "solar_power": ["sensor.test_solar_power"],
            "grid_layout": "net",
            "plan": FLAT,
        },
    )
    entry.add_to_hass(hass)
    network.found = [replace(HYBRID, config=replace(PLACE, host="10.0.0.30"))]
    network.reading = Reading(pv=3.4, grid=grid, battery=2.0, soc=55, load=2.6)

    walk = await (await settings(hass, entry)).choose("init", "connect")
    await walk.choose("connect", "disconnect")
    await walk.answer("disconnect", devices=["0"])
    await (await walk.choose("connect", "scan")).wait()
    await walk.answer("devices")
    await walk.choose("connect", "connect_done")
    shown = []
    # No more pages than these can be left, so a page shown twice cannot loop.
    for _ in pages:
        if walk.result["type"] != "form":
            break
        step = walk.result["step_id"]
        shown.append(step)
        await walk.answer(step, **({"grid_power": [GRID]} if step == "grid" else {}))
    assert shown == pages


# ------------------------------------------------------------------- lead-146


async def _from_a_bill(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, **answer: Any
) -> Walk:
    """The price page, filled in by a pretend AI that read a bill."""
    reader = Reader(
        {
            "plan_name": "Home plan",
            "base_rate": 0.315,
            "export_rate": 0,
            "supply": 1.1,
            "periods": "[]",
            **answer,
        }
    )
    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", reader)
    hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    walk = await to_plan(hass)
    await walk.answer("plan", template="bill", price_unit="small")
    return await walk.answer("plan_bill", ai_task="ai_task.test", bill=BILL)


async def test_lead_146_a_price_read_from_a_bill_is_asked_about_once(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A price an AI read a hundred times too small is questioned, not refused."""
    walk = await _from_a_bill(hass, monkeypatch, base_rate=0.00315)
    assert walk.offered()["base_rate"] == 0.315  # 0.00315 dollars in cents
    await walk.answer("plan_rates")
    assert walk.errors == {"base_rate": "price_from_bill"}
    await walk.answer("plan_rates")  # the same figure again: it is right
    assert walk.step != "plan_rates"
    assert walk.errors == {}


async def test_lead_146_control_a_usual_bill_price_is_not_asked_about(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A usual price from a bill goes through with one press."""
    walk = await _from_a_bill(hass, monkeypatch)
    await walk.answer("plan_rates")
    assert walk.step != "plan_rates"


async def test_lead_146_a_typed_price_is_not_let_through_by_typing_it_twice(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the bill's own figure can be confirmed, not a figure a person typed."""
    walk = await _from_a_bill(hass, monkeypatch, base_rate=0.00315)
    for _ in range(2):
        await walk.answer("plan_rates", base_rate=0.4)
        assert walk.errors == {"base_rate": "price_too_small"}


async def test_lead_146_two_periods_with_one_figure_are_both_asked_about(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Confirming one period does not confirm the next one."""
    period = '"rate": 0.00528, "days": "all", "direction": "import"'
    periods = (
        f'[{{"name": "Morning", "start": "06:00", "end": "09:00", {period}}},'
        f' {{"name": "Evening", "start": "15:00", "end": "21:00", {period}}}]'
    )
    walk = await _from_a_bill(hass, monkeypatch, periods=periods)
    await walk.answer("plan_rates")
    for _ in range(2):
        assert walk.step == "plan_window"
        assert walk.errors == {}
        await walk.answer("plan_window")
        assert walk.errors == {"rate": "price_from_bill"}
        await walk.answer("plan_window")
    assert walk.step != "plan_window"
