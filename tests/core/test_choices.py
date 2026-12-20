# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Five-minute prices, who ran the battery, and plans compared with the battery re-timed."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.health import IN_CONTROL, WATCHING, stage
from custom_components.hecs.core.hindsight import (
    HECS_RAN,
    OTHERS_RAN,
    Hindsight,
    by_runner,
)
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.savings import compare_plans, retimed_costs
from custom_components.hecs.core.tariff import Tariff, Window
from custom_components.hecs.plans import PERTH, TEMPLATES, company_plans
from custom_components.hecs.prices import build_tariff

START = datetime(2026, 6, 10, 1, 0, tzinfo=UTC)


def clock(ts):
    return datetime.fromtimestamp(ts, UTC)


def minutes(m):
    return START + timedelta(minutes=m)


def test_five_minute_prices_are_averaged_over_a_slot():
    """Amber's price changes every five minutes, the plan thinks in half hours."""
    rows = [(minutes(5 * i), minutes(5 * i + 5), 0.10 + 0.01 * i) for i in range(6)]
    tariff = Tariff("Amber", 0.30, dynamic_import=rows)
    assert tariff.import_over(minutes(0), minutes(30)) == pytest.approx(0.125)
    # Half of the slot has no price and falls back to the base rate.
    assert tariff.import_over(minutes(15), minutes(45)) == pytest.approx(
        (5 * (0.13 + 0.14 + 0.15) + 15 * 0.30) / 30
    )
    # No price changes inside the slot: the price at its start.
    assert tariff.import_over(minutes(60), minutes(90)) == 0.30
    selling = Tariff("Amber", 0.30, export_rate=0.05, dynamic_export=rows[:3])
    assert selling.export_over(minutes(0), minutes(30)) == pytest.approx(
        (5 * (0.10 + 0.11 + 0.12) + 15 * 0.05) / 30
    )


def test_an_event_inside_a_slot_counts_for_its_minutes():
    tariff = Tariff(
        "Plan", 0.30, events=[(minutes(10), minutes(20), 0.0)], dynamic_import=[]
    )
    assert tariff.import_over(minutes(0), minutes(30)) == pytest.approx(0.20)


LOCAL = ZoneInfo("Australia/Perth")


def test_a_slot_across_a_window_edge_pays_both_prices():
    start = datetime(2026, 6, 10, 14, 45, tzinfo=LOCAL)
    end = start + timedelta(minutes=30)
    peak = Tariff("Plan", 0.30, [Window("Peak", 0.60, 900, 1260)])
    assert peak.import_over(start, end) == pytest.approx(0.45)
    selling = Tariff(
        "Plan", 0.30, export_rate=0.02, export_windows=[Window("Dusk", 0.1, 900, 960)]
    )
    assert selling.export_over(start, end) == pytest.approx(0.06)
    # Midnight starts a new day, which can change the price on its own.
    weekend = Tariff("Plan", 0.30, [Window("Weekend", 0.1, 0, 0, days="weekends")])
    friday = datetime(2026, 6, 12, 23, 45, tzinfo=LOCAL)
    later = friday + timedelta(minutes=30)
    assert weekend.import_over(friday, later) == pytest.approx(0.2)


def test_live_prices_in_utc_leave_the_windows_on_the_local_clock():
    start = datetime(2026, 6, 10, 15, 0, tzinfo=LOCAL)  # 07:00 in UTC
    spot = (
        datetime(2026, 6, 10, 7, 15, tzinfo=UTC),
        datetime(2026, 6, 10, 7, 20, tzinfo=UTC),
        0.10,
    )
    tariff = Tariff(
        "Plan", 0.30, [Window("Peak", 0.50, 900, 1260)], dynamic_import=[spot]
    )
    assert tariff.import_over(start, start + timedelta(minutes=30)) == pytest.approx(
        (15 * 0.5 + 5 * 0.1 + 10 * 0.5) / 30
    )


def test_records_say_who_ran_the_battery():
    ours = Hindsight("2026-06-01", 3.0, 1.0, 4.0, 1.0, 1.0, HECS_RAN)
    assert Hindsight.restore(ours.dump()) == ours
    # Records written before 1.3 have six parts and nobody knows who ran it.
    old = Hindsight.restore(["2026-06-01", 3.0, 1.0, 4.0, 1.0, 1.0])
    assert old is not None
    assert old.run_by == ""
    odd = Hindsight.restore(["2026-06-01", 3.0, 1.0, 4.0, 1.0, 1.0, "someone"])
    assert odd is not None
    assert odd.run_by == ""


def test_scores_are_split_by_who_ran_the_battery():
    history = [
        Hindsight("2026-06-01", 2.0, 1.0, 3.0, 0.5, 0.5, HECS_RAN),  # 50
        Hindsight("2026-06-02", 1.0, 1.0, 3.0, 0.0, 0.0, HECS_RAN),  # 100
        Hindsight("2026-06-03", 3.0, 1.0, 3.0, 1.0, 1.0, OTHERS_RAN),  # 0
        Hindsight("2026-06-04", 2.0, 1.0, 3.0, 1.0, 0.0),  # nobody knows
    ]
    split = by_runner(history)
    assert split[HECS_RAN] == (2, pytest.approx(75))
    assert split[OTHERS_RAN] == (1, pytest.approx(0))
    assert by_runner([])[HECS_RAN] == (0, None)


def test_watching_never_becomes_ready():
    assert stage(control=False, days_learned=30, days_watched=30, healthy=True) == (
        "ready"
    )
    assert (
        stage(
            control=False,
            days_learned=30,
            days_watched=30,
            healthy=True,
            watch_only=True,
        )
        == WATCHING
    )
    assert stage(control=True, days_learned=0, days_watched=0, healthy=False) == (
        IN_CONTROL
    )


def test_checked_plans_for_the_place_are_offered():
    found = company_plans(PERTH, set())
    names = [o["plan_name"] for o in found]
    assert names == [t.name for t in TEMPLATES.values() if t.checked]
    taken = company_plans(PERTH, {"Synergy EV Add-On"})
    assert "Synergy EV Add-On" not in [o["plan_name"] for o in taken]
    assert company_plans("Australia/Brisbane", set()) == []
    midday = build_tariff(TEMPLATES["synergy_midday"].options())
    assert midday.import_rate(datetime(2026, 6, 10, 10, 0)) == pytest.approx(0.08852)
    assert midday.supply_per_day == pytest.approx(1.327806)


def day_of_use(days=3):
    """Sun at midday, the house busy in the evening."""
    rows = []
    for i in range(24 * days):
        hour = (START + timedelta(hours=i)).hour
        pv = max(0.0, 4 * (1 - abs(hour - 12) / 4))
        load = 2.0 if 17 <= hour < 21 else 0.6
        rows.append(
            HourRow(
                ts=int(START.timestamp()) + i * 3600,
                pv=pv,
                load=load,
                grid_in=max(load - pv, 0.0),
                grid_out=max(pv - load, 0.0),
                seconds=3600,
            )
        )
    return rows


def test_a_battery_re_timed_for_each_plan():
    rows = day_of_use()
    flat = Tariff("Flat", 0.30, export_rate=0.05, supply_per_day=1.0)
    peaky = Tariff(
        "Peaky",
        0.25,
        [Window("Cheap", 0.05, 0, 360), Window("Peak", 0.60, 1020, 1260)],
        export_rate=0.05,
        supply_per_day=1.0,
    )
    live = Tariff("Spot", 0.30, live=True)
    spec = BatterySpec(10, 5, 5)
    best = retimed_costs(rows, [flat, peaky, live], spec, Limits(), clock)
    as_run = dict(compare_plans(rows, [flat, peaky, live], clock))
    assert best["Spot"] is None  # no recorded prices for a plan the house is not on
    for name in ("Flat", "Peaky"):
        found = best[name]
        assert found is not None
        assert found <= as_run[name] + 1e-9  # a battery never makes it dearer
    # A plan with a cheap night and a dear evening rewards a battery the most.
    peaky_gain = as_run["Peaky"] - best["Peaky"]
    flat_gain = as_run["Flat"] - best["Flat"]
    assert peaky_gain > flat_gain
    assert retimed_costs([], [flat], spec, Limits(), clock) == {"Flat": None}
