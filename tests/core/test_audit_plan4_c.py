# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Peak protection in time zones that are 30 or 45 minutes off a whole hour."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.peak import peak_target
from custom_components.hecs.core.planner import Limits, Slot

SPEC = BatterySpec(40, 5, 5, round_trip=0.81)  # 0.9 each way
RULES = Limits(8, 3, wear=0.01, reserve_soc=20)
CHEAP, DEAR = 0.09, 0.41

# Minutes between a whole hour of the clock and a whole hour of the hourly history.
ZONES = ["Australia/Perth", "Australia/Adelaide", "Asia/Kathmandu"]


def noon(zone: str) -> datetime:
    """A slot boundary at 12:00, or at 11:45 in Kathmandu."""
    here = datetime(2026, 5, 20, 12, tzinfo=ZoneInfo(zone))
    past = int(here.timestamp()) % 1800
    return here - timedelta(seconds=past)


def ahead(zone: str, first: int = 17, last: int = 21) -> list[Slot]:
    """Twelve hours of half-hour slots, 1 kW of use, dear from `first` to `last`.

    A slot with a price change inside has the average by the minute.
    """
    slots = []
    for index in range(24):
        start = noon(zone) + timedelta(minutes=30 * index)
        clock = [start + timedelta(minutes=m) for m in range(30)]
        dear = sum(first <= t.hour < last for t in clock)
        buy = (dear * DEAR + (30 - dear) * CHEAP) / 30
        slots.append(Slot(start, 0.5, 0.0, 0.5, buy, 0.0))
    return slots


def history(zone: str, kw: dict[int, float]) -> dict[int, HourRow]:
    """Two weeks of UTC hours. `kw` is the steady use of each number of days ago."""
    rows = {}
    for ago, load in kw.items():
        middle = noon(zone) - timedelta(days=ago)
        begin = int(middle.astimezone(UTC).timestamp()) // 3600 * 3600
        for hour in range(12):
            ts = begin + 3600 * hour
            rows[ts] = HourRow(ts, load=load, seconds=3600)
    return rows


@pytest.mark.parametrize("zone", ZONES)
def test_gapplan_05_the_goal_is_the_same_in_every_time_zone(zone: str) -> None:
    """The same house with the same prices gets the same goal wherever the clock is."""
    slots = ahead(zone)
    target = peak_target(
        slots, history(zone, {d: 0.25 * d for d in range(1, 15)}), SPEC, RULES
    )
    # Four dear hours at 0.25 kW times the days ago. Worth it with a chance above
    # 0.09 / (0.81 * 0.40) = 0.2778, so 15 * 0.7222 = 10.8: the 11th of 14 evenings.
    # 4 h * 2.75 kW = 11 kWh, and 11 / 0.9 = 12.22 kWh has to be stored.
    assert target is not None
    assert target.days == 14
    assert target.risk_kwh == pytest.approx(11 / 0.9)
    # The forecast is four hours at 1 kW, without the cheap minutes of a mixed slot.
    assert target.forecast_kwh == pytest.approx(4 / 0.9)
    # 20% + 12.22 / 40.
    assert target.target_soc == pytest.approx(20 + 100 * 11 / 0.9 / 40)
    # The goal is for the end of the last half hour that is cheap to its end.
    ends = slots[target.slot].start + timedelta(minutes=30)
    dear_from = ends.replace(hour=17, minute=0)
    assert slots[target.slot].buy == pytest.approx(CHEAP)
    assert timedelta(0) <= dear_from - ends <= timedelta(minutes=15)


@pytest.mark.parametrize(
    ("zone", "kwh"),
    [("Australia/Perth", 0.0), ("Australia/Adelaide", 1.0), ("Asia/Kathmandu", 1.5)],
)
def test_gapplan_05_an_hour_across_the_price_change_counts_in_part(
    zone: str, kwh: float
) -> None:
    """Of an hour of history that began before the dear time only the rest counts."""
    rows = history(zone, dict.fromkeys(range(1, 15), 0.0))
    for ago in range(1, 15):
        dear_from = noon(zone).replace(hour=17, minute=0) - timedelta(days=ago)
        # The last hour of history that starts before 17:00. In Perth that is
        # 16:00, in Adelaide 16:30 and in Kathmandu 16:45.
        ts = (int(dear_from.timestamp()) - 1) // 3600 * 3600
        rows[ts].load = 2.0
    # 2 kWh in that hour: none, half and three quarters of it after 17:00.
    slots = [replace(s, load=0.0) for s in ahead(zone)]
    target = peak_target(slots, rows, SPEC, RULES)
    if not kwh:
        assert target is None
        return
    assert target is not None
    assert target.risk_kwh == pytest.approx(kwh / 0.9)


@pytest.mark.parametrize("zone", ZONES)
@pytest.mark.parametrize("last", [False, True], ids=["first-hour", "last-hour"])
def test_gapplan_05_a_gap_in_either_part_of_an_hour_drops_the_day(
    zone: str, last: bool
) -> None:
    """A day with a dear minute that nobody measured says nothing about the use."""
    rows = history(zone, dict.fromkeys(range(1, 15), 1.0))
    for ago in range(1, 9):  # leaves six of the seven days it needs
        clock = 20 if last else 17
        dear = noon(zone).replace(hour=clock, minute=59 if last else 0)
        del rows[int((dear - timedelta(days=ago)).timestamp()) // 3600 * 3600]
    assert peak_target(ahead(zone), rows, SPEC, RULES) is None


@pytest.mark.parametrize(
    "zone",
    ["Australia/Perth", "Australia/Adelaide"],
)
def test_gapplan_05_the_hours_after_the_dear_time_still_count(zone: str) -> None:
    """Learning from the hours until the next cheap block works in both zones too."""
    slots = [
        replace(s, buy=0.20) if s.start.hour in (21, 22) else s for s in ahead(zone)
    ]
    rows = {}
    for block in (0, 14):
        for ts, row in history(zone, dict.fromkeys(range(1, 15), 1.0)).items():
            rows[ts - block * 86400] = replace(row, ts=ts - block * 86400)
    target = peak_target(slots, rows, SPEC, replace(RULES, wear=0.0))
    # Two more hours at 1 kW and 20c, worth 0.9 * 0.20 against 0.09 / 0.9 = 0.10.
    assert target is not None
    assert target.risk_kwh == pytest.approx(4 / 0.9)
    assert target.overnight.tested == 14
    assert target.overnight.extra_kwh == pytest.approx(2 / 0.9)


def test_gapplan_05_other_price_changes_are_still_left_alone() -> None:
    """A price that changes at another minute than the whole hour gets no goal."""
    zone = "Asia/Kathmandu"
    rows = history(zone, dict.fromkeys(range(1, 15), 1.0))
    slots = ahead(zone)
    mixed = next(i for i, s in enumerate(slots) if s.buy != CHEAP)
    odd = [*slots]
    odd[mixed] = replace(odd[mixed], buy=0.20)  # not the average of 0.09 and 0.41
    assert peak_target(slots, rows, SPEC, RULES) is not None
    assert peak_target(odd, rows, SPEC, RULES) is None
