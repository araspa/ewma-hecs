# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a guessed battery level is not shown as known."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.components.image import async_get_image
from homeassistant.core import HomeAssistant

from custom_components.hecs.assist import coming_up
from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import House, at
from .test_push import Mobile

PANEL = "sensor.test_panel_level"


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


async def midday(house: House, level: str, **options: Any) -> None:
    """A house whose battery level comes from a panel reading this, at midday."""
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    house.pv = 2.0
    house.hass.states.async_set(
        PANEL, level, {"unit_of_measurement": "%", "device_class": "battery"}
    )
    await house.start({"battery_soc": PANEL, "min_soc": 20, **options})
    await house.tick(4)


async def shown(hass: HomeAssistant, house: House) -> dict[str, Any]:
    """Every battery level and money figure of the plan that a person can see."""
    why = house.attributes("sensor", "why")
    answer = coming_up(house.hub)
    picture = await async_get_image(hass, house.entity("image", "plan"))
    found = await async_get_config_entry_diagnostics(hass, house.entry)
    assert why["plan"] and answer["steps"] and found["plan"]  # there is a plan
    return {
        "rows": {row["battery"] for row in why["plan"]},
        "energy_cost": why["energy_cost"],
        "wear_cost": why["wear_cost"],
        "discharged_kwh": why["discharged_kwh"],
        "target_soc": why["target_soc"],
        "plan_cost": house.state("sensor", "plan_cost"),
        "stored_value": house.state("sensor", "stored_value"),
        "picture_has_battery": b">Battery<" in picture.content,
        "picture_has_low": b">Low " in picture.content,
        "assistant_steps": {s["battery_percent_at_slot_end"] for s in answer["steps"]},
        "assistant_lowest": "battery_lowest" in answer,
        "diagnostics": {row[2] for row in found["plan"]},
    }


async def test_cardsplan_01_an_unknown_level_gives_no_battery_numbers_or_cost(
    hass: HomeAssistant, house: House
) -> None:
    """While the battery level is unknown, the plan shows no level and no money."""
    await midday(house, "unavailable")
    assert house.hub.data.meters.soc is None
    assert await shown(hass, house) == {
        "rows": {None},
        "energy_cost": None,
        "wear_cost": None,
        "discharged_kwh": None,
        "target_soc": None,
        "plan_cost": "unknown",
        "stored_value": "unknown",
        "picture_has_battery": False,
        "picture_has_low": False,
        "assistant_steps": {None},
        "assistant_lowest": False,
        "diagnostics": {None},
    }
    # At midday nothing is being charged, so give the plan a level to charge to:
    # with a guessed battery level that one is a guess too.
    hub = house.hub
    hub.data.plan = replace(hub.data.plan, target_soc=80.0)
    hub.async_update_listeners()
    assert house.attributes("sensor", "why")["target_soc"] is None


async def test_cardsplan_01_a_known_level_still_gives_them(
    hass: HomeAssistant, house: House
) -> None:
    """With a known level the plan shows a level for every step, and its money."""
    await midday(house, "60")
    seen = await shown(hass, house)
    assert all(20 <= level <= 100 for level in seen.pop("rows"))
    assert all(20 <= level <= 100 for level in seen.pop("assistant_steps"))
    assert all(20 <= level <= 100 for level in seen.pop("diagnostics"))
    assert seen.pop("plan_cost") != "unknown"
    assert seen.pop("stored_value") != "unknown"
    assert seen.pop("target_soc") is None  # nothing is being charged at midday
    assert None not in seen.values()
    assert seen["picture_has_battery"] and seen["picture_has_low"]
    assert seen["assistant_lowest"]


@pytest.mark.parametrize("known", [False, True])
async def test_cardsplan_01_lost_sun_needs_a_battery_level(
    house: House, phone: Mobile, sky: Any, known: bool
) -> None:
    """How much sun the battery cannot take is unknown while its level is."""
    sky.peak = 1100.0
    house.freezer.move_to(at("2026-06-10T07:30"))
    house.hass.states.async_set(
        PANEL,
        "95" if known else "unavailable",
        {"unit_of_measurement": "%", "device_class": "battery"},
    )
    await house.start(
        {"battery_soc": PANEL, "export_limit": 0.5,
         "notify": ["notify.mobile_app_test_phone"], "alerts": ["sun_lost"]}
    )  # fmt: skip
    await house.minutes(5)
    state = house.state("sensor", "sun_lost_today")
    tomorrow = house.attributes("sensor", "sun_lost_today")["tomorrow_kwh"]
    said = any("thrown away" in call["message"] for call in phone.got)
    if known:
        assert float(state) >= 2 and tomorrow is not None and said
    else:
        assert (state, tomorrow, said) == ("unknown", None, False)
