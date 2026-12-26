# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: charges of a car that HECS only watches, in the money insights."""

from __future__ import annotations

from dataclasses import replace

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.session import Session
from custom_components.hecs.core.tariff import Tariff

from .test_insights import START, find, history, yearly

FIRST = START.timestamp()


def charge(day: int, start: float, end: float, kwh: float, cost: float) -> Session:
    """A finished charge from the grid. The times are hours of that day."""
    midnight = FIRST + day * 86400
    return Session(
        midnight + start * 3600,
        midnight + end * 3600,
        kwh=kwh,
        grid_kwh=kwh,
        cost=cost,
    )


def bought(*hours: int, kwh: float = 7.0) -> list[HourRow]:
    """A week in which the house and the watched car buy power in these hours."""
    return history(7, {hour: {"grid_in": kwh, "load": kwh} for hour in hours})


def week(start: float, end: float, kwh: float, cost: float) -> list[Session]:
    """The same charge on each day, newest first."""
    return [charge(day, start, end, kwh, cost) for day in range(6, -1, -1)]


def test_lead_227_a_charge_from_dear_into_cheap_hours_counts_what_it_paid() -> None:
    """A charge is kept as one total, and its money is counted to the cent."""
    # 14 kWh a day from 05:00 to 07:00: 7 at 0.15 and 7 at 0.30, so 3.15 is paid.
    found = find(bought(5, 6), charges=week(5, 7, 14, 3.15))
    car = found["car_on_dear_power"]
    # Only the 7 kWh at 0.30 were dear: 7 x 0.15 = 1.05 a day. Over the week 49 kWh.
    assert car.yearly == yearly(1.05)
    assert car.detail.startswith("49 kWh of car charging")


def test_lead_227_the_house_keeps_what_the_car_did_not_buy() -> None:
    """At the dearest rate only the charge of the watched car is left out."""
    # From 18:00 to 19:00 the car buys 7 of 9 kWh at 0.50.
    found = find(bought(18, kwh=9), charges=week(18, 19, 7, 3.50))
    assert found["car_on_dear_power"].yearly == yearly(7 * 0.35)
    assert found["peak_share"].yearly == yearly(2 * 0.35)


@pytest.mark.parametrize(
    "charges",
    [
        pytest.param([], id="none"),
        # 7 kWh at 0.15 is the cheapest there is.
        pytest.param(week(2, 3, 7, 1.05), id="in-the-cheapest-hours"),
        pytest.param(
            [replace(c, sun_kwh=7, grid_kwh=0, cost=0) for c in week(11, 12, 7, 0)],
            id="on-sun",
        ),
        # At 1.00 for a kWh the plan was another one. Today's plan cannot judge that.
        pytest.param(week(18, 19, 7, 7.0), id="on-an-earlier-plan"),
        # These are hours that nobody measured, or that are too long ago.
        pytest.param([charge(-3, 18, 19, 7, 3.5)], id="before-the-history"),
        pytest.param([charge(6, 23, 26, 7, 2.1)], id="partly-after-the-history"),
    ],
)
def test_lead_227_control_no_finding_without_dear_power_that_is_known(
    charges: list[Session],
) -> None:
    """Nothing is said of a charge that was cheap or that cannot be priced."""
    found = find(bought(2, 11, kwh=7), charges=charges)
    assert "car_on_dear_power" not in found


def test_lead_227_control_hours_that_hold_the_car_count_once() -> None:
    """In hours of 2.1.10 the watched car is in the rows, so its charge adds nothing."""
    rows = history(7, {18: {"ev": 7, "grid_in": 9, "load": 9}})
    alone = find(rows)
    assert alone["car_on_dear_power"].yearly == yearly(7 * 0.35)
    assert alone["peak_share"].yearly == yearly(2 * 0.35)
    assert find(rows, charges=week(18, 19, 7, 3.50)) == alone


def test_lead_227_live_prices_are_read_from_the_history() -> None:
    """On live prices each hour has its own price, and so has the charge."""
    live = Tariff("Live", base_rate=0.99, export_rate=0.05, live=True)
    rows = bought(18)
    for hour, row in enumerate(rows):
        row.price_in = 0.40 if hour % 24 == 18 else 0.10
        row.price_out = 0.05
    found = find(rows, live, charges=week(18, 19, 7, 2.80))
    # 7 kWh x (0.40 - 0.10) = 2.10 a day.
    assert found["car_on_dear_power"].yearly == yearly(2.10)
