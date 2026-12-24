# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An AI task is optional. No permission or cloud request is implicit."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hecs import second_opinion

from .test_config_flow import Walk, settings
from .test_wizard_alerts import _entry, to_alerts

TASK = "ai_task.forecast"
OTHER = "ai_task.comparison"


@pytest.fixture(autouse=True)
def _no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)


def _task(hass: HomeAssistant, entity_id: str = TASK) -> None:
    hass.states.async_set(entity_id, "unknown", {"supported_features": 1})


def _tasks(walk: Walk) -> set[str]:
    field = walk.result["data_schema"].schema["ai_choice"]
    return {item["value"] for item in field.config["options"]}


async def _first(hass: HomeAssistant) -> Walk:
    walk = await to_alerts(hass)
    await walk.answer("alerts", skip=True)
    assert walk.step == "ai"
    return walk


async def test_no_ai_setup_and_no_provider_needed(
    hass: HomeAssistant, place: str
) -> None:
    walk = await _first(hass)
    assert _tasks(walk) == {"skip", "refresh"}
    assert walk.offered() == {"ai_choice": "skip"}
    assert walk.result["description_placeholders"]["count"] == "0"
    await walk.answer("ai")
    assert walk.done["ai_seen"]
    assert "ai_task" not in walk.done


async def test_discovery_and_explicit_permissions(
    hass: HomeAssistant, place: str
) -> None:
    walk = await _first(hass)
    # The state of a newly created AI task can be unknown until its first request.
    _task(hass)
    hass.states.async_set(OTHER, "unavailable", {"supported_features": 1})
    hass.states.async_set("ai_task.images", "unknown", {"supported_features": 4})
    hass.states.async_set("ai_task.unconfirmed", "unknown")
    disabled = er.async_get(hass).async_get_or_create(
        "ai_task", "test", "disabled", disabled_by=er.RegistryEntryDisabler.USER
    )
    _task(hass, disabled.entity_id)
    await walk.answer("ai", ai_choice="refresh")
    assert walk.result["description_placeholders"]["count"] == "1"
    assert _tasks(walk) == {"skip", "refresh", TASK}
    assert walk.offered() == {"ai_choice": "skip", "ai_test": False}
    await walk.answer("ai", ai_choice=TASK)
    assert walk.step == "ai_settings"
    assert walk.result["description_placeholders"]["task"] == TASK
    assert walk.result["description_placeholders"]["check"] == ""
    shown = walk.offered()
    assert not shown["ai_consent"]
    assert not shown["ai_vote"]
    assert not shown["ai_review"]
    assert not shown["ai_free"]
    assert shown["ai_monthly_calls"] == 31
    assert shown["ai_call_cost"] == shown["ai_budget"] == 0
    await walk.answer("ai_settings")
    assert walk.errors == {"ai_consent": "ai_consent"}
    await walk.answer("ai_settings", ai_consent=True)
    saved = walk.done
    assert saved["ai_seen"]
    assert saved["ai_task"] == TASK
    assert not saved["ai_vote"]
    assert not saved["ai_review"]
    assert not set(saved).intersection(
        {"ai_consent", "ai_test", "ai_choice", "ai_calendar", "ai_back"}
    )


async def test_test_request_needs_its_own_permission(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    _task(hass)
    entry = _entry(hass, watch_only=True)
    check = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(second_opinion, "async_test_ai_task", check)
    menu = await settings(hass, entry)
    assert "ai" in menu.result["menu_options"]
    walk = await menu.choose("init", "ai")
    await walk.answer("ai", ai_test=True)
    assert walk.errors == {"ai_choice": "ai_test_task"}
    check.assert_not_awaited()
    await walk.answer("ai", ai_choice=TASK, ai_test=True)
    check.assert_awaited_once_with(hass, TASK)
    assert walk.errors == {"ai_test": "ai_test_failed"}
    assert not walk.offered()["ai_test"]
    assert "ai_task" not in entry.options
    await walk.answer("ai", ai_test=True)
    assert walk.result["description_placeholders"]["check"]
    assert check.await_count == 2
    assert not walk.offered()["ai_consent"]
    await walk.answer("ai_settings", ai_back=True)
    await walk.answer("ai")
    assert "ai_task" not in entry.options
    assert entry.options["watch_only"]
    assert check.await_count == 2


async def test_vanished_task_and_wrong_calendar_block_sharing(
    hass: HomeAssistant,
) -> None:
    _task(hass)
    entry = _entry(hass)
    walk = await (await settings(hass, entry)).choose("init", "ai")
    await walk.answer("ai", ai_choice=TASK)
    await walk.answer("ai_settings", ai_consent=True, ai_calendar="calendar.missing")
    assert walk.errors == {"ai_calendar": "ai_bad_calendar"}
    assert not walk.result["data_schema"].schema["sharing"].options["collapsed"]
    hass.states.async_remove(TASK)
    await walk.answer("ai_settings", ai_consent=True, ai_calendar=None)
    assert walk.errors == {"base": "ai_unavailable"}
    await walk.answer("ai_settings", ai_back=True)
    assert TASK not in _tasks(walk)
    await walk.answer("ai")
    assert "ai_task" not in entry.options


async def test_cost_controls_reject_ambiguous_limits(hass: HomeAssistant) -> None:
    _task(hass)
    entry = _entry(hass)
    walk = await (await settings(hass, entry)).choose("init", "ai")
    await walk.answer("ai", ai_choice=TASK)
    await walk.answer(
        "ai_settings", ai_consent=True, ai_monthly_calls=1.5, ai_budget=10
    )
    assert walk.errors == {"ai_monthly_calls": "ai_calls", "ai_budget": "ai_budget"}
    assert not walk.result["data_schema"].schema["costs"].options["collapsed"]
    await walk.answer(
        "ai_settings",
        ai_consent=True,
        ai_monthly_calls=62,
        ai_free=True,
        ai_call_cost=0.25,
    )
    assert walk.errors == {"ai_call_cost": "ai_price"}
    await walk.answer("ai_settings", ai_consent=True, ai_free=False)
    assert entry.options["ai_monthly_calls"] == 62
    assert entry.options["ai_call_cost"] == 0.25
    assert entry.options["ai_budget"] == 10


async def test_old_settings_preserved_until_an_explicit_choice(
    hass: HomeAssistant,
) -> None:
    _task(hass)
    _task(hass, OTHER)
    hass.states.async_set("calendar.work", "off")
    entry = _entry(
        hass, ai_task=TASK, ai_vote=True, ai_calendar="calendar.work", watch_only=True
    )
    before = dict(entry.options)
    walk = await (await settings(hass, entry)).choose("init", "alerts")
    assert "ai_task" not in walk.offered()
    await walk.answer("alerts")
    assert all(
        entry.options[k] == before[k] for k in ("ai_task", "ai_vote", "ai_calendar")
    )
    walk = await (await settings(hass, entry)).choose("init", "ai")
    assert walk.offered()["ai_choice"] == "keep"
    await walk.answer("ai")
    assert entry.options["ai_task"] == TASK
    assert entry.options["ai_vote"]
    assert entry.options["ai_seen"]
    walk = await (await settings(hass, entry)).choose("init", "ai")
    await walk.answer("ai", ai_choice=TASK)
    assert walk.offered()["ai_vote"]
    assert walk.offered()["ai_calendar"] == "calendar.work"
    await walk.answer(
        "ai_settings", ai_consent=True, ai_review=True, ai_free=True, ai_monthly_calls=0
    )
    assert entry.options["ai_free"]
    assert entry.options["ai_review"]
    assert entry.options["ai_monthly_calls"] == 0
    walk = await (await settings(hass, entry)).choose("init", "ai")
    await walk.answer("ai", ai_choice=OTHER)
    assert not walk.offered()["ai_vote"]
    assert not walk.offered()["ai_review"]
    assert not walk.offered()["ai_free"]
    assert "ai_calendar" not in walk.offered()
    await walk.answer("ai_settings", ai_consent=True)
    assert entry.options["ai_task"] == OTHER
    assert "ai_calendar" not in entry.options
    assert entry.options["watch_only"]
    hass.states.async_remove(OTHER)
    walk = await (await settings(hass, entry)).choose("init", "ai")
    await walk.answer("ai", ai_choice="off")
    assert {k for k in entry.options if k.startswith("ai_")} == {"ai_seen"}
    assert entry.options["watch_only"]
