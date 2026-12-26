# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: Find my plan leads a home in Western Australia to the Synergy plans."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.plans import TEMPLATES

from .common import BASE, House
from .test_audit_wa_a import A1, EV, MIDDAY, begin, bought
from .test_config_flow import EN, Walk, part, settings, to_plan
from .test_plan_lookup import listed, page, published
from .test_prices import LIVE, PRICE

PERTH = "Australia/Perth"
SYNERGY = ["synergy_ev", "synergy_midday", "synergy_a1"]
TYPED = {**TEMPLATES["synergy_a1"].options(), "plan_name": "My power plan"}


@pytest.fixture
async def perth(
    hass: HomeAssistant, place: str, aioclient_mock: AiohttpClientMocker
) -> None:
    """A home in Western Australia. The published plans hold nothing for it."""
    await hass.config.async_update(country="AU", time_zone=PERTH)
    published(aioclient_mock, page(listed("FAR@EME", "Far Away", ["2000"])))


@pytest.fixture
def resting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep HECS from starting when a test is about the pages alone."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)


@pytest.fixture
def entry(hass: HomeAssistant, resting: None) -> MockConfigEntry:
    """HECS, set up on a plan typed by hand, but not running."""
    made = MockConfigEntry(
        domain=DOMAIN, title="HECS", options={**BASE, "plan": dict(TYPED)}
    )
    made.add_to_hass(hass)
    return made


def choices(walk: Walk, field: str) -> list[str]:
    """What a list on the page offers."""
    return list(walk.result["data_schema"].schema[field].config["options"])


def costs(walk: Walk) -> tuple[list[str], str]:
    """The rows with a cost, and the words around them."""
    text = walk.result["description_placeholders"]["costs"]
    lines = text.splitlines()
    rows = [line for line in lines if line.startswith("- ")]
    return rows, " ".join(line for line in lines if not line.startswith("- "))


# ---------------------------------------------------------------- a new home


@pytest.mark.usefixtures("perth", "resting")
async def test_lead_125_find_my_plan_leads_a_new_perth_home_to_synergy(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """The published plans leave Perth out, so the three Synergy plans are offered."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan_synergy"
    assert choices(walk, "plan") == [*SYNERGY, "own", "back"]
    assert set(EN["selector"]["plan_synergy"]["options"]) == {*SYNERGY, "own", "back"}
    rows, words = costs(walk)
    assert rows == []  # nothing is recorded yet, so no plan has a cost
    assert "one full day" in words
    await walk.answer("plan_synergy", plan="synergy_midday")
    assert walk.step == "plan_rates"
    shown = walk.offered()
    assert shown["plan_name"] == MIDDAY
    # The price list says 24.3431 cents for the other hours.
    assert shown["base_rate"] == pytest.approx(24.3431)
    await walk.answer("plan_rates")
    for _ in range(3):  # midday, the peak and the evening buyback
        await walk.answer("plan_window")
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    plan = walk.done["plan"]
    assert plan["plan_name"] == MIDDAY
    assert len(plan["windows"]) == 3
    assert aioclient_mock.mock_calls == []  # nobody was asked for anything


@pytest.mark.usefixtures("perth", "resting")
async def test_lead_125_a_perth_home_can_still_type_its_plan_by_hand(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Not every home in Western Australia is with Synergy, so typing stays open."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="whole")
    await walk.answer("plan_synergy", plan="own")
    assert walk.step == "plan_rates"
    assert "supply" not in walk.offered()  # no Synergy price is filled in
    await walk.answer("plan_rates", plan_name="Test Power", base_rate=0.31)
    assert walk.step == "plan_window"
    assert aioclient_mock.mock_calls == []


@pytest.mark.usefixtures("perth", "resting")
async def test_lead_125_a_perth_home_can_go_back_to_the_full_list(
    hass: HomeAssistant,
) -> None:
    """Going back shows the first list again, whole, and nothing is chosen yet."""
    walk = await to_plan(hass)
    before = choices(walk, "template")
    await walk.answer("plan", template="find", price_unit="small")
    await walk.answer("plan_synergy", plan="back")
    assert (walk.step, walk.errors) == ("plan", {})
    assert choices(walk, "template") == before
    await walk.answer("plan", template="flat", price_unit="small")
    assert walk.step == "plan_rates"
    assert "supply" not in walk.offered()


@pytest.mark.usefixtures("perth", "resting")
async def test_lead_125_cancelling_at_the_synergy_plans_sets_nothing_up(
    hass: HomeAssistant,
) -> None:
    """Closing the page of a first set-up leaves no HECS behind."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan_synergy"
    hass.config_entries.flow.async_abort(walk.result["flow_id"])
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert hass.config_entries.flow.async_progress() == []


@pytest.mark.usefixtures("perth", "resting")
async def test_lead_125_the_northern_territory_is_told_to_type_its_prices(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """No plan is published there, so the page says so and asks nobody."""
    await hass.config.async_update(time_zone="Australia/Darwin")
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert (walk.step, walk.errors) == ("plan", {"base": "not_published"})
    words = walk.texts["error"]["not_published"]
    assert "Northern Territory" in words
    assert "type the prices from your bill" in words
    assert aioclient_mock.mock_calls == []
    await walk.answer("plan", template="own", price_unit="small")
    assert (walk.step, walk.errors) == ("plan_rates", {})


@pytest.mark.usefixtures("perth", "resting")
@pytest.mark.parametrize("zone", ["Australia/Sydney", "Australia/Adelaide"])
async def test_lead_125_other_states_still_look_in_the_published_plans(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, zone: str
) -> None:
    """Homes elsewhere in Australia see the same pages as before."""
    await hass.config.async_update(time_zone=zone)
    walk = await to_plan(hass)
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan_find"
    assert len(aioclient_mock.mock_calls) == 1  # the list of retailers


# ------------------------------------------------- the settings and a second plan


@pytest.mark.usefixtures("perth")
async def test_lead_125_cancelling_in_the_settings_keeps_the_plan(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Closing the page changes no setting. A HECS that does not run is no error."""
    before = dict(entry.options)
    walk = await (await settings(hass, entry)).choose("init", "plan")
    await walk.answer("plan", template="find", price_unit="small")
    assert walk.step == "plan_synergy"
    rows, words = costs(walk)
    assert rows == []
    assert "one full day" in words
    hass.config_entries.options.async_abort(walk.result["flow_id"])
    assert dict(entry.options) == before
    assert aioclient_mock.mock_calls == []


@pytest.mark.usefixtures("perth")
async def test_lead_125_a_plan_to_compare_is_found_the_same_way(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Adding a plan to compare leads to the Synergy plans too."""
    walk = await part(hass, entry, "plan")
    await walk.answer("plan", template="find", price_unit="small")
    await walk.answer("plan_synergy", plan="synergy_a1")
    await walk.answer("plan_rates")
    await walk.answer("plan_window")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["title"] == A1
    assert aioclient_mock.mock_calls == []


# ------------------------------------------------- the cost on the home's own use


async def look(hass: HomeAssistant, house: House) -> Walk:
    """Find my plan in the settings of a running home."""
    assert house.entry
    walk = await (await settings(hass, house.entry)).choose("init", "plan")
    return await walk.answer("plan", template="find", price_unit="small")


# Four days of each shape, worked by hand in test_audit_wa_a.py from the prices in
# the guide. The plan typed by hand has the prices of the Home Plan.
SHOWN = {
    "midday": [
        f"- {EV}: 15.58 AUD",
        f"- {MIDDAY}: 15.93 AUD",
        "- My power plan: 26.06 AUD (your plan now)",
        f"- {A1}: 26.06 AUD",
    ],
    "evening": [
        "- My power plan: 26.06 AUD (your plan now)",
        f"- {A1}: 26.06 AUD",
        f"- {EV}: 35.41 AUD",
        f"- {MIDDAY}: 35.76 AUD",
    ],
}


@pytest.mark.usefixtures("perth")
@pytest.mark.parametrize("shape", list(SHOWN))
async def test_lead_125_the_settings_show_each_synergy_plan_on_past_use(
    hass: HomeAssistant,
    house: House,
    aioclient_mock: AiohttpClientMocker,
    shape: str,
) -> None:
    """A home with recorded use sees what each plan would have cost, cheapest first."""
    await begin(hass, house, dict(TYPED), PERTH)
    await bought(house, shape, 4 * 24)
    asked = list(aioclient_mock.mock_calls)
    walk = await look(hass, house)
    assert walk.step == "plan_synergy"
    rows, words = costs(walk)
    assert rows == SHOWN[shape]
    assert "at least 4 full days" in words
    assert "estimate" in words
    assert "not a promise of your next bill" in words
    assert aioclient_mock.mock_calls == asked
    assert house.written() == []


@pytest.mark.usefixtures("perth")
async def test_lead_125_the_plan_picked_in_the_settings_is_saved(
    hass: HomeAssistant, house: House
) -> None:
    """A picked plan is checked and saved like any other, and commands nothing."""
    await begin(hass, house, dict(TYPED), PERTH)
    await bought(house, "midday", 4 * 24)
    walk = await look(hass, house)
    await walk.answer("plan_synergy", plan="synergy_ev")
    await walk.answer("plan_rates")
    for _ in range(4):  # midday, the peak, overnight and the evening buyback
        await walk.answer("plan_window")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry
    saved: dict[str, Any] = house.entry.options["plan"]
    assert saved["plan_name"] == EV
    assert saved["supply"] == pytest.approx(1.327806)
    assert house.written() == []


@pytest.mark.usefixtures("perth")
@pytest.mark.parametrize(("hours", "days"), [(0, 0), (23, 0), (24, 1)])
async def test_lead_125_no_cost_is_shown_before_one_full_day(
    hass: HomeAssistant, house: House, hours: int, days: int
) -> None:
    """Use that was not recorded is unknown, so no plan is shown as cheap."""
    await begin(hass, house, dict(TYPED), PERTH)
    await bought(house, "midday", hours)
    walk = await look(hass, house)
    rows, words = costs(walk)
    if days:
        # One day worked by hand, in cents: 389, 398 and twice 651.
        assert rows == [
            f"- {EV}: 3.89 AUD",
            f"- {MIDDAY}: 3.98 AUD",
            "- My power plan: 6.51 AUD (your plan now)",
            f"- {A1}: 6.51 AUD",
        ]
        assert "at least 1 full day of" in words
    else:
        assert rows == []
        assert "one full day" in words
        assert "**Cheapest power plan**" in words


@pytest.mark.usefixtures("perth")
async def test_lead_125_a_plan_without_a_cost_is_not_called_cheap(
    hass: HomeAssistant, house: House
) -> None:
    """Live prices that were not kept give no cost, and the page says so."""
    hass.states.async_set(PRICE, "0.12")
    await begin(hass, house, LIVE, PERTH)
    await bought(house, "midday", 4 * 24)
    rows, _ = costs(await look(hass, house))
    assert rows == [
        f"- {EV}: 15.58 AUD",
        f"- {MIDDAY}: 15.93 AUD",
        f"- {A1}: 26.06 AUD",
        "- Live plan: cost not known (your plan now)",
    ]
