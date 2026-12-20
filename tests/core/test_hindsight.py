# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A finished day is planned again with everything known, and the gap is learned from."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.hindsight import (
    HIGH,
    KEEP_DAYS,
    LOW,
    Hindsight,
    Trim,
    look_back,
    reason,
    remember,
    totals,
)
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import (
    CHARGE,
    SELF_USE,
    Limits,
    Slot,
    plan_battery,
    step,
)

SPEC = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
LIMITS = Limits()
START = datetime(2026, 7, 1, 0, 0, tzinfo=UTC)


def price(hour: int) -> float:
    if 9 <= hour < 15:
        return 0.09
    if 15 <= hour < 21:
        return 0.55
    return 0.24


def slots(sun: float = 0.0, load: float = 1.0, flat: float | None = None, days=1):
    out = []
    for i in range(24 * days):
        when = START + timedelta(hours=i)
        light = sun * max(0.0, 1 - abs(when.hour - 12) / 6)
        buy = flat if flat is not None else price(when.hour)
        out.append(Slot(when, 1.0, light, load, buy, 0.02))
    return out


def lived(day: list[Slot], start_soc: float, actions) -> list[HourRow]:
    """The hours as the meters would record them when the battery did `actions`."""
    energy = SPEC.capacity * start_soc / 100
    rows = []
    for slot in day:
        action, fraction = actions(slot)
        energy, bought, sold, _, _ = step(
            slot, 0.0, energy, action, fraction, SPEC, LIMITS
        )
        rows.append(
            HourRow(
                ts=int(slot.start.timestamp()),
                pv=slot.pv,
                load=slot.load,
                grid_in=bought,
                grid_out=sold,
                seconds=3600,
                soc=100 * energy / SPEC.capacity,
            )
        )
    return rows


def self_use(_slot: Slot) -> tuple[str, float]:
    return SELF_USE, 0.0


def judge(day, rows, start_soc=20.0, later=None):
    more = slots(days=2)[24:36] if later is None else later
    return look_back("2026-07-01", rows, day, more, start_soc, SPEC, LIMITS)


def test_a_flat_price_leaves_nothing_to_win():
    day = slots(flat=0.30)
    look = judge(day, lived(day, 20, self_use), later=slots(flat=0.30, days=2)[24:36])
    assert look is not None
    assert look.score is None
    assert look.lost < 0.05


def test_doing_nothing_on_a_peak_day_runs_short():
    day = slots()
    look = judge(day, lived(day, 20, self_use))
    assert look is not None
    assert look.lost > 1.0
    assert look.short > look.spare
    assert look.score == 0
    assert abs(look.paid - look.simple) < 0.01
    trim = Trim()
    assert trim.learn(look) > 0
    assert trim.value > 1
    assert trim.days == 1


def test_following_the_perfect_plan_scores_full_marks():
    day = slots()
    later = slots(days=2)[24:36]
    plan = plan_battery([*day, *later], 20, SPEC, LIMITS)
    todo = {s.start: s for s in plan.slots}

    def perfect(slot: Slot) -> tuple[str, float]:
        made = todo[slot.start]
        return made.action, made.charge_kw / SPEC.max_charge

    look = judge(day, lived(day, 20, perfect), later=later)
    assert look is not None
    assert look.lost < 0.05
    assert look.score is not None
    assert look.score > 97
    trim = Trim()
    assert trim.learn(look) == 0
    assert trim.value == 1
    assert trim.days == 0
    assert reason(look, 0.4, 0.4) == "The plan was close to the best the day allowed"


def test_buying_before_a_sunny_day_is_charged_as_spare():
    day = slots(sun=6.0)

    def greedy(slot: Slot) -> tuple[str, float]:
        return (CHARGE, 1.0) if slot.start.hour < 6 else (SELF_USE, 0.0)

    look = judge(day, lived(day, 20, greedy))
    assert look is not None
    assert look.lost > 0.2
    assert look.spare > look.short
    trim = Trim()
    assert trim.learn(look) < 0
    assert trim.value < 1


def test_caution_stays_inside_its_limits():
    short = Hindsight("d", 5.0, 1.0, 5.0, 4.0, 0.0)
    spare = Hindsight("d", 5.0, 1.0, 5.0, 0.0, 4.0)
    trim = Trim()
    for _ in range(200):
        trim.learn(short)
    assert trim.value == HIGH
    for _ in range(400):
        trim.learn(spare)
    assert trim.value == LOW


def test_a_day_with_holes_is_not_judged():
    day = slots()
    rows = lived(day, 20, self_use)
    thin = [replace(r, seconds=600) if i < 6 else r for i, r in enumerate(rows)]
    assert judge(day, thin) is None
    assert judge(day[:-1], rows[:-1]) is not None
    assert judge(day, rows[:-1]) is None
    gap = [*rows[:10], *rows[11:]]
    assert judge([*day[:10], *day[11:]], gap) is None
    blind = [replace(r, soc=None) for r in rows]
    assert judge(day, blind) is None
    no_battery = replace(SPEC, capacity=0)
    assert look_back("d", rows, day, [], 20, no_battery, LIMITS) is None


def test_energy_left_at_midnight_is_not_counted_as_waste():
    """A battery filled on cheap power for tomorrow is not a loss today."""
    day = slots()

    def late(slot: Slot) -> tuple[str, float]:
        return (CHARGE, 1.0) if slot.start.hour >= 21 else (SELF_USE, 0.0)

    kept = judge(day, lived(day, 20, late))
    plain = judge(day, lived(day, 20, self_use))
    assert kept is not None
    assert plain is not None
    assert kept.paid - plain.paid > 1.0  # the bill for the day is higher
    assert kept.lost - plain.lost < 0.5  # but most of it comes back in the morning


def test_the_record_survives_storage():
    look = Hindsight("2026-07-01", 3.21, 1.5, 4.0, 1.0, 0.71)
    assert Hindsight.restore(look.dump()) == look
    for bad in (None, {}, [], ["d", 1, 2], [1, 2, 3, 4, 5, 6], ["d", 1, 2, "x", 4, 5]):
        assert Hindsight.restore(bad) is None
    assert Hindsight.restore(["d", True, 2, 3, 4, 5]) is None
    trim = Trim(1.3, 7)
    again = Trim()
    again.load(trim.dump())
    assert again == trim
    again.load({"value": 99, "days": -4})
    assert again.value == HIGH
    assert again.days == 0
    again.load("nonsense")
    assert again.value == HIGH


def test_history_keeps_a_month_and_one_verdict_a_day():
    history: list[Hindsight] = []
    for i in range(KEEP_DAYS + 5):
        day = (START + timedelta(days=i)).date().isoformat()
        history = remember(history, Hindsight(day, 2.0, 1.0, 3.0, 0.5, 0.5))
    assert len(history) == KEEP_DAYS
    last = history[-1].day
    history = remember(history, Hindsight(last, 1.0, 1.0, 3.0, 0.0, 0.0))
    assert len(history) == KEEP_DAYS
    assert history[-1].paid == 1.0
    lost, score = totals(history)
    assert lost == KEEP_DAYS - 1
    assert score is not None
    assert 50 < score < 55
    assert totals([]) == (0.0, None)


def test_the_reason_names_the_cause_without_money():
    short = Hindsight("d", 5.0, 1.0, 5.0, 3.0, 1.0)
    text = reason(short, -0.31, 0.2)
    assert text.startswith("The battery ran short")
    assert "31% less sun than forecast" in text
    assert "20% more than expected" in text
    assert "$" not in text
    spare = Hindsight("d", 5.0, 1.0, 5.0, 1.0, 3.0)
    assert reason(spare, 0.05, None) == (
        "More was bought or kept back than the day needed"
    )


def test_a_price_below_zero_does_not_make_every_hour_dear():
    day = [replace(s, buy=-0.10) if s.start.hour == 12 else s for s in slots(sun=6.0)]

    def greedy(slot: Slot) -> tuple[str, float]:
        return (CHARGE, 1.0) if slot.start.hour < 6 else (SELF_USE, 0.0)

    look = judge(day, lived(day, 20, greedy))
    assert look is not None
    assert look.spare > look.short
    assert Trim().learn(look) < 0
