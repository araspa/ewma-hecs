# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what a voice answer really carries, asked of the running program."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import House, at
from .test_assist import call
from .test_audit_ev_b import Wallbox
from .test_cars import begin
from .test_learning import saved_day, start_with


async def _judged_day(
    house: House,
    hass_storage: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    **options: Any,
) -> dict[str, Any]:
    """What a voice answer says of 10 June, with an AI that always answers."""

    async def ai(_hass: HomeAssistant, **_question: Any) -> Any:
        return SimpleNamespace(
            data={"note": "Bought all day at the peak.", "tip": "Run it at noon."}
        )

    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", ai)
    house.hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0, soc=10.0)
    await start_with(house, hass_storage, rows, ai_task="ai_task.test", **options)
    await house.minutes(4)
    found = await call(house.hass, "hecs_yesterday")
    assert found["day"] == "2026-06-10"
    return found


async def test_lead_93_a_voice_answer_carries_the_review_note(
    house: House, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The note and the tip the AI wrote on yesterday are in the voice answer."""
    found = await _judged_day(house, hass_storage, monkeypatch, ai_review=True)
    assert found["ai_note"] == "Bought all day at the peak."
    assert found["ai_tip"] == "Run it at noon."


async def test_lead_93_control_no_note_when_the_ai_is_not_asked(
    house: House, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the AI review off, the voice answer has the day but no note."""
    found = await _judged_day(house, hass_storage, monkeypatch)
    assert found["ai_note"] is None
    assert found["ai_tip"] is None
    assert found["main_reason"].startswith("The battery ran short")


@pytest.mark.parametrize(
    ("spot", "plugged", "at_home"),
    [
        ("home", True, True),
        ("home", False, True),
        ("not_home", False, False),
        ("Work", True, False),  # the name of a zone away from home
        ("unavailable", True, None),  # not known is not the same as away
    ],
)
async def test_lead_93_a_voice_answer_says_where_the_car_is(
    house: House, spot: str, plugged: bool, at_home: bool | None
) -> None:
    """The voice answer says for each car whether it is home and plugged in."""
    charger = Wallbox(house)
    charger.place, charger.plugged = spot, plugged
    house.soc = 100
    await charger.add()
    await begin(house, "2026-06-10T11:00")
    await house.minutes(1)
    found = await call(house.hass, "hecs_cars")
    assert [car["name"] for car in found["cars"]] == ["Test car"]
    assert found["cars"][0]["at_home"] is at_home
    assert found["cars"][0]["plugged_in"] is plugged
