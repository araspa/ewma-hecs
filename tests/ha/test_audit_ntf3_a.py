# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a guessed battery level is not shown as known, and nil has no minus."""

from __future__ import annotations

from dataclasses import replace
from math import copysign
from typing import Any

import pytest
from homeassistant.components.image import async_get_image
from homeassistant.core import HomeAssistant

from custom_components.hecs.assist import coming_up
from custom_components.hecs.core.savings import Bill
from custom_components.hecs.core.shadow import ShadowDay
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
    assert all((why["plan"], answer["steps"], found["plan"]))  # there is a plan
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
    assert seen["picture_has_battery"]
    assert seen["picture_has_low"]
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
        assert float(state) >= 2
        assert tomorrow is not None
        assert said
    else:
        assert (state, tomorrow, said) == ("unknown", None, False)


def minus_zeros(values: dict[str, Any]) -> list[str]:
    """The names of the numbers that are zero with a minus sign."""
    return [
        name
        for name, value in values.items()
        if isinstance(value, float) and value == 0 and copysign(1, value) < 0
    ]


async def test_cardsplan_04_a_rounding_rest_in_the_plan_has_no_minus_sign(
    house: House,
) -> None:
    """A zero in the plan table is never written as minus zero."""
    house.soc = 80
    await house.start({})
    await house.tick(2)
    rows = house.attributes("sensor", "why")["plan"]
    assert rows
    assert [name for row in rows for name in minus_zeros(row)] == []


async def test_cardshome_09_nothing_saved_reads_zero_without_a_minus_sign(
    house: House,
) -> None:
    """Money that comes to nothing reads 0.0, and a real loss keeps its minus."""
    await house.start({})
    await house.tick(2)
    hub = house.hub
    # 0.1 + 0.2 is 0.30000000000000004, so 0.3 - (0.1 + 0.2) is about -5.6e-17:
    # nothing saved. A day 0.001 dearer than HECS rounds to -0.0 cents.
    paid = 0.1 + 0.2
    hub.data.today = hub.data.month = Bill(paid, 0.3, 0.3, 0.0, 1)
    hub.shadow.days = [ShadowDay("2026-06-09", 1.0, 1.001, 24)]
    hub.async_update_listeners()
    keys = ("saved_today", "saved_month", "test_run_saving")
    assert [house.state("sensor", key) for key in keys] == ["0.0", "0.0", "0.0"]
    attributes = {
        "today": house.attributes("sensor", "saved_today")["by_battery"],
        "month": house.attributes("sensor", "saved_month")["by_battery"],
        "test": house.attributes("sensor", "test_run_saving")["saved_in_those_days"],
    }
    assert minus_zeros(attributes) == []
    hub.data.today = Bill(1.0, 0.75, 0.75, 0.0, 1)  # 25 cents dearer than no system
    hub.async_update_listeners()
    assert house.state("sensor", "saved_today") == "-0.25"
