# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Every action HECS adds."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
import voluptuous as vol
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template

from custom_components.hecs.core.ledger import HourRow

from .common import CHARGING, FLAT, FRONIUS, TOU, House, at, hours, part


def remember(house: House, days: int) -> None:
    """Some history: sun at noon, a steady load, all of it bought or sold."""
    now = int(house.freezer().timestamp()) // 3600 * 3600
    for back in range(1, days * 24 + 1):
        ts = now - back * 3600
        hour = ((ts // 3600) + 10) % 24  # Queensland
        pv = 4.0 if 10 <= hour < 15 else 0.0
        house.hub.ledger.rows[ts] = HourRow(
            ts=ts,
            pv=pv,
            load=1.0,
            grid_in=max(1.0 - pv, 0.0),
            grid_out=max(pv - 1.0, 0.0),
            cost=max(1.0 - pv, 0.0) * 0.3,
            credit=max(pv - 1.0, 0.0) * 0.05,
            seconds=3600,
        )


async def test_best_time_is_the_cheap_night(house: House) -> None:
    await house.start({"has_solar": False, "has_battery": False})
    await house.jump(at("2026-06-10T16:00"))
    answer = await house.call("hecs.best_time", minutes=120, power=2.0)
    assert answer
    start, end = at(answer["start"]), at(answer["end"])
    assert at("2026-06-11T00:00") <= start <= at("2026-06-11T04:00")
    assert end - start == hours(2)
    assert answer["cost"] == pytest.approx(4 * 0.08, abs=0.01)
    assert answer["cost_if_started_now"] == pytest.approx(4 * 0.60, abs=0.01)


async def test_a_question_asked_while_a_plan_is_made_gets_an_answer(
    house: House,
) -> None:
    """The slots and the plan change together, never one before the other."""
    await house.start({"plan": TOU})
    hub = house.hub
    before = len(hub.slots)
    answers: list[dict[str, Any]] = []
    real = hub._one_plan

    def asked_meanwhile(*args: Any) -> Any:
        answers.append(hub.best_time(60, 1.0, None))
        return real(*args)

    hub._one_plan = asked_meanwhile  # type: ignore[method-assign]
    # Under two minutes before the half hour the first slot joins the next one.
    await house.jump(at("2026-06-10T01:28:30"))
    assert len(hub.slots) != before
    assert answers
    assert all("start" in answer for answer in answers)


async def test_best_time_waits_for_replacement_after_withdrawal(house: House) -> None:
    """A read-only query waits through empty updates and never acts."""
    await house.start({"has_solar": False, "has_battery": False})
    hub = house.hub
    old_slots, hub.slots = hub.slots, []
    before = len(hub._listeners)
    calls = house.sent()
    task = asyncio.create_task(house.call("hecs.best_time", minutes=60, power=1))
    try:
        for _ in range(10):
            await asyncio.sleep(0)
            if len(hub._listeners) > before:
                break
        assert len(hub._listeners) == before + 1
        hub.async_update_listeners()
        await asyncio.sleep(0)
        assert not task.done()
        hub.slots = old_slots
        hub.async_update_listeners()
        result = await asyncio.wait_for(task, timeout=5)
        assert result
        assert "start" in result
        assert len(hub._listeners) == before
        assert house.sent() == calls
    finally:
        if not task.done():
            task.cancel()


async def test_best_time_before_a_deadline(house: House) -> None:
    await house.start({"has_solar": False, "has_battery": False})
    await house.jump(at("2026-06-10T16:00"))
    answer = await house.call(
        "hecs.best_time", minutes=60, power=1.0, before="2026-06-10 23:00:00"
    )
    assert answer
    assert at(answer["start"]) >= at("2026-06-10T21:00")
    assert at(answer["end"]) <= at("2026-06-10T23:00")
    with pytest.raises(HomeAssistantError, match="does not fit"):
        await house.call(
            "hecs.best_time", minutes=120, power=1.0, before="2026-06-10 17:00:00"
        )


async def test_best_time_counts_spare_sun_in_both_costs(house: House, sky: Any) -> None:
    """Started at noon the machine runs on spare sun, so now must not look dear."""
    sky.peak = 1000
    house.freezer.move_to(at("2026-06-10T11:00:10"))
    house.pv, house.load, house.soc = 4.5, 0.3, 100
    await house.start({"plan": {**FLAT, "export_rate": 0.0}})
    answer = await house.call("hecs.best_time", minutes=60, power=1.0)
    assert answer
    assert answer["cost_if_started_now"] == pytest.approx(0.0, abs=0.02)
    assert answer["cost"] <= answer["cost_if_started_now"]


async def test_what_if(house: House) -> None:
    await house.start()
    with pytest.raises(ServiceValidationError, match="a week of history"):
        await house.call("hecs.what_if", battery_kwh=20)
    remember(house, 10)
    small = await house.call("hecs.what_if", battery_kwh=5)
    large = await house.call("hecs.what_if", battery_kwh=15)
    assert small
    assert large
    # Both are worked out, so neither may be called measured.
    assert set(small) == {
        "days",
        "self_use_cost",
        "simulated_cost",
        "difference_per_year",
        "battery_kwh",
    }
    assert (small["battery_kwh"], large["battery_kwh"]) == (5, 15)
    assert large["simulated_cost"] < small["simulated_cost"]
    assert small["simulated_cost"] <= small["self_use_cost"]
    more = await house.call("hecs.what_if", battery_kwh=15, solar_scale=2)
    assert more
    assert more["simulated_cost"] < large["simulated_cost"]


async def test_compare_plans(house: House) -> None:
    dear = part("plan", "p1", "Dear", {**TOU, "plan_name": "Dear", "base_rate": 0.9})
    await house.start(parts=[dear])
    with pytest.raises(ServiceValidationError, match="no full day"):
        await house.call("hecs.compare_plans", days=30)
    remember(house, 8)
    answer = await house.call("hecs.compare_plans", days=30)
    assert answer
    assert answer["days"] == 8
    assert [p["plan"] for p in answer["plans"]] == ["Test plan", "Dear"]
    assert all(p["comparable"] for p in answer["plans"])


async def test_charge_battery(house: House) -> None:
    await house.start()
    with pytest.raises(HomeAssistantError, match="cannot charge this battery"):
        await house.call("hecs.charge_battery")


async def test_charge_battery_now_and_back(house: House) -> None:
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    with pytest.raises(HomeAssistantError, match="control first"):
        await house.call("hecs.charge_battery")
    await house.control()
    await house.call("hecs.charge_battery", target=52, power=2)
    await house.tick()
    assert house.mode == CHARGING
    assert house.sent("input_number.set_value")[0][1]["value"] == 2000
    assert "asked" in house.state("sensor", "why")
    await house.minutes(10)
    assert 51.5 < house.soc < 53  # at the target it stops
    assert house.mode != CHARGING
    await house.call("button.press", house.entity("button", "charge_battery"))
    await house.minutes(2)
    assert house.mode == CHARGING
    await house.call("button.press", house.entity("button", "back_to_auto"))
    await house.minutes(2)
    assert house.mode != CHARGING


async def test_bad_events_are_refused(house: House) -> None:
    await house.start()
    for wrong in (
        {"start": "2026-06-10 18:00:00", "end": "2026-06-10 17:00:00"},
        {"start": "2026-06-09 18:00:00", "end": "2026-06-09 19:00:00"},
    ):
        with pytest.raises(ServiceValidationError, match="end has to be after"):
            await house.call("hecs.set_event", price=0, **wrong)


async def test_events_can_be_cleared(house: House) -> None:
    await house.start()
    when = {"start": "2026-06-10 18:00:00", "end": "2026-06-10 19:00:00"}
    await house.call("hecs.set_event", price=0, **when)
    assert len(house.hub.tariff.events) == 1
    await house.call("hecs.clear_events")
    assert house.hub.tariff.events == []


async def test_dashboard_only_uses_entities_that_exist(
    hass: HomeAssistant, house: House
) -> None:
    load = {"name": "Pump", "kind": "pool", "entity": "switch.test_pump", "kw": 1.0}
    entry = await house.start(parts=[part("load", "pump", "Pump", load)])
    answer = await house.call("hecs.get_dashboard")
    assert answer
    view = yaml.safe_load(answer["yaml"])
    ours = {
        e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("entity"), str):
                found.add(node["entity"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(view)
    assert len(found) > 15
    assert found <= ours


def _cards(node: Any) -> list[dict[str, Any]]:
    """Every card and row in a dashboard, nested ones included."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        found.append(node)
        for value in node.values():
            found += _cards(value)
    elif isinstance(node, list):
        for value in node:
            found += _cards(value)
    return found


async def test_dashboard_shows_what_matters_first(house: House) -> None:
    await house.start()
    view = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    card = yaml.safe_load((await house.call("hecs.get_control_card"))["yaml"])
    review = house.entity("sensor", "review")
    health = house.entity("sensor", "health")

    # The top of both says what HECS is doing, what needs you and what changed.
    plan = view["sections"][0]["cards"][1]["content"]
    top = card["cards"][0]["content"]
    for words in (plan, top):
        assert review in words
        assert health in words
        assert "Needs you" in words

    # A flow with no power, and a time that never comes, are not shown.
    tiles = [c for c in _cards(view) if c.get("type") == "tile"]
    shown_when = {t["entity"]: t.get("visibility") for t in tiles}
    low = house.entity("sensor", "runs_low_at")
    assert shown_when[low][0]["state_not"][0] == "unknown"
    flow = shown_when[house.entity("sensor", "flow_grid_house")]
    assert flow[0]["condition"] == "numeric_state"
    assert flow[0]["above"] > 0

    # One tap on an icon never turns control on or presses a button.
    pressable = [t for t in tiles if t["entity"].startswith(("switch.", "button."))]
    assert house.entity("switch", "control") in {t["entity"] for t in pressable}
    assert all(t["icon_tap_action"] == {"action": "none"} for t in pressable)
    rows = _cards(card)
    assert any(
        r.get("type") == "conditional" and r["row"]["entity"] == low for r in rows
    )
    filters = [r for r in rows if r.get("type") == "entity-filter"]
    assert len(filters) == 1
    assert filters[0]["show_empty"] is False

    # No heading switch that turns every switch on at once.
    lists = [r for r in rows if r.get("type") == "entities"]
    assert lists
    assert all(r["show_header_toggle"] is False for r in lists)

    # Nothing that cuts names short: no glance, no row of tiles.
    types = {c.get("type") for c in rows}
    assert not types & {"glance", "horizontal-stack"}

    # A slider row keeps a name short enough for a 320 px screen.
    named = {r["entity"]: r.get("name") for r in rows if "entity" in r}
    assert named[house.entity("number", "reserve")] == "Reserve"

    # Every part of the page and the card is there, under its own heading.
    headings = [c["heading"] for c in _cards(view) if c.get("type") == "heading"]
    assert headings[0] == "Plan"
    assert sorted(headings) == [
        "Choices",
        "How well it knows the house",
        "Metered vs modelled",
        "Money",
        "Now",
        "Plan",
        "Safety",
        "Where the power is going",
    ]
    assert len(set(headings)) == len(headings)
    titles = [c.get("title") or c.get("card", {}).get("title") for c in card["cards"]]
    assert titles[1:4] == ["Control", "Where the power is going", "Now"]


STAGES = [
    ("learning", "watching and learning"),
    ("ready", "Turn on **Control** when you are ready"),
    ("control", "Turn off **Control** to take it back"),
    ("watching", "HECS only watches"),
    ("unavailable", "HECS is not reporting right now"),
]


@pytest.mark.parametrize(("stage", "words"), STAGES)
async def test_the_card_says_what_each_stage_means(
    hass: HomeAssistant, house: House, stage: str, words: str
) -> None:
    await house.start()
    card = yaml.safe_load((await house.call("hecs.get_control_card"))["yaml"])
    hass.states.async_set(house.entity("sensor", "stage"), stage, {"days_to_go": 3})
    text = Template(card["cards"][0]["content"], hass).async_render(parse_result=False)
    assert words in text
    assert [w for s, w in STAGES if s != stage and w in text] == []


async def test_the_card_leaves_out_what_the_house_no_longer_has(
    hass: HomeAssistant, house: House
) -> None:
    """The registry keeps old battery rows. The card and the page do not show them."""
    entry = await house.start()
    reserve = house.entity("number", "reserve")
    assert reserve in (await house.call("hecs.get_control_card"))["yaml"]
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "has_battery": False}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert er.async_get(hass).async_get(reserve)  # still in the registry
    assert reserve not in (await house.call("hecs.get_control_card"))["yaml"]
    assert reserve not in (await house.call("hecs.get_dashboard"))["yaml"]


async def test_actions_without_a_running_house(
    hass: HomeAssistant, house: House
) -> None:
    entry = await house.start()
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(ServiceValidationError, match="not running"):
        await house.call("hecs.back_to_auto")


@pytest.mark.parametrize("price", [60, -6, "nan"])
def test_an_event_price_must_be_a_real_price(price: Any) -> None:
    """Dollars per kWh, in the same range the action's own form allows."""
    from custom_components.hecs.services import SET_EVENT  # noqa: PLC0415

    with pytest.raises(vol.Invalid, match="price"):
        SET_EVENT({"price": price})
    assert SET_EVENT({"price": 0.3})["price"] == 0.3
