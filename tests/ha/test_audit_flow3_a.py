# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Settings pages, bill prices, twice-saved inverters and old time zone names."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import links, plan_lookup
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import LinkConfig, Reading
from custom_components.hecs.links import Links

from .common import BASE, FLAT, GRID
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
    start,
    to_plan,
)
from .test_links import SAVED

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


# ------------------------------------------------------------------- lead-140


async def test_lead_140_settings_use_the_running_connection_for_a_twice_saved_one(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The settings do not open a second connection to an inverter HECS is reading."""
    meters(hass)
    one = {**SAVED, "serial": "H34A00TEST0001"}
    options = {**BASE, "links": [one, {**one, "host": "10.0.0.77"}]}
    entry = MockConfigEntry(domain=DOMAIN, title="HECS", options=options)
    entry.add_to_hass(hass)
    running = Links(options)
    running.reading = Reading(pv=3.4, battery=2.0, soc=55)
    entry.runtime_data = SimpleNamespace(links=running)
    opened: list[str] = []

    async def open_link(config: LinkConfig) -> Any:
        opened.append(config.host)
        raise OSError("this inverter takes one program at a time")

    monkeypatch.setattr(links, "open_link", open_link)
    walk = await (await settings(hass, entry)).choose("init", "grid")
    await walk.answer("grid", grid_power=[GRID])
    assert walk.step == "check"
    assert opened == []


async def test_lead_140_a_second_saving_does_not_hide_the_battery_size(
    hass: HomeAssistant, place: str
) -> None:
    """A connection that is not used does not decide what is filled in."""
    one = {**SAVED, "serial": "H34A00TEST0001"}
    stale = {**one, "host": "10.0.0.77", "modes": [], "capacity": None}
    options = {key: value for key, value in BASE.items() if key != "capacity"}
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options={**options, "links": [one, stale]}
    )
    entry.add_to_hass(hass)
    walk = await (await settings(hass, entry)).choose("init", "battery")
    assert walk.offered().get("capacity") == 10.0


# ------------------------------------------------------------------ old zones


@pytest.mark.parametrize(
    ("zone", "step", "errors", "comparison"),
    [
        pytest.param("Australia/West", "plan_synergy", None, True, id="west"),
        # Too far from Synergy's network for HECS to compare its plans there.
        pytest.param("Australia/Eucla", "plan_synergy", None, False, id="eucla"),
        pytest.param(
            "Australia/North", "plan", {"base": "not_published"}, False, id="north"
        ),
        pytest.param("Australia/Perth", "plan_synergy", None, True, id="control_perth"),
    ],
)
async def test_request_zones_homes_left_out_of_published_plans_are_not_searched(
    hass: HomeAssistant,
    monkeypatch: pytest.MonkeyPatch,
    zone: str,
    step: str,
    errors: dict[str, str] | None,
    comparison: bool,
) -> None:
    """Homes the published plans leave out are told so under any name of their zone."""
    await hass.config.async_update(time_zone=zone, currency="AUD", country="AU")
    asked: list[str] = []

    async def retailers(session: object) -> dict[str, str]:
        asked.append("retailers")
        return {"Example Energy": "https://example.com"}

    monkeypatch.setattr(plan_lookup, "retailers", retailers)
    meters(hass)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("check")
    await walk.answer("plan", template="find", price_unit="small")
    assert asked == []
    assert walk.step == step
    assert (walk.result.get("errors") or None) == errors
    said = (walk.result.get("description_placeholders") or {}).get("costs", "")
    assert ("HECS compares these plans by itself" in said) is comparison
