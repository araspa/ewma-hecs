# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Passive calibration tests with AC energy on both sides of the inverter."""

from datetime import UTC, datetime, timedelta
from math import inf, nan

import pytest

from custom_components.hecs.core.battery import BatterySpec, CapacityLearner, round_trip
from custom_components.hecs.core.planner import Limits, Slot, plan_battery


def cycle(
    learner: CapacityLearner,
    start: int,
    *,
    span: int = 60,
    bought: float = 10.0,
    supplied: float = 8.1,
) -> None:
    """An ordinary charge from 10%, short pause and return to 10%."""
    for offset, level, power in ((0, 10, bought), (7200, 10 + span, -supplied)):
        for j in range(61):
            soc = level + span * (j / 60) * (1 if power > 0 else -1)
            kw = power * span / 100
            learner.update(start + offset + 60 * j, soc, max(kw, 0.0), max(-kw, 0.0))
        learner.update(start + offset + 3660, soc, 0.0, 0.0)


def measured(
    count: int = 7, *, varied: bool = True, period: int = 86400
) -> CapacityLearner:
    learner = CapacityLearner()
    for d in range(count):
        cycle(learner, d * period, span=80 if varied and d % 2 else 60)
    return learner


def test_ac_energy_does_not_pay_the_inverter_loss_twice():
    learner = measured()
    result = learner.calibration(10, 0.9)
    assert result.confirmed
    assert result.paired
    assert result.capacity == pytest.approx(9)
    assert result.planning_capacity == pytest.approx(9)
    assert result.planning_round_trip == pytest.approx(0.81)
    assert result.discharges == result.charges == result.days == 7
    assert result.confidence == "high"
    assert result.spread_pct == pytest.approx(0)
    assert result.planning_capacity * result.planning_round_trip**0.5 == pytest.approx(
        8.1
    )
    # A partially observed new cycle cannot survive a restart.
    learner.update(7 * 86400, 80, 0, 3)
    restored = CapacityLearner()
    restored.load(learner.dump())
    assert restored.calibration(10, 0.9) == result
    assert restored.start_soc is None


@pytest.mark.parametrize(
    ("learner", "reason", "confidence"),
    [
        (measured(1), "collecting", "low"),
        (measured(6), "collecting", "medium"),
        (measured(varied=False), "limited_range", "medium"),
        (measured(period=12000), "limited_days", "medium"),
    ],
)
def test_insufficient_evidence_keeps_owner_values(learner, reason, confidence):
    result = learner.calibration(10, 0.91)
    assert result.reason == reason
    assert result.confidence == confidence
    assert not result.confirmed
    assert result.planning_capacity == 10
    assert result.planning_round_trip == 0.91


def test_legacy_discharge_history_can_never_enable_joint_calibration():
    learner = CapacityLearner()
    learner.load([[75, 8.1]] * 10)
    result = learner.calibration(10, 0.9)
    assert result.capacity == 8.1
    assert not result.paired
    assert not result.confirmed
    assert result.planning_capacity == 10


@pytest.mark.parametrize(("bought", "supplied"), [(20, 8), (10, 15), (10, 5), (8, 8.2)])
def test_impossible_or_unreliable_ratios_do_not_change_planning(bought, supplied):
    learner = CapacityLearner()
    for day in range(8):
        cycle(
            learner,
            day * 86400,
            span=60 + day % 2 * 15,
            bought=bought,
            supplied=supplied,
        )
    r = learner.calibration(10, 0.92)
    assert not r.confirmed
    assert r.reason == "inconsistent"
    assert r.planning_round_trip == 0.92
    assert r.planning_capacity == 10


def test_one_glitch_cannot_move_centre_but_repeated_disagreement_reverts():
    learner = measured()
    cycle(learner, 7 * 86400, bought=13, supplied=10)
    result = learner.calibration(10, 0.9)
    assert result.confirmed
    assert result.rejected == 2
    assert result.capacity == pytest.approx(9)
    cycle(learner, 8 * 86400, bought=13, supplied=10)
    result = learner.calibration(10, 0.9)
    assert result.reason == "inconsistent"
    assert result.planning_capacity == 10


def test_excess_scatter_is_not_a_confident_measurement():
    learner = measured()
    cycle(learner, 7 * 86400, bought=10.8)
    result = learner.calibration(10, 0.9)
    assert result.spread_pct == pytest.approx(8)
    assert not result.confirmed


def test_stale_cycles_do_not_confirm_a_new_battery():
    learner = measured()
    learner.update(90 * 86400, 50, 0, 0)
    assert not learner.calibration(10, 0.9).confirmed
    # Changed capacity is checked against the newly configured rating.
    assert not measured().calibration(30, 0.9).confirmed


@pytest.mark.parametrize(
    ("ts", "soc", "cin", "cout"),
    [
        (60, None, 0.0, 2.0),
        (60, 75, None, 2.0),
        (60, 75, 0.0, None),
        (60, nan, 0.0, 2.0),
        (60, 101, 0.0, 2.0),
        (60, 75, 0.0, inf),
        (60, 75, -0.1, 2.0),
        (60, 75, 1.0, 2.0),
        (0, 75, 0.0, 2.0),
        (181, 75, 0.0, 2.0),
        (60, 50, 0.0, 2.0),
        (60, 80, 0.0, 2.0),
        (inf, 75, 0.0, 2.0),
    ],
)
def test_bad_or_discontinuous_meter_data_breaks_the_run(ts, soc, cin, cout):
    learner = CapacityLearner()
    learner.update(0, 75, 0.0, 2.0)
    learner.update(ts, soc, cin, cout)
    assert learner.rejected == 1
    assert not learner.drops
    assert learner.energy == 0


def test_corrupt_storage_and_duplicate_timestamps_never_multiply_evidence():
    learner = CapacityLearner()
    learner.load(
        {
            "version": 2,
            "runs": [None, [1, 2], [1, nan, 2, 3], [1, 60, 10, 4]] * 8,
            "drops": [[101, 10], [60, -1], [20, inf]],
            "rejected": "broken",
        }
    )
    assert not learner.drops
    assert learner.calibration(10, 0.9).charges == 1
    assert not learner.calibration(10, 0.9).confirmed


@pytest.mark.parametrize(
    ("inp", "out", "size", "change"),
    [
        (0, 1, 0, 0),
        (100, 90, -1, 0),
        (100, 90, 10, inf),
        (inf, 90, 10, 0),
        (100, 102, 10, 0),
        (100, 50, 10, 0),
        (100, -1, 10, 0),
    ],
)
def test_bad_aggregate_meter_data_returns_unknown(inp, out, size, change):
    assert round_trip(inp, out, size, change) is None


@pytest.mark.parametrize("change", [-30, 30])
def test_aggregate_efficiency_accounts_for_opening_and_closing_inventory(change):
    supplied = (100 * 0.9 - 10 * change / 100) * 0.9
    assert round_trip(100, supplied, 10, change) == pytest.approx(0.81)


def test_wear_paid_once_on_ac_output_only_and_separate_from_bill():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    slots = [
        Slot(start, 1, 0, 0, 0.04, 0),
        Slot(start + timedelta(hours=1), 1, 0, 4, 0.70, 0),
    ]
    spec = BatterySpec(10, 5, 5, round_trip=0.81)
    plan = plan_battery(slots, 10, spec, Limits(wear=0.03))
    assert plan.discharged_kwh == pytest.approx(4)
    assert plan.wear_cost == pytest.approx(0.12)
    assert plan.energy_cost == pytest.approx(
        sum(s.grid_in * s.buy - s.grid_out * s.sell for s in plan.slots)
    )
    assert plan.cost == pytest.approx(plan.energy_cost + 0.12)
    expensive = plan_battery(slots, 10, spec, Limits(wear=0.80))
    assert expensive.discharged_kwh == 0
    assert expensive.wear_cost == 0


def test_selling_charges_wear_on_battery_output_only():
    slot = Slot(datetime(2026, 1, 1, tzinfo=UTC), 1, 3, 1, 0.01, 0.7)
    plan = plan_battery(
        [slot],
        90,
        BatterySpec(10, 5, 5),
        Limits(allow_export=True, export_kw=4, wear=0.02),
    )
    assert plan.discharged_kwh == pytest.approx(2)
    assert plan.wear_cost == pytest.approx(0.04)
    assert plan.energy_cost == pytest.approx(-2.8)


def test_missing_sensors_age_evidence_even_after_restart():
    learner = measured()
    learner.update(90 * 86400, None, None, None)
    restored = CapacityLearner()
    restored.load(learner.dump())
    assert not restored.calibration(10, 0.9).confirmed
    assert restored.calibration(10, 0.9).days == 0


def test_inventory_across_disjoint_meter_intervals_can_exceed_one_cycle():
    # Two independent windows, each with a 60-point net increase.
    assert round_trip(100, (100 * 0.9 - 12) * 0.9, 10, 120) == pytest.approx(0.81)
