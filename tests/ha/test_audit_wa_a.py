# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: a home in Western Australia is told which Synergy plan is cheapest."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.plans import TEMPLATES

from .common import House, at
from .test_prices import LIVE, PRICE

BARE = {"has_battery": False, "has_solar": False}
EV = "Synergy EV Add-On"
MIDDAY = "Synergy Midday Saver"
A1 = "Synergy Home Plan (A1)"
OWN = {EV: "synergy_ev", MIDDAY: "synergy_midday", A1: "synergy_a1"}
NOW = "2026-06-10T01:00:10"

# Bought in each hour of the day, in kWh.
SHAPES: dict[str, dict[int, float]] = {
    "midday": {
        **dict.fromkeys(range(9, 15), 2.0),
        **dict.fromkeys(range(18, 20), 1.0),
        **dict.fromkeys(range(4), 0.5),
    },
    "overnight": {
        **dict.fromkeys(range(5), 3.0),
        **dict.fromkeys(range(18, 20), 1.0),
    },
    "evening": {
        **dict.fromkeys(range(15, 21), 2.0),
        **dict.fromkeys(range(7, 9), 1.0),
        **dict.fromkeys(range(4), 0.5),
    },
}

# Worked by hand for four days of each shape, from the prices in the guide.
# The daily charge is 1.327806 on the first two plans.
# On the Home Plan it is 1.192419.
#
# Midday: 12 kWh from 09:00 to 15:00, 2 in the peak, 2 overnight.
#   EV Add-On, one day: 12 x 0.08852 + 2 x 0.553253 + 2 x 0.199172 + the daily
#   charge is 3.894896. Four days: 15.58.
#   Midday Saver has 2 x 0.243431 overnight: 3.983414. Four days: 15.93.
#   Home Plan: 16 x 0.332621 + the daily charge is 6.514355. Four days: 26.06.
# Overnight: 15 kWh from 00:00 to 05:00 and 2 in the peak.
#   EV Add-On: 15 x 0.199172 + 2 x 0.553253 + the daily charge is 5.421892.
#   Four days: 21.69.
#   Midday Saver has 15 x 0.243431: 6.085777. Four days: 24.34.
#   Home Plan: 17 x 0.332621 + the daily charge is 6.846976. Four days: 27.39.
# Evening: 12 kWh in the peak, 2 from 07:00 to 09:00, 2 overnight.
#   EV Add-On: 12 x 0.553253 + 2 x 0.243431 + 2 x 0.199172 + the daily charge is
#   8.852048. Four days: 35.41.
#   Midday Saver has 4 x 0.243431: 8.940566. Four days: 35.76.
#   Home Plan: 16 x 0.332621 + the daily charge is 6.514355. Four days: 26.06.
RANKED: dict[str, list[tuple[str, float]]] = {
    "midday": [(EV, 15.58), (MIDDAY, 15.93), (A1, 26.06)],
    "overnight": [(EV, 21.69), (MIDDAY, 24.34), (A1, 27.39)],
    "evening": [(A1, 26.06), (EV, 35.41), (MIDDAY, 35.76)],
}


async def begin(
    hass: HomeAssistant, house: House, plan: dict[str, Any], zone: str
) -> None:
    """Start a house with only a grid meter, one hour into 10 June."""
    await hass.config.async_update(time_zone=zone)
    house.freezer.move_to(at(NOW))
    await house.start({**BARE, "plan": plan})


async def bought(house: House, shape: str, hours: int) -> None:
    """Give the house its last whole hours before 10 June, then compare again."""
    midnight = at("2026-06-10T00:00")
    for back in range(1, hours + 1):
        when = midnight - timedelta(hours=back)
        kwh = SHAPES[shape].get(dt_util.as_local(when).hour, 0.0)
        # The ledger's hours are UTC hours, so in Darwin they start at half past.
        ts = int(when.timestamp()) // 3600 * 3600
        house.hub.ledger.rows[ts] = HourRow(
            ts=ts, load=kwh, grid_in=kwh, cost=0.0, seconds=3600
        )
    house.hub.forget_bills()
    await house.tick()


async def ranked(house: House) -> list[tuple[str, float | None]]:
    """The plans and costs of the action, in its order."""
    answer = await house.call("hecs.compare_plans", days=30)
    assert answer
    assert answer["days"] == 4
    return [(p["plan"], p["cost"]) for p in answer["plans"]]


@pytest.mark.parametrize("shape", list(SHAPES))
@pytest.mark.parametrize("own", list(OWN))
async def test_lead_125_every_synergy_plan_is_ranked_with_the_other_two(
    hass: HomeAssistant, house: House, own: str, shape: str
) -> None:
    """A home on any Synergy plan sees all three, cheapest first, and its name."""
    await begin(hass, house, TEMPLATES[OWN[own]].options(), "Australia/Perth")
    await bought(house, shape, 4 * 24)
    assert await ranked(house) == RANKED[shape]
    best = RANKED[shape][0][0]
    # In the midday shape the Midday Saver costs 0.35 more than the EV Add-On.
    # That is under 1.00, so the guide says that the sensor stays on the own plan.
    named = own if (own, shape) == (MIDDAY, "midday") else best
    assert house.state("sensor", "cheapest_plan") == named
    shown = house.attributes("sensor", "cheapest_plan")
    assert shown["last_30_days"] == dict(RANKED[shape])
    assert sorted(shown["added_by_hecs"]) == sorted(set(OWN) - {own})
    entry = er.async_get(hass).async_get(house.entity("sensor", "cheapest_plan"))
    assert entry
    assert entry.disabled_by is None
    assert entry.hidden_by is None
    assert house.written() == []


async def test_lead_125_a_plan_typed_by_hand_is_compared_with_all_three(
    hass: HomeAssistant, house: House
) -> None:
    """Home Plan prices under another name still get the three Synergy plans."""
    typed = {**TEMPLATES["synergy_a1"].options(), "plan_name": "My power plan"}
    await begin(hass, house, typed, "Australia/Perth")
    await bought(house, "midday", 4 * 24)
    assert await ranked(house) == [
        (EV, 15.58),
        (MIDDAY, 15.93),
        ("My power plan", 26.06),
        (A1, 26.06),
    ]
    assert house.state("sensor", "cheapest_plan") == EV
    # 26.05742 less 15.579584
    saved = house.attributes("sensor", "cheapest_plan")["switch_would_save"]
    assert saved == pytest.approx(10.48)
    assert house.written() == []


@pytest.mark.parametrize("zone", ["Australia/Sydney", "Australia/Darwin", "Asia/Tokyo"])
async def test_lead_125_another_time_zone_gets_no_synergy_plan(
    hass: HomeAssistant, house: House, zone: str
) -> None:
    """Synergy sells in Western Australia only, so no other home is shown its plans."""
    typed = {**TEMPLATES["synergy_a1"].options(), "plan_name": "My power plan"}
    await begin(hass, house, typed, zone)
    await bought(house, "midday", 4 * 24)
    assert await ranked(house) == [("My power plan", 26.06)]
    assert house.entry
    key = f"{house.entry.entry_id}_cheapest_plan"
    assert er.async_get(hass).async_get_entity_id("sensor", DOMAIN, key) is None


@pytest.mark.parametrize("hours", [0, 5, 23])
async def test_lead_125_too_little_history_names_no_plan_and_says_why(
    hass: HomeAssistant, house: House, hours: int
) -> None:
    """Use that was never recorded is unknown: it makes no plan the cheapest."""
    await begin(hass, house, TEMPLATES["synergy_a1"].options(), "Australia/Perth")
    await bought(house, "midday", hours)
    with pytest.raises(ServiceValidationError, match="no full day of history"):
        await house.call("hecs.compare_plans", days=30)
    assert house.state("sensor", "cheapest_plan") == "unknown"
    shown = house.attributes("sensor", "cheapest_plan")
    assert shown["last_30_days"] == {}
    assert shown["switch_would_save"] is None
    assert shown["battery_retimed_best_case"] == {}
    assert shown.get("days_compared") == 0
    assert "one full day" in shown["waiting_note"]


@pytest.mark.parametrize(("hours", "days"), [(24, 1), (47, 1), (96, 4)])
async def test_lead_125_the_sensor_says_how_many_days_it_rests_on(
    hass: HomeAssistant, house: House, hours: int, days: int
) -> None:
    """From one full day on a plan is named, with the days behind it."""
    await begin(hass, house, TEMPLATES["synergy_a1"].options(), "Australia/Perth")
    await bought(house, "midday", hours)
    assert house.state("sensor", "cheapest_plan") == EV
    shown = house.attributes("sensor", "cheapest_plan")
    assert shown.get("days_compared") == days
    assert shown["waiting_note"] is None


async def test_lead_125_the_days_hold_for_live_prices_that_were_not_kept(
    hass: HomeAssistant, house: House
) -> None:
    """The Synergy plans are priced on every hour, so those are the days shown."""
    hass.states.async_set(PRICE, "0.12")
    await begin(hass, house, LIVE, "Australia/Perth")
    await bought(house, "midday", 4 * 24)
    assert await ranked(house) == [*RANKED["midday"], ("Live plan", None)]
    shown = house.attributes("sensor", "cheapest_plan")
    assert shown.get("days_compared") == 4
    assert shown["waiting_note"] is None
