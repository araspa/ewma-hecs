# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Tariff comparisons on common local days with explicit price coverage."""

from datetime import UTC, datetime, timedelta
from math import inf, nan
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.seasons import seasonal_comparison
from custom_components.hecs.core.tariff import Tariff, Window

OWN = Tariff("Flat", 0.3, supply_per_day=1.0, export_rate=0.1)
LIVE = Tariff("Live", 9, supply_per_day=0.5, live=True)
NOW = datetime(2024, 3, 4, 15, tzinfo=UTC)


def day_rows(start):
    end = start + timedelta(days=1)
    return {
        ts: HourRow(
            ts,
            seconds=3600,
            grid_in=1,
            grid_out=0.5,
            price_in=0.11,
            price_out=0.02,
            cost=0.11,
            credit=0.01,
        )
        for ts in range(int(start.timestamp()), int(end.timestamp()), 3600)
    }


def test_leap_month_supply_exports_and_no_data_from_today():
    rows = {}
    for day in range(1, 5):
        rows.update(day_rows(NOW.replace(day=day, hour=0)))
    rows.update(day_rows(NOW.replace(month=2, day=29, hour=0)))
    # A missing minute excludes the whole day across all plans.
    rows[int(NOW.replace(day=2, hour=5).timestamp())].seconds -= 60
    plans = [Tariff("Alternative", 0.25), OWN, LIVE]
    report = seasonal_comparison(rows, plans, NOW, own=OWN)
    last = report["last_month"]
    assert (last["start"], last["end"]) == ("2024-02-01", "2024-03-01")
    assert (last["expected_days"], last["days"]) == (29, 1)
    current = report["this_month"]
    assert current["end"] == "2024-03-04"
    assert current["hours"] == 48
    assert current["coverage_pct"] == 66.7
    assert current["costs"] == [
        {"name": "Alternative", "own": False, "cost": 12},
        {"name": "Flat", "own": True, "cost": 14},
        {"name": "Live", "own": False, "cost": None},
    ]
    assert report["last_90_days"]["days"] == 3


@pytest.mark.parametrize(("month", "day", "hours"), [(3, 10, 23), (11, 3, 25)])
def test_clock_changes_count_every_real_hour_and_supply_once(month, day, hours):
    start = datetime(2024, month, day, tzinfo=ZoneInfo("America/New_York"))
    rows = day_rows(start)
    own = Tariff(
        "Timed", 0.10, windows=[Window("Peak", 0.30, 60, 120)], supply_per_day=1
    )
    report = seasonal_comparison(rows, [own], start + timedelta(days=1), own=own)[
        "this_month"
    ]
    assert report["days"] == 1
    assert report["hours"] == hours
    # The wall-clock hour starting at 01:00 occurs twice in November.
    assert report["costs"][0]["cost"] == pytest.approx(
        hours * 0.1 + 1 + (0.4 if hours == 25 else 0.2)
    )


@pytest.mark.parametrize("coverage", [None, 3598, 3601, inf, nan])
def test_live_missing_or_invalid_price_coverage_excludes_day_for_everyone(coverage):
    rows = day_rows(NOW.replace(day=1, hour=0))
    kept = dict.fromkeys(rows, 3600)
    if coverage is not None:
        kept[min(rows)] = coverage
    result = seasonal_comparison(
        rows, [OWN, LIVE], NOW, own=LIVE, kept_s=kept if coverage is not None else None
    )
    assert result["this_month"]["costs"] == []
    assert result["this_month"]["reason"] == "no_complete_days"


def test_verified_live_cost_uses_actual_spending_and_skips_fallback_days():
    rows = day_rows(NOW.replace(day=1, hour=0))
    kept = dict.fromkeys(rows, 3600)
    rows.update(day_rows(NOW.replace(day=2, hour=0)))
    result = seasonal_comparison(rows, [OWN, LIVE], NOW, own=LIVE, kept_s=kept)[
        "this_month"
    ]
    assert result["days"] == 1
    assert result["costs"][0]["cost"] == 2.9
    assert result["costs"][1]["cost"] == 7.0


def test_skip_demand_naive_clock_and_partial_hour_boundaries():
    rows = day_rows(NOW.replace(day=1, hour=0))
    for now, demand in [
        (NOW, True),
        (NOW.replace(tzinfo=None), False),
        (NOW.astimezone(ZoneInfo("Asia/Kolkata")), False),
    ]:
        report = seasonal_comparison(rows, [OWN], now, own=OWN, demand=demand)
        assert not report["this_month"]["costs"]


def reading(ts, *, verified=True):
    return Snapshot(ts, 0, 1, 1, 0, price_in=0.1, keep_price=True, live_price=verified)


def test_verified_price_coverage_persists_without_promoting_fixed_events():
    ledger = Ledger(keep_hours=3)
    for ts in range(0, 10801, 60):
        ledger.add(reading(ts, verified=ts >= 600))
    assert ledger.kept_s == {0: 3600, 3600: 3600, 7200: 3600}
    assert ledger.live_s == {0: 3000, 3600: 3600, 7200: 3600}
    other = Ledger(keep_hours=3)
    other.load(ledger.dump(), ledger.dump_kept())
    assert other.live_s == ledger.live_s
    for ts in range(10800, 14401, 60):
        other.add(reading(ts))
    assert 0 not in other.rows
    assert 0 not in other.kept_s
    assert 0 not in other.live_s


@pytest.mark.parametrize(
    "bad", [None, {}, {"0": [3600, 3601]}, {"0": [inf, 3600]}, {"0": [3600, True]}]
)
def test_legacy_or_broken_coverage_never_qualifies_the_unverified_part(bad):
    ledger = Ledger()
    old = HourRow(0, seconds=1800, price_in=0.1, price_out=0.0)
    ledger.load([old.dump()], bad)
    for ts in range(1800, 3601, 60):
        ledger.add(reading(ts))
    assert ledger.live_s == {0: 1800}
    assert ledger.rows[0].seconds == 3600
