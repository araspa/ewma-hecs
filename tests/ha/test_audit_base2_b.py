# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: weak sun behind a selling limit, Away then Guests, and a stop mid-replay."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core import replay as replay_module

from .common import FLAT, House, at
from .insight_helpers import restart_with, saved_days
from .test_audit_clearn2_a import around_noon, sun_ratio_after
from .test_audit_clearn_b import DAY, ONE, planned
from .test_audit_clife_b import NO_BATTERY
from .test_curtail import limits, prices, sunny
from .test_learning import saved_day
from .test_replay_card import BOUGHT
from .test_replay_card import DAY as REPLAY_DAY

# ------------------------------------------ lead-164: buying power under a small limit


@pytest.mark.parametrize("options", [{}, NO_BATTERY], ids=["full", "no-battery"])
async def test_lead_164_a_house_that_buys_power_has_weak_sun(
    house: House, options: dict[str, Any]
) -> None:
    """Panels that make less than the house uses are not held back by a limit of zero.

    By hand: 0.5 kW of sun and 2.5 kW of use, so the house buys 2 kW and sells none.
    """
    house.soc, house.battery, house.pv, house.load = 100.0, 0.0, 0.5, 2.5
    await around_noon(house, 62, {"export_limit": 0.0, **options})
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert {made for _, made, _ in house.hub.solar.recent} == {0.5}
    # Ten hours of it are 5 kWh where 30 was forecast. That has to teach something.
    assert sun_ratio_after(house) < 0.9


async def test_lead_164_the_same_while_hecs_has_stopped_the_selling(
    hass: HomeAssistant, house: House
) -> None:
    """A cloud with the limit at zero by HECS is weak sun too, once the house buys."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert limits(house) == [0.0]
    assert house.state("binary_sensor", "solar_limited") == "on"
    house.battery, house.pv, house.load = 0.0, 0.5, 2.5  # the battery is kept
    prices(house, "-0.05")
    await house.minutes(2)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert limits(house) == [0.0]


@pytest.mark.parametrize(
    ("limit", "bought", "sold", "held"),
    [
        pytest.param(0.0, 2.0, 0.0, False, id="buys"),
        pytest.param(0.3, 2.0, 0.15, False, id="buys-with-a-little-noise"),
        pytest.param(0.0, 0.0, 0.0, True, id="control-in-balance"),
        pytest.param(0.0, 0.1, 0.0, True, id="control-meter-noise"),
        # Three wires that are counted apart: one sells at the limit, another buys.
        pytest.param(1.5, 1.0, 1.5, True, id="control-sells-and-buys"),
        # What is sold is not known, and unknown is not nothing.
        pytest.param(0.0, 2.0, None, True, id="control-sold-unknown"),
        pytest.param(5.0, 0.0, 1.5, False, id="control-under-the-limit"),
    ],
)
async def test_lead_164_only_a_house_that_sells_nothing_and_buys_rules_the_limit_out(
    house: House, limit: float, bought: float, sold: float | None, held: bool
) -> None:
    """A limit holds the panels back at the limit, not in a house that only buys."""
    await house.start({"export_limit": limit})
    hub = house.hub
    meters = replace(  # the battery rests
        hub.data.meters,
        pv=0.5,
        load=2.5,
        soc=100.0,
        batt_out=0.0,
        grid_in=bought,
        grid_out=sold,
    )
    assert hub._throttled(meters) is held


# ------------------------------------------ lead-150: Away and Guests on the same day


@pytest.mark.parametrize(
    ("first", "change", "then", "real", "kw"),
    [
        # Away expects 0.6 of 1 kW, Guests 1.25. Every hour used what it should.
        pytest.param(
            "away", "08:00", "guests", [0.6] * 8 + [1.25] * 5, 1.25, id="guests-come"
        ),
        pytest.param(
            "guests", "08:00", "away", [1.25] * 8 + [0.6] * 5, 0.6, id="guests-go"
        ),
        # The hour from eight held half of each: (0.6 + 1.25) / 2 = 0.925.
        pytest.param(
            "away",
            "08:30",
            "guests",
            [0.6] * 8 + [0.925] + [1.25] * 4,
            1.25,
            id="half-past",
        ),
        # Eleven hours of guests used 1.5 where 1.25 was expected: 1.2 times as much.
        # Half of that counts and it fades: 1.25 x (1 + 0.1 x 0.85 ^ 0.5) = 1.3652.
        pytest.param(
            "away", "02:00", "guests", [0.6] * 2 + [1.5] * 11, 1.3652, id="still-counts"
        ),
        pytest.param(
            "away", "08:00", "away", [0.6] * 13, 0.6, id="control-away-all-day"
        ),
        # 0.72 is 1.2 times 0.6: 0.6 x 1.0922 = 0.6553.
        pytest.param(
            "away", "08:00", "away", [0.72] * 13, 0.6553, id="control-away-uses-more"
        ),
    ],
)
async def test_lead_150_hours_of_away_are_not_judged_as_guests(
    house: House, first: str, change: str, then: str, real: list[float], kw: float
) -> None:
    """Each hour counts only against the forecast of the setting it was lived in."""
    when = at(f"2026-06-10T{change}")
    house.freezer.move_to(at("2026-06-10T01:58"))
    house.battery, house.load = 0.0, 1.0
    await house.start({"plan": FLAT})
    hub, select = house.hub, house.entity("select", "household")
    await house.call("select.select_option", select, option=first)
    await house.tick(2)
    await house.jump(when)
    await house.call("select.select_option", select, option=then)
    await house.tick(2)
    await house.jump(at(ONE))
    assert hub.load_model.learn_day(dict.fromkeys(range(24), 1.0), {}, rest_day=False)
    for _ in range(8):  # the correction for today has earned its place
        hub.in_day.plain.update(0.2)
        hub.in_day.scaled.update(0.1)
    assert hub.in_day.on
    for row, kwh in zip(saved_day(DAY), real, strict=False):
        row.load = row.grid_in = kwh
        row.unusual_s = 3600.0
        hub.ledger.rows[row.ts] = row
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.0005)


# ------------------------------------------ lead-108: a replay when HECS stops


# Nine days are on record. A stop during a day lets that day end.
@pytest.mark.parametrize("stop_at", [0, 1, 4])
async def test_lead_108_a_stop_ends_the_replay(
    house: House,
    hass_storage: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    stop_at: int,
) -> None:
    """When HECS stops, a replay under way ends at once and shows no half answer."""
    await restart_with(house, hass_storage, rows=saved_days(REPLAY_DAY, 9, **BOUGHT))
    hub = house.hub
    before = hub.insight.replayed
    assert before is not None
    plan_day = replay_module.plan_battery
    planned_days = 0

    def spy(*args: Any, **kwargs: Any) -> Any:
        nonlocal planned_days
        planned_days += 1
        if planned_days == stop_at:
            hub._closing = True  # as async_close does before anything else
        return plan_day(*args, **kwargs)

    monkeypatch.setattr(replay_module, "plan_battery", spy)
    await hub.insight.async_replay()
    hub._closing = False
    assert planned_days == (stop_at or 9)
    assert hub.insight.replayed == before
    assert house.written() == []
