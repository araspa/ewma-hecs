# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Five-minute comparisons use the last command, never tomorrow's answers."""

import json
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.field import Decision, FieldTrial
from custom_components.hecs.core.ledger import Snapshot
from custom_components.hecs.core.outlook import weather_risk
from custom_components.hecs.core.planner import (
    CHARGE,
    HOLD,
    SELF_USE,
    Limits,
    Plan,
    PlanSlot,
    Slot,
)

T = int(datetime(2025, 5, 8, 12, tzinfo=UTC).timestamp())
SPEC = BatterySpec(10, 4, 4, round_trip=1)
RULES = Limits(import_kw=10, export_kw=2, wear=0.02)


def local(ts: float) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def sample(t: int, action: str = SELF_USE, **kw: float) -> Decision:
    s = Snapshot(T + t, 0, 3, 3, 0, soc=60, price_in=0.4, price_out=0.05)
    return Decision(replace(s, **kw), action, 2, SPEC, RULES, 0.1, True)


def feed(trial: FieldTrial, d: Decision) -> None:
    trial.observe(d.meter.ts, d, local)


def test_frozen_decisions_stock_wear_and_signed_difference() -> None:
    f = FieldTrial()
    for t in range(0, 300, 60):
        feed(f, sample(t))
    feed(f, sample(300, HOLD, price_in=9))
    # 0.25 kWh discharged in the counterfactual. No future prices may leak.
    r = f.total()
    assert r.matched == 1
    assert r.paid == pytest.approx(0.1)
    assert r.simulated == pytest.approx(0)
    assert r.credit == pytest.approx(-0.025)
    assert r.wear == pytest.approx(0.005)
    assert r.advantage == pytest.approx(0.07)
    assert r.balance_error == 0
    assert r.battery_error == 0


def test_charging_costs_more_even_after_credit() -> None:
    f = FieldTrial()
    for t in range(0, 301, 30):
        feed(f, sample(t, CHARGE))
    assert f.total().model_import == pytest.approx(5 / 12)
    assert f.total().advantage == pytest.approx(-0.05)


def test_reversal_inside_interval_and_clock_boundary() -> None:
    f = FieldTrial()
    for t in [0, 60, 120, 150, 215, 280, 305]:
        feed(
            f,
            sample(
                t,
                HOLD,
                load=1 if t < 150 else 0,
                grid_in=1 if t < 150 else 0,
                pv=0 if t < 150 else 1,
                grid_out=0 if t < 150 else 1,
            ),
        )
    r = f.total()
    assert r.bought == pytest.approx(1 / 24)
    assert r.sold == pytest.approx(1 / 24)
    assert r.paid == pytest.approx(0.35 / 24)
    assert r.last == T + 300
    assert r.independent == 1
    assert r.rejected == 0


def test_avoided_top_up_screen_requires_later_pv_not_battery_export() -> None:
    f = FieldTrial()
    for t in range(0, 901, 60):
        if t < 300:
            feed(f, sample(t, HOLD, load=0, grid_in=2, batt_in=2))
        elif t < 600:
            feed(f, sample(t, HOLD, load=0, grid_in=0, batt_out=2, grid_out=2))
        else:
            feed(f, sample(t, HOLD, load=0, pv=4, grid_in=0, grid_out=4))
    r = f.total()
    assert r.overlap == pytest.approx(2 / 12)
    assert r.matched == 3


@pytest.mark.parametrize(
    "failure", ["gap", "reverse", "manual", "missing", "bad", "model"]
)
def test_invalid_intervals_are_never_filled(failure: str) -> None:
    f = FieldTrial()
    feed(f, sample(0))
    feed(f, sample(60))
    if failure == "gap":
        feed(f, sample(200))
    elif failure == "reverse":
        feed(f, sample(30))
    elif failure == "manual":
        f.observe(T + 90, None, local, "Control on")
    elif failure == "missing":
        feed(f, sample(90, grid_in=float("nan")))
    elif failure == "bad":
        feed(f, sample(90, price_in=float("inf")))
    else:
        feed(f, replace(sample(90), spec=replace(SPEC, capacity=8)))
    for t in range(240, 601, 60):
        feed(f, sample(t, HOLD))
    assert f.total().matched == 1
    assert f.total().first == T + 300
    assert f.total().rejected == 1


def test_restart_drops_incomplete_interval_and_resists_duplicate_or_corrupt_rows() -> (
    None
):
    f = FieldTrial()
    for t in range(0, 421, 60):
        feed(f, sample(t))
    restored = FieldTrial()
    saved = json.loads(json.dumps(f.dump()))
    restored.load(saved)
    assert restored.total() == f.total()
    for t in range(0, 301, 60):
        feed(restored, sample(t))
    assert restored.total() == f.total()
    for k, v in (
        ("paid", float("nan")),
        ("matched", False),
        ("bought", -1),
        ("last", 0),
    ):
        bad = FieldTrial()
        d = next(iter(saved["days"]))
        bad.load({"version": 1, "days": {d: {**saved["days"][d], k: v}}})
        assert bad.total().advantage is None


def test_no_carry_across_midnight_and_expiry() -> None:
    f = FieldTrial()
    for t in range(43200 - 300, 43200 + 301, 60):
        feed(f, sample(t, SELF_USE, soc=11))
    r = f.total()
    assert r.matched == 2
    assert r.model_import == pytest.approx(0.3)
    assert len(f.days) == 2
    f.observe(T + 32 * 86400, None, local)
    assert f.total().matched == 0


def test_discharge_limited_by_storm_and_site() -> None:
    f = FieldTrial()
    for t in range(0, 301, 60):
        feed(f, replace(sample(t), limits=replace(RULES, storm_soc=80)))
    assert f.total().advantage == pytest.approx(0)


def test_bad_meter_never_looks_like_a_clean_balance() -> None:
    f = FieldTrial()
    for t in range(0, 301, 60):
        feed(f, replace(sample(t, HOLD), independent_load=t != 120))
    assert f.total().independent == 0


def test_risk_follows_actual_slot_lengths_and_preserves_flexible_work() -> None:
    slots = [
        Slot(local(T), 0.25, 0, 1, 0.5, 0),
        Slot(local(T + 900), 0.5, 8, 0, 0.1, 0),
    ]
    plan = Plan(
        slots=[
            PlanSlot(
                slots[0].start, 0.25, SELF_USE, 0, 20, 0, 1, 0.25, 0.25, 0, 0.5, 0
            ),
            PlanSlot(slots[1].start, 0.5, SELF_USE, 0, 40, 8, 0, 0, 0, 1, 0.1, 0),
        ]
    )
    r = weather_risk(slots, plan, 30, SPEC, RULES, 0, 0)
    assert r
    assert r["headroom_kwh"] == 7
    assert r["horizon_hours"] == 0.75
    assert r["minimum_soc_pct"] == 20
    assert r["extra_import_kwh"] == 0
    assert r["projected_peak_import_kwh"] == 0.25
    assert r["spill_kwh"] == 5
    stressed = weather_risk(slots, plan, 30, SPEC, RULES, 0.3, 0.3)
    assert stressed
    assert stressed["projected_peak_import_kwh"] > 0.25
    assert stressed["spill_kwh"] < 5
    assert weather_risk(slots, Plan(), 30, SPEC, RULES, 0.3, 0.3) is None
    assert plan.slots[0].flex == 0.25


def test_rate_change_on_five_minute_boundary_does_not_backdate_a_decision() -> None:
    f = FieldTrial()
    for t in [0, 60, 120, 180, 240, 295, 315, 375, 435, 495, 555, 600]:
        feed(f, sample(t, HOLD, price_in=0.2 if t < 300 else 0.8))
    assert f.total().paid == pytest.approx(0.25)
    assert f.total().matched == 2


def test_two_days_of_physical_self_use_are_cost_neutral() -> None:
    """Independent minute-level AC balance with taper-free charge and discharge.

    Real battery and the recommendation follow identical physics. Include both
    floors, midday spill, an import price below zero, export credit and wear.
    """
    f = FieldTrial()
    spec = replace(SPEC, round_trip=0.81)
    energy = 6.0
    bought = sold = expected = 0.0
    for i in range(48 * 60 + 1):
        hour = i // 60 % 24
        pv = 6.0 if 8 <= hour < 16 else 0.0
        load = 1 + (i % 4) * 0.25
        charge = min(4.0, max(0, pv - load), (10 - energy) * 60 / 0.9)
        discharge = min(4.0, max(0, load - pv), (energy - 1) * 60 * 0.9)
        charge = max(charge, 0)
        discharge = max(discharge, 0)
        grid = load + charge - pv - discharge
        gi, go = max(grid, 0), min(2, max(-grid, 0))
        price = -0.02 if hour == 10 else (0.55 if 16 <= hour < 21 else 0.2)
        d = sample(
            (i - 720) * 60,
            SELF_USE,
            pv=pv,
            load=load,
            soc=min(100, energy * 10),
            grid_in=gi,
            grid_out=go,
            batt_in=charge,
            batt_out=discharge,
            price_in=price,
        )
        feed(f, replace(d, spec=spec))
        if i < 48 * 60:
            energy += (charge * 0.9 - discharge / 0.9) / 60
            expected += (gi * price - go * 0.05) / 60
            bought += gi / 60
            sold += go / 60
    total = f.total()
    assert total.matched == 576
    assert total.rejected == 0
    assert total.paid == pytest.approx(expected)
    assert total.model_import == pytest.approx(bought)
    assert total.model_export == pytest.approx(sold)
    assert total.lost_solar > 0
    for difference in (total.advantage, total.wear, total.credit, total.battery_error):
        assert difference == pytest.approx(0, abs=1e-8)
