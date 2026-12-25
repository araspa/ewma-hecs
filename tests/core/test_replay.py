# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Replaying the meter history as run and as HECS would have run it."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import SELF_USE, Limits, Slot, step
from custom_components.hecs.core.replay import NOTE, NOTE_LITTLE, replay
from custom_components.hecs.core.tariff import Tariff, Window

from .effort import LINES_A_STEP, effort

PERTH = timezone(timedelta(hours=8))
SYDNEY = ZoneInfo("Australia/Sydney")
START = datetime(2026, 11, 1, tzinfo=PERTH)
SPEC = BatterySpec(capacity=10.0, max_charge=5.0, max_discharge=5.0)
NO_GRID = Limits(allow_grid_charge=False)
FLAT = Tariff("Flat", 0.3, export_rate=0.05)
NIGHT = Tariff(
    "Cheap nights",
    0.5,
    windows=[Window("Off-peak", 0.1, 0, 6 * 60)],
    export_rate=0.05,
)


def perth(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, PERTH)


def sydney(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, SYDNEY)


def sun(hour: int) -> float:
    return max(0.0, 3.0 - abs(hour - 12) * 0.6)


def use(hour: int) -> float:
    return 1.5 if 17 <= hour <= 21 else 0.6


def plain_rows(
    days: int, *, start: datetime = START, soc: float | None = 10.0
) -> list[HourRow]:
    """A house with no sun whose battery did nothing."""
    first = int(start.timestamp())
    return [
        HourRow(ts=first + h * 3600, load=1.0, grid_in=1.0, seconds=3600, soc=soc)
        for h in range(days * 24)
    ]


def self_use_rows(days: int, spec: BatterySpec = SPEC) -> list[HourRow]:
    """A house with sun whose battery really ran in plain self-use."""
    first = int(START.timestamp())
    energy = spec.capacity * 0.5
    rows = []
    for h in range(days * 24):
        when = perth(first + h * 3600)
        slot = Slot(when, 1.0, sun(when.hour), use(when.hour), 0.3, 0.05)
        energy, grid_in, grid_out, charged, discharged = step(
            slot, 0.0, energy, SELF_USE, 0.0, spec, NO_GRID
        )
        rows.append(
            HourRow(
                ts=first + h * 3600,
                pv=slot.pv,
                load=slot.load,
                grid_in=grid_in,
                grid_out=grid_out,
                batt_in=charged,
                batt_out=discharged,
                seconds=3600,
                soc=100 * energy / spec.capacity,
            )
        )
    return rows


def test_flat_plan_in_plain_self_use_saves_almost_nothing() -> None:
    result = replay(self_use_rows(8), FLAT, perth, SPEC, NO_GRID)
    assert result is not None
    assert result.days == 8
    assert result.actual > 1.0
    assert abs(result.saved) < 0.01 * result.actual
    assert result.note == NOTE + NOTE_LITTLE


def test_cheap_nights_with_grid_charging_give_a_clear_saving() -> None:
    result = replay(plain_rows(7), NIGHT, perth, SPEC, Limits())
    assert result is not None
    # As run: 6 kWh a day at 0.10 and 18 kWh at 0.50.
    assert result.actual == pytest.approx(7 * (0.6 + 9.0))
    assert result.saved > 0.25 * result.actual
    assert result.note == NOTE
    assert result.best_day is not None
    assert result.best_day[1] > 0


def test_per_day_adds_up_to_the_totals() -> None:
    result = replay(plain_rows(9), NIGHT, perth, SPEC, Limits())
    assert result is not None
    assert [d[0] for d in result.per_day] == [
        date(2026, 11, 1) + timedelta(days=i) for i in range(9)
    ]
    assert sum(d[1] for d in result.per_day) == pytest.approx(result.actual, abs=1e-6)
    assert sum(d[2] for d in result.per_day) == pytest.approx(result.planned, abs=1e-6)
    assert result.saved == pytest.approx(result.actual - result.planned, abs=1e-6)
    best = max(result.per_day, key=lambda d: d[1] - d[2])
    assert result.best_day == (best[0], pytest.approx(best[1] - best[2], abs=1e-4))


def test_a_missing_hour_drops_that_day_and_splits_the_runs() -> None:
    rows = plain_rows(10)
    del rows[4 * 24 + 13]
    result = replay(rows, NIGHT, perth, SPEC, Limits())
    assert result is not None
    assert result.days == 9
    assert date(2026, 11, 5) not in [d[0] for d in result.per_day]


def test_a_run_starts_again_from_the_level_its_first_row_shows() -> None:
    rows = plain_rows(8, soc=None)
    rows[96:] = [replace(r, soc=90.0) for r in rows[96:]]
    split = rows[:72] + rows[96:]
    parted = replay(split, NIGHT, perth, SPEC, Limits())
    before = replay(rows[:72], NIGHT, perth, SPEC, Limits(), min_days=1)
    after = replay(rows[96:], NIGHT, perth, SPEC, Limits(), min_days=1)
    assert parted is not None
    assert before is not None
    assert after is not None
    assert parted.days == 7
    assert date(2026, 11, 4) not in [d[0] for d in parted.per_day]
    # Each side of the gap is its own run: the second starts from the 90% its first
    # row shows, not from where the first run left the battery.
    assert parted.per_day == before.per_day + after.per_day


def test_fewer_than_min_days_gives_none() -> None:
    assert replay(plain_rows(6), NIGHT, perth, SPEC, Limits()) is None
    result = replay(plain_rows(6), NIGHT, perth, SPEC, Limits(), min_days=6)
    assert result is not None
    assert result.days == 6
    assert replay([], NIGHT, perth, SPEC, Limits()) is None


def test_no_battery_gives_none() -> None:
    empty = replace(SPEC, capacity=0.0)
    assert replay(plain_rows(8), NIGHT, perth, empty, Limits()) is None


def test_an_incomplete_hour_drops_the_day() -> None:
    rows = plain_rows(8)
    rows[30] = replace(rows[30], seconds=3000)
    result = replay(rows, NIGHT, perth, SPEC, Limits())
    assert result is not None
    assert result.days == 7
    assert date(2026, 11, 2) not in [d[0] for d in result.per_day]


def test_a_day_that_starts_late_or_ends_early_is_dropped() -> None:
    rows = plain_rows(9)
    late = rows[1:]
    result = replay(late, NIGHT, perth, SPEC, Limits())
    assert result is not None
    assert result.days == 8
    assert result.per_day[0][0] == date(2026, 11, 2)
    early = replay(rows[:-1], NIGHT, perth, SPEC, Limits())
    assert early is not None
    assert early.per_day[-1][0] == date(2026, 11, 8)


def test_rows_out_of_order_or_repeated_are_read_once_in_order() -> None:
    rows = plain_rows(7)
    mixed = list(reversed(rows)) + rows[:5]
    assert replay(mixed, NIGHT, perth, SPEC, Limits()) == replay(
        rows, NIGHT, perth, SPEC, Limits()
    )


def test_days_when_clocks_change_count_as_whole_days() -> None:
    start = datetime(2026, 9, 30, tzinfo=SYDNEY)
    first = int(start.timestamp())
    end = int(datetime(2026, 10, 9, tzinfo=SYDNEY).timestamp())
    rows = [
        HourRow(ts=ts, load=1.0, grid_in=1.0, seconds=3600)
        for ts in range(first, end, 3600)
    ]
    result = replay(rows, NIGHT, sydney, SPEC, Limits())
    assert result is not None
    assert result.days == 9
    short = next(d for d in result.per_day if d[0] == date(2026, 10, 4))
    assert short[1] == pytest.approx(5 * 0.1 + 18 * 0.5)


def test_unknown_level_starts_at_half() -> None:
    known = replay(plain_rows(7, soc=10.0), NIGHT, perth, SPEC, Limits())
    unknown = replay(plain_rows(7, soc=None), NIGHT, perth, SPEC, Limits())
    assert known is not None
    assert unknown is not None
    assert unknown.per_day[0][2] < known.per_day[0][2]


def test_a_battery_that_cannot_move_saves_nothing() -> None:
    stuck = replace(SPEC, max_charge=0.0, max_discharge=0.0)
    result = replay(plain_rows(7), NIGHT, perth, stuck, Limits())
    assert result is not None
    assert result.saved == 0
    assert result.best_day is None
    assert result.note == NOTE + NOTE_LITTLE


def test_wear_is_charged_on_the_planned_side() -> None:
    free = replay(plain_rows(7), NIGHT, perth, SPEC, Limits())
    worn = replay(plain_rows(7), NIGHT, perth, SPEC, Limits(wear=0.05))
    assert free is not None
    assert worn is not None
    assert worn.actual == free.actual
    assert worn.planned > free.planned


def test_live_prices_use_the_recorded_price() -> None:
    live = replace(FLAT, live=True)
    rows = [replace(r, price_in=1.0, price_out=0.0) for r in plain_rows(7)]
    result = replay(rows, live, perth, SPEC, NO_GRID)
    assert result is not None
    assert result.actual == pytest.approx(7 * 24 * 1.0)


def test_missing_live_prices_do_not_turn_into_a_fallback_replay() -> None:
    live = replace(FLAT, live=True)
    assert replay(plain_rows(7), live, perth, SPEC, NO_GRID) is None


def test_replay_does_not_call_emptying_a_full_battery_a_saving() -> None:
    rows = plain_rows(7, soc=100)
    result = replay(rows, FLAT, perth, replace(SPEC, round_trip=1.0), NO_GRID)
    assert result is not None
    assert result.saved == pytest.approx(0.0)


def test_replay_keeps_the_recorded_free_hour_on_a_fixed_tariff() -> None:
    rows = plain_rows(7)
    rows[8].price_in, rows[8].price_out = 0.0, 0.05
    result = replay(rows, FLAT, perth, SPEC, NO_GRID)
    assert result is not None
    assert result.actual == pytest.approx((7 * 24 - 1) * 0.30)


def test_tapered_battery_still_charges_as_planned() -> None:
    tapered = replace(SPEC, taper=(5.0, 5.0, 4.0, 2.0))
    result = replay(plain_rows(7), NIGHT, perth, tapered, Limits())
    assert result is not None
    assert result.saved > 0


def test_thirty_five_days_replay_quickly() -> None:
    """Each day is planned once, on a slow machine and on a fast one."""
    rows = self_use_rows(35)
    result, steps, lines = effort(
        lambda: replay(rows, NIGHT, perth, SPEC, Limits()), step
    )
    assert result is not None
    assert result.days == 35
    # Each day is planned with the next one in view, and only the last has none.
    # Five choices an hour: self-use, hold and three charge rates. A plan of 48
    # hours tries each at 41 battery levels in the 47 later hours, and each once in
    # all 48: 47 x 41 x 5 + 48 x 5 = 9,875. The last one, of 24 hours, takes
    # 23 x 41 x 5 + 24 x 5 = 4,835. So 34 x 9,875 + 4,835.
    assert 0 < steps <= 340_585
    assert lines <= LINES_A_STEP * steps


def test_clock_in_utc_moves_the_days() -> None:
    utc_clock = lambda ts: datetime.fromtimestamp(ts, UTC)  # noqa: E731
    result = replay(plain_rows(9), NIGHT, utc_clock, SPEC, Limits())
    assert result is not None
    # Perth midnight is 16:00 UTC, so the first and last UTC days are broken.
    assert result.days == 8


def test_replay_charges_only_incremental_wear_across_identical_discharge():
    rows = self_use_rows(7)
    worn = replay(
        rows, FLAT, perth, SPEC, replace(NO_GRID, wear=0.04, allow_hold=False)
    )
    assert worn is not None
    assert abs(worn.saved) < 0.01
    assert "difference in battery wear" in worn.note
    assert worn.actual == pytest.approx(
        sum(row.grid_in * 0.3 - row.grid_out * 0.05 for row in rows), abs=0.001
    )


def test_replay_rejects_missing_or_invalid_wear_inputs():
    rows = plain_rows(7)
    rows[9].batt_out = float("nan")
    assert replay(rows, NIGHT, perth, SPEC, Limits(wear=0.01)) is None
    assert replay(rows, NIGHT, perth, SPEC, Limits(wear=-0.01)) is None
