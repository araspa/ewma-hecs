# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Savings and plan costs, checked against sums worked by hand."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.savings import (
    bill,
    cost_gap,
)
from custom_components.hecs.core.tariff import Tariff, Window

START = int(datetime(2026, 6, 1, tzinfo=UTC).timestamp())


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def bought(hour: int, price: float, kwh: float = 1.0) -> HourRow:
    """An hour in which the house bought all it used at one price."""
    return HourRow(
        ts=START + hour * 3600,
        load=kwh,
        grid_in=kwh,
        cost=kwh * price,
        seconds=3600,
    )


# money-01: 15 days of 1 kW bought at 0.25 cost 360 x 0.25 = 90.00 and save nothing.
@pytest.mark.parametrize("price_now", [0.25, 0.35, 0.20])
def test_money_01_a_new_price_is_no_saving(price_now: float) -> None:
    """Editing the price of a flat plan saves nothing and misses nothing."""
    rows = [bought(h, 0.25) for h in range(15 * 24)]
    plan = Tariff("Flat", price_now)
    result = bill(rows, plan, clock)
    assert result.actual == pytest.approx(90.0)
    assert result.saved_total == pytest.approx(0.0)
    assert result.saved_battery == pytest.approx(0.0)
    assert cost_gap(rows, plan, clock) == pytest.approx(0.0)


# Each day: 18 hours buy 1 kWh at 0.25. 6 sunny hours use 1 kWh and sell 2 at 0.05.
# Without solar the 6 sunny hours cost 6 x 0.25 = 1.50, and nothing is sold for
# 12 x 0.05 = 0.60. Solar saved 2.10 a day, so 21.00 in ten days.
@pytest.mark.parametrize("prices_now", [(0.25, 0.05), (0.35, 0.08), (0.20, 0.0)])
def test_money_01_solar_hours_keep_the_price_of_their_day(
    prices_now: tuple[float, float],
) -> None:
    """An hour that bought nothing is worth the price in force, not the new one."""
    rows = []
    for hour in range(10 * 24):
        if 9 <= hour % 24 < 15:
            rows.append(
                HourRow(
                    ts=START + hour * 3600,
                    pv=3.0,
                    load=1.0,
                    grid_out=2.0,
                    credit=0.10,
                    seconds=3600,
                )
            )
        else:
            rows.append(bought(hour, 0.25))
    plan = Tariff("Flat", prices_now[0], export_rate=prices_now[1])
    result = bill(rows, plan, clock)
    assert result.saved_total == pytest.approx(21.0)
    assert result.saved_battery == pytest.approx(0.0)
    assert cost_gap(rows, plan, clock) == pytest.approx(0.0)


# Each day: 18 hours buy 1 kWh at 0.20, three peak hours buy 1 kWh at 0.50 and the
# battery carries the other three. It saved 3 x 0.50 = 1.50 a day, 15.00 in ten days.
# Paid 3.60 + 1.50 = 5.10 for 21 kWh, against 21 x 0.20 = 4.20: 0.90 a day missed.
@pytest.mark.parametrize("prices_now", [(0.20, 0.50), (0.22, 0.60), (0.15, 0.40)])
def test_money_01_each_price_period_keeps_its_own_old_price(
    prices_now: tuple[float, float],
) -> None:
    """The peak and the rest of the day are each priced as they were."""
    rows = []
    for hour in range(10 * 24):
        clock_hour = hour % 24
        if 18 <= clock_hour < 21:
            rows.append(
                HourRow(
                    ts=START + hour * 3600, load=1.0, batt_out=1.0, seconds=3600, soc=50
                )
            )
        else:
            rows.append(bought(hour, 0.50 if 15 <= clock_hour < 18 else 0.20))
    plan = Tariff("Peaky", prices_now[0], [Window("Peak", prices_now[1], 900, 1260)])
    result = bill(rows, plan, clock)
    assert result.saved_total == pytest.approx(15.0)
    assert result.saved_battery == pytest.approx(15.0)
    assert cost_gap(rows, plan, clock) == pytest.approx(9.0)


def test_money_01_holds_for_hours_measured_and_saved_by_the_ledger() -> None:
    """The same rule for hours that were read minute by minute and stored."""
    ledger = Ledger()
    for minute in range(12 * 60 + 1):
        sunny = 4 * 60 <= minute < 6 * 60
        ledger.add(
            Snapshot(
                ts=START + minute * 60,
                pv=0.4 if sunny else 0.0,
                load=0.4,
                grid_in=0.0 if sunny else 0.4,
                grid_out=0.0,
                price_in=0.25,
            )
        )
    stored = Ledger()
    stored.load(ledger.dump())
    rows = stored.between(START, START + 12 * 3600)
    # Two sunny hours of 0.4 kWh that would have cost 0.25 each kWh: 0.20.
    # The ramps at the edges of the sunny spell are worth well under a cent.
    result = bill(rows, Tariff("Flat", 0.35), clock)
    assert result.saved_total == pytest.approx(0.20, abs=0.003)


def test_money_01_a_free_hour_does_not_make_other_hours_free() -> None:
    """The price of a special hour is its own and says nothing of its neighbours."""
    free = bought(10, 0.0)
    free.price_in = free.price_out = 0.0
    own_sun = HourRow(ts=START + 11 * 3600, pv=1.0, load=1.0, seconds=3600)
    rows = [bought(8, 0.25), free, own_sun]
    # Only the hour on own sun saved anything: 1 kWh x 0.25.
    assert bill(rows, Tariff("Flat", 0.35), clock).saved_total == pytest.approx(0.25)


def test_money_01_a_price_step_inside_the_hour_is_not_a_new_price() -> None:
    """Heavy use in one half of a split hour is no sign that the plan was edited."""
    plan = Tariff("Peaky", 0.20, [Window("Peak", 0.50, 900, 1230)])
    split = bought(20, 0.0, 2.0)
    split.cost = 1.8 * 0.50 + 0.2 * 0.20
    # Priced at the average of the hour, 0.35: 2 x 0.35 - 0.94.
    assert bill([split], plan, clock).saved_total == pytest.approx(-0.24)
