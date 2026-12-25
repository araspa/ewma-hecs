# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Money of an hour in which the clocks change."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.savings import bill, cost_gap
from custom_components.hecs.core.tariff import Tariff, Window

SYDNEY = ZoneInfo("Australia/Sydney")
ADELAIDE = ZoneInfo("Australia/Adelaide")
HALF = timedelta(minutes=30)
# On 5 April 2026 the clocks of Sydney go from 03:00 back to 02:00, at 16:00 UTC.
BACK = datetime(2026, 4, 4, 16, tzinfo=UTC)
# On 4 October 2026 they go from 02:00 to 03:00. In Adelaide, at UTC+9:30, that is in
# the middle of a saved hour, which starts at 01:30 on the clock.
FORWARD = datetime(2026, 10, 3, 16, tzinfo=UTC)


def battery_first(when: datetime, cost: float) -> HourRow:
    """A house on 2 kW: half an hour on its battery, then half an hour on the grid."""
    return HourRow(
        ts=int(when.timestamp()),
        load=2.0,
        grid_in=1.0,
        batt_out=1.0,
        cost=cost,
        seconds=3600.0,
    )


def half_hours(first: datetime, *prices: float) -> Tariff:
    """A live plan with a price for each half hour from `first` on."""
    table = [
        (first + n * HALF, first + (n + 1) * HALF, price)
        for n, price in enumerate(prices)
    ]
    return Tariff("Live", 9.0, live=True, dynamic_import=table)


@pytest.mark.parametrize(
    "start",
    [
        pytest.param(BACK, id="second-02:00"),
        pytest.param(BACK - timedelta(hours=1), id="control-first-02:00"),
        pytest.param(BACK + timedelta(hours=1), id="control-03:00"),
    ],
)
def test_lead_129_each_two_oclock_hour_has_its_own_live_price(start: datetime) -> None:
    """The second 02:00 hour is not priced with the prices of the first one."""
    # 0.80 in the hour before and after. In the hour itself 0.20 and then 0.40.
    plan = half_hours(start - 2 * HALF, 0.80, 0.80, 0.20, 0.40, 0.80, 0.80)
    # The battery ran the house at 0.20 and the grid did at 0.40: 0.40 was paid.
    row = battery_first(start, 0.40)
    found = bill([row], plan, lambda ts: datetime.fromtimestamp(ts, SYDNEY))
    # Without the battery 1 x 0.20 + 1 x 0.40 = 0.60, which is 0.20 more.
    assert found.no_battery == pytest.approx(0.60)
    assert found.saved_battery == pytest.approx(0.20)
    assert found.saved_total == pytest.approx(0.20)


@pytest.mark.parametrize(
    ("start", "change"),
    [
        # 01:30 to 02:00, then 03:00 to 03:30.
        pytest.param(FORWARD, 3, id="clocks-go-forward"),
        # One day later, 01:30 to 02:30, with the new price from 02:00.
        pytest.param(FORWARD + timedelta(hours=23), 2, id="control-next-day"),
    ],
)
def test_lead_129_a_fixed_price_that_starts_as_the_clocks_go_forward(
    start: datetime, change: int
) -> None:
    """In Adelaide the hour of the change holds the prices of both its halves."""
    plan = Tariff("Night", 0.30, [Window("Cheap", 0.10, change * 60, 6 * 60)])
    # The battery ran the house at 0.30 and the grid did at 0.10: 0.10 was paid.
    row = battery_first(start, 0.10)

    def clock(ts: int) -> datetime:
        return datetime.fromtimestamp(ts, ADELAIDE)

    assert clock(row.ts).strftime("%H:%M") == "01:30"
    found = bill([row], plan, clock)
    # Without the battery 1 x 0.30 + 1 x 0.10 = 0.40, which is 0.30 more.
    assert found.no_battery == pytest.approx(0.40)
    assert found.saved_battery == pytest.approx(0.30)


@pytest.mark.parametrize(
    ("day", "hours", "cheap", "missed"),
    [
        # The clock never showed 02:00 to 03:00, so all power cost 0.30 that day.
        pytest.param(4, 23, set(), 0.0, id="clocks-go-forward"),
        # 23 of the 24 kWh cost 0.25 more than the one at 02:00: 5.75.
        pytest.param(5, 24, {2}, 5.75, id="control-next-day"),
    ],
)
def test_lead_129_a_price_of_an_hour_that_never_was_is_not_missed(
    day: int, hours: int, cheap: set[int], missed: float
) -> None:
    """Nobody could buy in the hour that the clocks skip."""
    plan = Tariff("Night", 0.30, [Window("Cheap", 0.05, 2 * 60, 3 * 60)])
    first = int(datetime(2026, 10, day, tzinfo=SYDNEY).timestamp())
    rows = [
        HourRow(
            ts=first + n * 3600,
            load=1.0,
            grid_in=1.0,
            cost=0.05 if n in cheap else 0.30,
            seconds=3600.0,
        )
        for n in range(hours)
    ]
    gap = cost_gap(rows, plan, lambda ts: datetime.fromtimestamp(ts, SYDNEY))
    assert gap == pytest.approx(missed)
