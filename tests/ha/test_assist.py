# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A voice assistant can ask why. It can never change anything."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import intent, llm

from custom_components.hecs import assist
from custom_components.hecs.const import DOMAIN

from .common import FRONIUS, House, at
from .test_learning import saved_day, start_with

NAMES = {
    "HecsExplainNow",
    "HecsPlanAhead",
    "HecsCheapestTime",
    "HecsReviewYesterday",
    "HecsCarStatus",
}


def context(hass: HomeAssistant) -> llm.LLMContext:
    """A pretend conversation."""
    return llm.LLMContext(
        platform="test",
        context=Context(),
        language="en",
        assistant="conversation",
        device_id=None,
    )


async def tools(hass: HomeAssistant) -> dict[str, llm.Tool]:
    """The tools a language model is handed."""
    api = await llm.async_get_api(hass, DOMAIN, context(hass))
    return {tool.name: tool for tool in api.tools}


async def call(hass: HomeAssistant, name: str, **args: Any) -> dict[str, Any]:
    """Use one tool the way a language model does."""
    api = await llm.async_get_api(hass, DOMAIN, context(hass))
    result = await api.async_call_tool(llm.ToolInput(tool_name=name, tool_args=args))
    assert result.error is False
    return dict(result.data)


async def ask(hass: HomeAssistant, name: str, **slots: Any) -> str:
    """Ask the way Home Assistant's own Assist does."""
    response = await intent.async_handle(
        hass, "conversation", name, {k: {"value": v} for k, v in slots.items()}
    )
    return str(response.speech["plain"]["speech"])


async def test_every_tool_only_reads(house: House) -> None:
    await house.start()
    found = await tools(house.hass)
    assert set(found) == {f"hecs_{key}" for key in assist.ANSWERS}
    for tool in found.values():
        assert tool.annotations.read_only is True
        assert tool.annotations.destructive is False
        assert tool.integration == DOMAIN
        assert tool.description
    assert {h.intent_type for h in intent.async_get(house.hass)} >= NAMES


async def test_why_is_the_battery_doing_that(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T02:00"))
    await house.add_inverter()
    await house.start(FRONIUS)
    await house.control()
    await house.minutes(6)
    house.calls.clear()
    now = await call(house.hass, "hecs_now")
    assert now["in_control"] is True
    assert now["reason"] == house.hub.data.why
    assert len(now["reason"]) > 10
    assert now["battery_is"] in assist.DOING.values()
    assert now["battery_percent"] == round(house.hub.data.meters.soc)
    assert "note" not in now
    said = await ask(house.hass, "HecsExplainNow")
    assert now["reason"] in said
    assert "in control: yes" in said
    assert house.sent() == []  # asking never reaches the inverter


async def test_it_says_when_it_is_only_watching(house: House) -> None:
    await house.start()
    now = await call(house.hass, "hecs_now")
    assert now["in_control"] is False
    assert "only watching" in now["note"]


async def test_the_plan_ahead_is_a_few_steps(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T02:00"))
    await house.start()
    await house.minutes(6)
    plan = await call(house.hass, "hecs_plan")
    steps = plan["steps"]
    assert 1 <= len(steps) <= assist.MOST_STEPS
    doing = [s["battery_will_be"] for s in steps]
    assert all(a != b for a, b in itertools.pairwise(doing))
    assert plan["battery_lowest"]["percent"] >= 0
    assert plan["house_use_tomorrow_kwh"] > 0


async def test_the_cheapest_time_is_in_the_cheap_hours(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T16:00"))  # peak now, cheap overnight
    await house.start()
    await house.minutes(6)
    found = await call(house.hass, "hecs_cheapest", hours=3)
    assert found["for_hours"] == 3
    assert found["price_then"] < found["price_now"]
    slots = house.hub.data.plan.slots
    cheap = min(s.buy for s in slots)
    if found["on_spare_sun"]:  # sun that would be sold is cheaper than any tariff
        assert found["price_then"] < cheap
    else:
        assert found["price_then"] == pytest.approx(cheap, abs=0.02)
    said = await ask(house.hass, "HecsCheapestTime", hours=3)
    assert "start at: " in said


async def test_yesterday_in_words(house: House, hass_storage: dict[str, Any]) -> None:
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0, soc=10.0)
    await start_with(house, hass_storage, rows)
    assert "note" in await call(house.hass, "hecs_yesterday")
    await house.minutes(4)
    found = await call(house.hass, "hecs_yesterday")
    assert found["day"] == "2026-06-10"
    assert found["missed_saving"] == pytest.approx(
        float(house.state("sensor", "missed_saving")), abs=0.01
    )
    assert found["main_reason"].startswith("The battery ran short")
    assert found["days_judged"] == 1


async def test_no_car_is_said_plainly(house: House) -> None:
    await house.start()
    assert await call(house.hass, "hecs_cars") == {"note": "No car is set up in HECS."}


async def test_the_doors_close_with_the_last_house(house: House) -> None:
    entry = await house.start()
    hass = house.hass
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert not NAMES & {h.intent_type for h in intent.async_get(hass)}
    with pytest.raises(HomeAssistantError):
        await llm.async_get_api(hass, DOMAIN, context(hass))
    assert await hass.config_entries.async_setup(entry.entry_id)  # and open again
    await hass.async_block_till_done()
    assert set(await tools(hass)) == {f"hecs_{key}" for key in assist.ANSWERS}


@pytest.mark.parametrize("hours", ["nan", "inf", "100", "0.1"])
def test_a_question_cannot_ask_for_impossible_hours(hours: str) -> None:
    """A language model's arguments are checked before any answer is worked out."""
    schema = assist.vol.Schema(assist.ANSWERS["cheapest"][3])
    with pytest.raises(assist.vol.Invalid):
        schema({"hours": hours})
    assert schema({"hours": "3"}) == {"hours": 3.0}
