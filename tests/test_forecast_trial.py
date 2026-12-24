# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A trial chooses from its saved forecasts, then pays for the same measured day."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core import forecast_trial as trial
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits, Slot

START = datetime(2026, 2, 1, tzinfo=UTC)
SPEC = BatterySpec(10, 5, 10, round_trip=1)
LIMITS = Limits()


def forecast(use=5, start=START, *, half=False):
    step = 1800 if half else 3600
    begin = int(start.timestamp())
    end = int((start + timedelta(days=1)).timestamp())
    return [
        Slot(
            datetime.fromtimestamp(t, start.tzinfo),
            step / 3600,
            0,
            use * step / 3600 if (t - begin) // 3600 == 17 else 0,
            0.1 if t - begin < 7 * 3600 else 0.6,
            0.03,
        )
        for t in range(begin, end, step)
    ]


def observed(use=8, start=START):
    return [
        HourRow(int(s.start.timestamp()), load=s.load, seconds=3600)
        for s in forecast(use, start)
    ]


def snapshot(use=5):
    return trial.capture(forecast(use), START, SPEC, LIMITS, 10)


def test_replay_is_repeatable_and_preserves_inputs_across_storage():
    slots = forecast()
    rows = observed()
    original = deepcopy(rows)
    saved = trial.capture(slots, START, SPEC, LIMITS, 10)
    assert saved is not None
    wire = json.dumps(saved, allow_nan=False)
    slots.clear()
    result = trial.evaluate(saved, 0, 8, rows)
    assert result is not None
    assert result.saved == pytest.approx(0.835)
    assert result.saved == result.local_cost - result.ai_cost
    assert result.ai_end_kwh == pytest.approx(1)
    assert result.local_end_kwh == pytest.approx(1)
    assert trial.evaluate(json.loads(wire), 0, 8, rows) == result
    assert json.loads(json.dumps(asdict(result), allow_nan=False)) == asdict(result)
    assert json.dumps(saved, allow_nan=False) == wire
    assert rows == original


def test_challenger_can_lose_and_closing_energy_cannot_create_a_win():
    saved = snapshot(6)
    lost = trial.evaluate(saved, 0, 3, observed(8))
    assert lost is not None
    assert lost.saved < 0
    tied = trial.evaluate(saved, 0, 3, observed(3))
    assert tied is not None
    assert tied.local_end_kwh > tied.ai_end_kwh
    assert tied.adjustment == pytest.approx(
        (tied.ai_end_kwh - tied.local_end_kwh) * 0.1
    )
    # The extra purchase has exactly the value of the remaining stored energy.
    assert tied.saved == 0
    assert tied.ai_cost == pytest.approx(0.3)


def test_no_hindsight_and_challenger_is_bounded(monkeypatch):
    seen = []
    real = trial.plan_battery

    def note(slots, soc, spec, limits):
        seen.append((tuple(slots), soc, spec, limits))
        return real(slots, soc, spec, limits)

    monkeypatch.setattr(trial, "plan_battery", note)
    slots = forecast(6)
    slots[12] = replace(slots[12], pv=2)
    saved = trial.capture(slots, START, SPEC, LIMITS, 25)
    for use in (1, 19):
        assert trial.evaluate(saved, 500, 0, observed(use)) is not None
    assert len(seen) == 4
    assert seen[:2] == seen[2:]
    local, ai = seen[:2]
    assert local[0] == tuple(slots)
    assert local[1:] == ai[1:] == (25, SPEC, LIMITS)
    assert ai[0][12].pv == pytest.approx(2.4)
    assert ai[0][17].load == pytest.approx(4.8)
    assert ai[0][1].pv == 0
    assert [s.buy for s in ai[0]] == [s.buy for s in slots]


def test_wear_losses_and_reserve_are_charged_even_if_actual_soc_is_different():
    spec = replace(SPEC, round_trip=0.81)
    limits = replace(LIMITS, reserve_soc=30, allow_grid_charge=False, wear=0.04)
    rows = [replace(row, soc=100) for row in observed(5)]
    saved = trial.capture(forecast(), START, spec, limits, 50)
    result = trial.evaluate(saved, 0, 5, rows)
    assert result is not None
    # Two DC kWh over reserve deliver 1.8 at the wall.
    assert result.local_end_kwh == pytest.approx(3)
    assert result.local_cost == pytest.approx(
        (5 - 1.8) * 0.6 + 1.8 * 0.04 + 2 * 0.1 / 0.9
    )
    assert result.saved == 0


def test_half_hours_keep_negative_rates_and_metered_ev_load():
    slots = [
        replace(s, buy=-0.1, sell=-0.03, may_charge=False) for s in forecast(half=True)
    ]
    rows = observed()
    rows[17].ev = 5.0
    rows[-1].pv = 12
    limits = replace(LIMITS, export_kw=1)
    saved = trial.capture(slots, START, SPEC, limits, 10)
    result = trial.evaluate(saved, 0, 5, rows)
    assert result is not None
    # The car still uses its share of the 8 kWh, and only 1 kWh can be sold.
    assert result.local_cost == pytest.approx(-0.8 + 0.03)
    assert result.local_end_kwh == pytest.approx(6)
    assert result.saved == result.adjustment == 0


@pytest.mark.parametrize(("month", "day", "hours"), [(3, 8, 23), (11, 1, 25)])
def test_complete_clock_change_day_uses_elapsed_hours(month, day, hours):
    start = datetime(2026, month, day, tzinfo=ZoneInfo("America/New_York"))
    slots = forecast(start=start, half=True)
    assert len(slots) == hours * 2
    saved = trial.capture(slots, start, SPEC, LIMITS, 10)
    assert trial.evaluate(saved, 0, 5, observed(start=start)) is not None


def test_capture_selects_tomorrow_only_and_rejects_incompatible_windows():
    slots = forecast()
    extra = [
        replace(slots[0], start=START - timedelta(hours=1)),
        *slots,
        replace(slots[-1], start=START + timedelta(days=1)),
    ]
    assert trial.capture(extra, START, SPEC, LIMITS, 10) == snapshot()
    for broken in (
        slots[1:],
        slots[:-1],
        [slots[0], *slots],
        [slots[0], slots[0], *slots[2:]],
    ):
        assert trial.capture(broken, START, SPEC, LIMITS, 10) is None
    for start in (
        START.replace(hour=1),
        START.replace(tzinfo=None),
        START.replace(tzinfo=timezone(timedelta(hours=5.5))),
    ):
        assert trial.capture(slots, start, SPEC, LIMITS, 10) is None
    assert trial.capture(slots, START, replace(SPEC, capacity=0), LIMITS, 10) is None
    assert trial.capture(slots, START, SPEC, replace(LIMITS, peak_cost=1), 10) is None
    assert trial.capture(slots, START, SPEC, replace(LIMITS, storm_soc=15), 10) is None
    assert trial.capture(slots, START, SPEC, LIMITS, 9) is None


@pytest.mark.parametrize("bad", [None, True, -1, float("nan"), float("inf"), 501, "2"])
def test_invalid_challenger_returns_no_evidence(bad):
    assert trial.evaluate(snapshot(), bad, 2, observed()) is None
    assert trial.evaluate(snapshot(), 2, bad, observed()) is None


@pytest.mark.parametrize(
    "change",
    [
        {"seconds": 0},
        {"seconds": 3700},
        {"seconds": float("nan")},
        {"load": -1},
        {"pv": float("inf")},
        {"load": True},
        {"price_in": 0.9},
        {"price_out": float("nan")},
        {"ts": int(START.timestamp())},
    ],
)
def test_missing_changed_or_mismatched_day_fails_closed(change):
    rows = observed()
    rows[9] = replace(rows[9], **change)
    saved = snapshot()
    assert trial.evaluate(saved, 0, 8, rows) is None
    assert trial.evaluate(saved, 0, 8, rows[:20]) is None


def test_infeasible_comparisons_are_skipped():
    slots = forecast()
    limits = replace(LIMITS, import_kw=2)
    saved = trial.capture(slots, START, SPEC, limits, 10)
    assert trial.evaluate(saved, 0, 5, observed(20)) is None
    slots[0] = replace(slots[0], goal_soc=100)
    saved = trial.capture(slots, START, SPEC, LIMITS, 10)
    assert trial.evaluate(saved, 0, 5, observed()) is None


def test_corrupt_snapshot_cannot_weaken_the_policy_or_raise():
    saved = snapshot()
    for key in saved:
        damaged = saved.copy()
        del damaged[key]
        assert trial.evaluate(damaged, 0, 5, observed()) is None
    for key, value in [
        ("slots", []),
        ("slots", saved["slots"] * 100),
        ("version", True),
        ("soc", float("nan")),
        ("hours", True),
    ]:
        assert trial.evaluate({**saved, key: value}, 0, 5, observed()) is None
    for group, key, value in [
        ("limits", "allow_grid_charge", "yes"),
        ("limits", "reserve_soc", True),
        ("spec", "round_trip", 0.1),
        ("spec", "taper", ["a"]),
        ("spec", "capacity", 10**1000),
        ("spec", "max_charge", -1),
    ]:
        damaged = deepcopy(saved)
        damaged[group][key] = value
        assert trial.evaluate(damaged, 0, 5, observed()) is None
    for index, value in enumerate(
        [0, 0.1, -1, True, float("nan"), "0.01", 101, 150, "yes"]
    ):
        damaged = deepcopy(saved)
        damaged["slots"][0][index] = value
        assert trial.evaluate(damaged, 0, 5, observed()) is None
