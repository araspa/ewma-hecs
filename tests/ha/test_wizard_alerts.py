# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Phone alerts step: in the wizard, skipped, and later in Configure."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import ALERTS, DEFAULT_ALERTS, DEFAULT_TOPICS, DOMAIN

from .common import BASE, GRID
from .test_config_flow import Walk, meters, settings, start


@pytest.fixture(autouse=True)
def _do_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about the forms, not about running HECS."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)


def phones(hass: HomeAssistant, *names: str) -> None:
    """Phones with the Home Assistant app."""

    async def hear(_call: ServiceCall) -> None:
        return None

    for name in names:
        hass.services.async_register("notify", f"mobile_app_{name}", hear)


async def to_alerts(hass: HomeAssistant, *, skip_house: bool = False) -> Walk:
    """A short wizard, as far as Phone alerts."""
    meters(hass)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("check")
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=0.31)
    await walk.answer("house", skip=skip_house)
    assert walk.step == "alerts"
    return walk


async def test_skipping_still_finishes_setup(hass: HomeAssistant, place: str) -> None:
    """Skip for now: set up as a house from before phone alerts."""
    walk = await to_alerts(hass, skip_house=True)
    await walk.answer("alerts", skip=True)
    await walk.answer("ai")
    saved = walk.done
    assert "push_topics" not in saved
    assert "weather" not in saved
    assert saved["alerts"] == list(DEFAULT_ALERTS)
    assert (saved["quiet_start"], saved["quiet_end"]) == ("21:30", "06:30")


async def test_one_phone_is_ticked_for_you(hass: HomeAssistant, place: str) -> None:
    phones(hass, "pixel")
    walk = await to_alerts(hass)
    offered = walk.offered()
    assert offered["notify"] == ["notify.mobile_app_pixel"]
    assert offered["push_topics"] == list(DEFAULT_TOPICS)
    assert offered["report_at"] == "20:00"
    assert walk.result["last_step"] is False
    await walk.answer("alerts")
    await walk.answer("ai")
    saved = walk.done
    assert saved["notify"] == ["notify.mobile_app_pixel"]
    assert saved["push_topics"] == list(DEFAULT_TOPICS)
    assert saved["report_at"] == "20:00"
    assert saved["alerts"] == list(ALERTS)


async def test_two_phones_wait_for_a_choice(hass: HomeAssistant, place: str) -> None:
    phones(hass, "pixel", "ipad")
    walk = await to_alerts(hass)
    assert "notify" not in walk.offered()
    await walk.answer("alerts", push_topics=[])
    await walk.answer("ai")
    assert walk.done["push_topics"] == []


def _entry(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    made = MockConfigEntry(domain=DOMAIN, title="HECS", options={**BASE, **options})
    made.add_to_hass(hass)
    return made


async def test_an_upgrade_shows_what_it_hears_today(hass: HomeAssistant) -> None:
    """Options saved by 1.5.0, with a notify target that no longer exists."""
    entry = _entry(hass, notify=["notify.old_phone"], alerts=["morning", "car"])
    walk = await (await settings(hass, entry)).choose("init", "alerts")
    offered = walk.offered()
    assert offered["notify"] == ["notify.old_phone"]
    assert offered["alerts"] == ["morning", "car"]
    assert offered["push_topics"] == ["safety", "battery", "cars", "loads", "reports"]
    assert offered["report_at"] == "21:00"
    assert "skip" not in offered


async def test_configure_round_trip(hass: HomeAssistant) -> None:
    phones(hass, "pixel")
    entry = _entry(hass)
    walk = await (await settings(hass, entry)).choose("init", "alerts")
    await walk.answer(
        "alerts",
        notify=["notify.mobile_app_pixel"],
        push_topics=["safety", "money"],
        alerts=["health"],
        report_at="19:15:00",
        plug_at="18:45:00",
    )
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    options = entry.options
    assert options["notify"] == ["notify.mobile_app_pixel"]
    assert options["push_topics"] == ["safety", "money"]
    assert options["alerts"] == ["health"]
    assert (options["report_at"], options["plug_at"]) == ("19:15", "18:45")
    walk = await (await settings(hass, entry)).choose("init", "alerts")
    offered = walk.offered()
    assert offered["push_topics"] == ["safety", "money"]
    assert offered["report_at"] == "19:15"
    assert offered["plug_at"] == "18:45"
