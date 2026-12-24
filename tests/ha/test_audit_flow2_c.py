# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Set-up pages must not fill in half a figure or leave out what a setting needs."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.savings import compare_plans
from custom_components.hecs.core.tariff import Tariff

from .common import BASE
from .test_config_flow import (  # noqa: F401
    EN,
    _do_not_start,
    part,
)


def _made(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    """HECS, already set up but not running."""
    entry = MockConfigEntry(domain=DOMAIN, title="HECS", options={**BASE, **options})
    entry.add_to_hass(hass)
    return entry


# ------------------------------------------------------------------- money-03


async def test_money_03_the_form_says_how_a_repeated_plan_name_is_shown(
    hass: HomeAssistant, place: str
) -> None:
    """A name that is used twice is kept, and the form says how it will be shown."""
    entry = _made(hass)
    for _ in range(2):
        walk = await part(hass, entry, "plan")
        await walk.answer("plan", template="flat", price_unit="small")
        await walk.answer("plan_rates", plan_name="My plan", base_rate=30)
        assert walk.result["type"] is FlowResultType.CREATE_ENTRY
        assert walk.result["data"]["plan_name"] == "My plan"
    plans = [Tariff("My plan", 0.30), Tariff("My plan", 0.20)]
    shown = [name for name, _ in compare_plans([], plans, lambda ts: None)]
    assert sorted(shown) == ["My plan", "My plan (2)"]
    for step in ("plan_live", "plan_rates"):
        words = EN["config_subentries"]["plan"]["step"][step]
        assert "My plan (2)" in words["data_description"].get("plan_name", "")
