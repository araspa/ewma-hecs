# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The meter's own counters decide how much energy was bought and sold."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.counter import Count, Counter
from custom_components.hecs.core.field import Decision, FieldTrial
from custom_components.hecs.core.ledger import Ledger, Snapshot
from custom_components.hecs.core.planner import SELF_USE, Limits

TICK = 10


def run(
    counter: Counter,
    powers: list[float],
    real: list[float],
    *,
    every: int = 1,
    step: float = 0.001,
    start: float = 100.0,
) -> tuple[float, float]:
    """Feed power readings and a counter. Returns what was booked and what was real."""
    booked = total = 0.0
    counter.settle(0.0, Count(start, 0.0, step))
    seen = Count(start, 0.0, step)
    for i, (power, true) in enumerate(zip(powers, real, strict=True), 1):
        total += true * TICK / 3600
        if i % every == 0:
            shown = int((start + total) / step + 1e-6) * step
            seen = Count(shown, i * TICK, step)
        got = counter.settle(power * TICK / 3600, seen)
        assert got >= 0
        booked += got
    return booked, total


@pytest.mark.parametrize(("every", "step"), [(1, 0.001), (30, 0.001), (6, 0.1)])
def test_flutter_around_zero_is_not_bought(every: int, step: float) -> None:
    """A battery that follows the house swings around zero. The meter nets that."""
    powers = [0.04 if i % 2 else 0.0 for i in range(8640)]
    booked, real = run(Counter(), powers, [0.0] * 8640, every=every, step=step)
    assert sum(powers) * TICK / 3600 == pytest.approx(0.48)
    assert abs(booked - real) <= step + 0.04 * TICK * every / 3600


@pytest.mark.parametrize("bias", [0.8, 1.0, 1.3])
def test_follows_a_meter_that_reads_differently(bias: float) -> None:
    """The error stays within one step however long it runs."""
    real = [(i % 700) / 200 for i in range(17280)]
    counter = Counter()
    booked, total = run(counter, [p * bias for p in real], real, every=6)
    assert counter.used
    assert total > 80
    assert booked == pytest.approx(total, abs=0.05)


@pytest.mark.parametrize("days", [1, 7])
def test_a_coarse_counter_stays_within_what_it_hides(days: int) -> None:
    """Whole kWh hide up to one at the start and one at the end, never more."""
    ticks = 8640 * days
    booked, total = run(Counter(), [1.0] * ticks, [1.2] * ticks, every=6, step=1.0)
    assert abs(booked - total) <= 2.0
    assert total - 24.0 * days > 4.0


def test_no_counter_leaves_the_readings_alone() -> None:
    """Without a counter nothing changes."""
    counter = Counter()
    assert counter.settle(0.25, None) == 0.25
    assert not counter.used


@pytest.mark.parametrize("new", [0.0, 99.0, 5000.0])
def test_reset_or_jump_starts_afresh(new: float) -> None:
    """A daily total that goes back to zero, or a new meter, is no energy."""
    counter = Counter()
    counter.settle(0.0, Count(100.0, 0.0, 0.001))
    assert counter.settle(0.01, Count(100.01, 10.0, 0.001)) == pytest.approx(0.01)
    assert counter.settle(0.01, Count(new, 20.0, 0.001)) == pytest.approx(0.01)
    assert counter.settle(0.01, Count(new + 0.01, 30.0, 0.001)) == pytest.approx(0.01)


def test_a_counter_of_something_else_is_dropped_and_can_come_back() -> None:
    """The solar counter in the wrong field must not become the bill."""
    counter = Counter()
    booked = 0.0
    counter.settle(0.0, Count(0.0, 0.0, 0.001))
    for i in range(1, 2000):
        booked += counter.settle(0.0, Count(i * 0.012, i * TICK, 0.001))
    assert not counter.used
    assert booked < 5.1
    before = 1999 * 0.012
    for i in range(1, 9000):
        counter.settle(0.01, Count(before + i * 0.01, 20000 + i * TICK, 0.001))
    assert counter.used


def test_a_glitch_is_not_bought() -> None:
    """One wrong value of a few kWh is not booked at once."""
    counter = Counter()
    counter.settle(0.0, Count(100.0, 0.0, 0.001))
    assert counter.settle(0.0, Count(104.0, 10.0, 0.001)) == 0.0
    assert counter.settle(0.0, Count(100.0, 20.0, 0.001)) == 0.0


def test_ledger_splits_counted_energy_over_the_hours_and_prices() -> None:
    """The kWh are the meter's, the hour and the price are those of the readings."""
    ledger = Ledger()
    base = 7200.0
    ledger.add(Snapshot(base - 30, 0, 1, 1, 0, price_in=0.2, price_out=0.1))
    ledger.add(
        Snapshot(base + 90, 0, 1, 1, 0, price_in=0.4, price_out=0.1, bought=0.4, sold=0)
    )
    first, second = ledger.rows[3600], ledger.rows[7200]
    assert first.grid_in == pytest.approx(0.1)
    assert second.grid_in == pytest.approx(0.3)
    assert first.cost + second.cost == pytest.approx(0.1 * 0.2 + 0.3 * 0.4)
    assert first.load + second.load == pytest.approx(120 / 3600)


def test_ledger_books_counted_energy_when_the_readings_say_zero() -> None:
    """A short draw that no reading caught is still paid for."""
    ledger = Ledger()
    ledger.add(Snapshot(0, 0, 0, 0, 0, price_in=0.5, price_out=0.1))
    ledger.add(
        Snapshot(60, 0, 0, 0, 0, price_in=0.5, price_out=0.1, bought=0.02, sold=0.01)
    )
    assert ledger.rows[0].cost == pytest.approx(0.01)
    assert ledger.rows[0].credit == pytest.approx(0.001)


def test_comparison_pays_what_the_meter_counted() -> None:
    """Only what was really paid changes. The model keeps its own loads."""
    spec = BatterySpec(capacity=10, max_charge=5, max_discharge=5, min_soc=10)
    totals = []
    for counted in (False, True):
        trial = FieldTrial()
        for t in range(0, 301, 60):
            snap = Snapshot(
                86400 * 20000 + t,
                0,
                1,
                1,
                0,
                soc=50,
                price_in=0.3,
                price_out=0.1,
                bought=1 / 120 if counted else None,
                sold=0.0 if counted else None,
            )
            trial.observe(
                snap.ts,
                Decision(snap, SELF_USE, 0, spec, Limits(), 0.1, True),
                lambda ts: datetime.fromtimestamp(ts, UTC),
            )
        totals.append(trial.total())
    power, meter = totals
    assert power.matched == meter.matched == 1
    assert power.paid == pytest.approx(0.3 / 12)
    assert meter.paid == pytest.approx(0.3 * 5 / 120)
    assert meter.bought == pytest.approx(5 / 120)
    assert meter.simulated == pytest.approx(power.simulated)
    again = FieldTrial()
    trial.load({"version": 1, "days": {}})
    again.load(trial.dump())
    assert again.total().paid == pytest.approx(meter.paid)
