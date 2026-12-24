# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Set-up pages must not fill in half a figure or leave out what a setting needs."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.savings import compare_plans
from custom_components.hecs.core.tariff import Tariff

from .common import BASE, GRID
from .test_config_flow import (  # noqa: F401
    EN,
    _do_not_start,
    meters,
    part,
    settings,
)
from .test_links import SAVED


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


# ------------------------------------------------------------------- hardware-08

BIG = SAVED  # a battery of 10 kWh, 5 kW each way
SILENT = {**SAVED, "host": "10.0.0.21", "capacity": None}
ROOF = {**SILENT, "modes": [], "reads": ["pv"], "max_charge": None}


@pytest.mark.parametrize(
    ("links", "saved", "filled"),
    [
        pytest.param([BIG, SILENT], None, None, id="one_size_unknown"),
        pytest.param(
            [BIG, {**SILENT, "modes": []}], None, None, id="read_only_size_unknown"
        ),
        pytest.param(
            [BIG, {**BIG, "host": "10.0.0.22"}], None, 20.0, id="control_both"
        ),
        pytest.param([BIG, ROOF], None, 10.0, id="control_no_second_battery"),
        pytest.param([BIG, SILENT], 25.0, 25.0, id="control_typed_before"),
    ],
)
async def test_hardware_08_half_a_battery_size_is_not_filled_in(
    hass: HomeAssistant,
    place: str,
    links: list[dict[str, Any]],
    saved: float | None,
    filled: float | None,
) -> None:
    """The size of some batteries is not offered as the size of all of them."""
    more = {} if saved is None else {"capacity": saved}
    options = {key: value for key, value in BASE.items() if key != "capacity"}
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options={**options, "links": links, **more}
    )
    entry.add_to_hass(hass)
    walk = await (await settings(hass, entry)).choose("init", "battery")
    assert walk.offered().get("capacity") == filled


def test_hardware_08_the_size_field_says_it_is_for_all_batteries() -> None:
    """An owner with several batteries is told to type their size together."""
    for flow in ("config", "options"):
        words = EN[flow]["step"]["battery"]["data_description"]
        assert "all of them together" in words["capacity"]


# ------------------------------------------------------------------- hardware-07


async def test_hardware_07_a_filled_in_power_says_it_is_of_this_moment(
    hass: HomeAssistant, place: str
) -> None:
    """A power limit read from the inverter is not shown as if it were its rating."""
    cold = {**SAVED, "max_charge": 0.6, "max_discharge": 0.6}
    entry = _made(hass, links=[cold])
    options = dict(entry.options)
    del options["max_charge"], options["max_discharge"]
    hass.config_entries.async_update_entry(entry, options=options)
    walk = await (await settings(hass, entry)).choose("init", "battery")
    assert walk.offered()["max_charge"] == walk.offered()["max_discharge"] == 0.6
    for flow in ("config", "options"):
        words = EN[flow]["step"]["battery"]["data_description"]
        for key in ("max_charge", "max_discharge"):
            assert "right now" in words.get(key, ""), f"{flow} {key}"
            assert "data sheet" in words[key]


# ------------------------------------------------------------------- lead-45


@pytest.mark.parametrize(
    ("field", "needs"),
    [
        ("grid_soc", ("switch", "actions", "timer")),
        ("learn_ready", ("switch", "actions", "timer")),
        ("sun_share", ("switch", "actions")),
        ("from_battery", ("switch", "actions")),
    ],
)
async def test_lead_45_a_car_setting_says_what_it_needs(
    hass: HomeAssistant, place: str, field: str, needs: tuple[str, ...]
) -> None:
    """A setting that does nothing without a way to charge the car says so."""
    entry = _made(hass)
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Car")
    meters(hass)
    # A car HECS can only watch: the field is offered and what is typed is kept.
    value: Any = True if field in ("learn_ready", "from_battery") else 50
    await walk.answer("charger", power=GRID, **{field: value})
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["data"][field] == value
    step = EN["config_subentries"]["car"]["step"]["charger"]
    words = step["sections"]["charging"]["data_description"][field]
    for need in needs:
        assert need in words, f"{field} does not say it needs a {need}"
