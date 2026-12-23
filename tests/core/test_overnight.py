# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Meter-based learning for the interval beyond an expensive tariff."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.overnight import (
    Night,
    _choose,
    _value,
    learn_extension,
)
from custom_components.hecs.core.peak import peak_target
from custom_components.hecs.core.planner import Limits, Slot

START = datetime(2025, 6, 1, 17, tzinfo=UTC)
SPEC = BatterySpec(20, 5, 5, round_trip=0.81)
LIMITS = Limits(10, 3, reserve_soc=20)


def horizon() -> list[Slot]:
    return [
        Slot(START + timedelta(minutes=i * 30), 0.5, 0, 0.5, price, 0)
        for i, price in enumerate([0.09] * 2 + [0.5] * 4 + [0.20] * 4 + [0.09] * 2)
    ]


def history(days: int = 28, late: float = 1.0) -> dict[int, HourRow]:
    rows = {}
    for day in range(1, days + 1):
        for h in range(1, 5):
            ts = int((START - timedelta(days=day) + timedelta(hours=h)).timestamp())
            rows[ts] = HourRow(ts, seconds=3600, load=1.0 if h <= 2 else late)
    return rows


def test_uses_later_tariff_and_only_disjoint_additional_energy() -> None:
    result = peak_target(horizon(), history(), SPEC, LIMITS)
    assert result
    assert result.overnight.tested == 14
    assert result.overnight.until == START + timedelta(hours=5)
    assert result.risk_kwh == pytest.approx(2 / 0.9)
    assert result.overnight.extra_kwh == pytest.approx(2 / 0.9)
    assert result.overnight.gain == pytest.approx(14 * 2 * (0.20 - 0.09 / 0.81))
    assert result.target_soc == pytest.approx(20 + 100 * 4 / 0.9 / 20)
    # The overnight purchase no longer pays for efficiency losses and wear.
    costly = peak_target(horizon(), history(), SPEC, replace(LIMITS, wear=0.10))
    assert costly
    assert costly.overnight.extra_kwh == 0
    assert costly.target_soc == pytest.approx(20 + 100 * 2 / 0.9 / 20)


def test_not_fooled_by_future_hours_or_a_single_success() -> None:
    stale = history(13)
    # Add today's *future* readings. These must never be considered.
    for i in range(1, 5):
        ts = int(START.timestamp()) + 3600 * i
        stale[ts] = HourRow(ts, seconds=3600, load=5)
    target = peak_target(horizon(), stale, SPEC, LIMITS)
    assert target
    assert target.overnight.tested == 6
    assert not target.overnight.extra_kwh
    # With cheap charging free, one night gives a clear gain, others tie.
    nights = [Night(i, (1.0, 2.0 if i >= 14 else 1.0)) for i in range(1, 29)]
    learned = learn_extension(nights, [0.5, 0.2], START, 1.0, 0.8, 0.0, 1.0, 0.0, 14, 7)
    assert learned.gain == pytest.approx(0.2)
    assert learned.extra_kwh == 0


def test_learns_to_stop_after_unused_inventory() -> None:
    nights = [Night(i, (1.0, 4.0 if i > 9 else 1.0)) for i in range(1, 29)]
    evidence = learn_extension(
        nights, [0.5, 0.2], START, 1.0, 0.8, 0.09, 0.9, 0.0, 14, 7
    )
    assert evidence.tested == 14
    assert evidence.gain < 0
    assert evidence.extra_kwh == 0


@pytest.mark.parametrize(
    "issue", ["gap", "away", "bad_energy", "short", "flex", "car", "solar"]
)
def test_invalid_or_covered_nights_never_erase_the_peak_sample(issue: str) -> None:
    rows = history()
    for stamp, r in list(rows.items()):
        if datetime.fromtimestamp(stamp, UTC).hour >= 20:
            if issue == "gap":
                del rows[stamp]
            elif issue == "away":
                r.unusual_s = 60
            elif issue == "bad_energy":
                r.load = float("inf")
            elif issue == "short":
                r.seconds = 60
            elif issue == "flex":
                r.flex = r.load
            elif issue == "car":
                r.ev = r.load
            else:
                r.pv = r.load
    target = peak_target(horizon(), rows, SPEC, LIMITS)
    assert target
    assert target.days == 14
    assert target.overnight.extra_kwh == 0
    assert target.risk_kwh == pytest.approx(2 / 0.9)


@pytest.mark.parametrize(
    "issue", ["no_end", "gap", "mid_hour", "zero", "cross_hour", "mixed_hour"]
)
def test_malformed_future_tariff_does_not_extend_target(issue: str) -> None:
    slots = horizon()
    if issue == "no_end":
        slots = slots[:10]
    elif issue == "gap":
        del slots[8]
    elif issue == "mid_hour":
        slots[9] = replace(slots[9], buy=0.09)
    elif issue == "zero":
        slots[8] = replace(slots[8], hours=0)
    elif issue == "cross_hour":
        slots[7] = replace(slots[7], hours=1.0)
        del slots[8]
    else:
        slots[7] = replace(slots[7], buy=0.24)
    target = peak_target(slots, history(), SPEC, LIMITS)
    assert target
    assert target.overnight.extra_kwh == 0
    assert target.overnight.until is None


def test_owner_goal_and_controlled_loads_respected() -> None:
    slots = horizon()
    slots[8] = replace(slots[8], goal_soc=95)
    assert peak_target(slots, history(), SPEC, LIMITS) is None
    target = peak_target(horizon(), history(late=20), replace(SPEC, max_soc=40), LIMITS)
    assert target
    assert target.target_soc <= 40


def test_sweep_matches_brute_force_for_nonmonotone_prices() -> None:
    nights = [
        Night(1, (1.0, 2.0, 5.0)),
        Night(2, (2.0, 3.0, 3.0)),
        Night(3, (1.0, 1.0, 2.0)),
    ]
    prices = [0.5, 0.12, 0.28]
    for cost in (0.08, 0.16, 0.22, 0.32):
        for base in (0.0, 0.5, 2.0, 3.75):
            best = _choose(nights, base, prices, cost)

            def gain(x: float, unit_cost: float = cost) -> float:
                return sum(_value(n, x, prices) - x * unit_cost for n in nights)

            assert gain(best) == pytest.approx(
                max(gain(x / 4) for x in range(int(4 * base), 21))
            )


def test_mild_forecast_limits_historical_overnight_exposure() -> None:
    slots = horizon()
    for i in range(6, 10):
        slots[i] = replace(slots[i], load=0.0)
    result = peak_target(slots, history(), SPEC, LIMITS)
    assert result
    assert result.overnight.gain > 0
    assert result.overnight.extra_kwh == 0
    slots[6] = replace(slots[6], load=float("nan"))
    result = peak_target(slots, history(), SPEC, LIMITS)
    assert result
    assert result.overnight.tested == 0


def test_recent_heavy_peak_counts_once_and_expires():
    rows = history(late=0)
    original = horizon()
    first = int((START - timedelta(hours=23)).timestamp())
    rows[first].load = 4
    result = peak_target(original, rows, SPEC, LIMITS)
    assert result
    assert result.risk_kwh == pytest.approx(2 / 0.9)
    assert result.recent_kwh == pytest.approx(3 / 0.9)
    assert result.target_soc == pytest.approx(20 + 100 * (5 / 0.9) / 20)
    rows[first].unusual_s = 60
    clean = peak_target(original, rows, SPEC, LIMITS)
    assert clean
    assert clean.recent_kwh == 0
    rows[first].unusual_s = 0
    rows[first].load = 1
    rows[first - 86400].load = 4
    expired = peak_target(original, rows, SPEC, LIMITS)
    assert expired
    assert expired.recent_kwh == 0


def test_repeated_day_must_still_pay_after_efficiency_and_wear():
    rows = history(late=0)
    first = int((START - timedelta(hours=23)).timestamp())
    rows[first].load = 4
    slots = horizon()
    for i in (0, 1):
        slots[i] = replace(slots[i], buy=0.19)
    for i in (2, 3, 4, 5):
        slots[i] = replace(slots[i], buy=0.45)
    result = peak_target(slots, rows, SPEC, LIMITS)
    assert result
    assert result.recent_kwh == 0
    assert result.target_soc < 40
