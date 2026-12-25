# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Money: traces of battery power, days without readings, prices of old hours."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.savings import bill, compare_plans
from custom_components.hecs.core.seasons import seasonal_comparison
from custom_components.hecs.core.tariff import Tariff, Window

HOUR = 3600
START = int(datetime(2026, 6, 1, tzinfo=UTC).timestamp())
EVENING = START + 20 * HOUR
# 0.50 up to 20:30 and 0.20 after it, so 0.35 on average from 20:00 to 21:00.
PEAKY = Tariff("Peaky", 0.20, [Window("Peak", 0.50, 15 * 60, 20 * 60 + 30)])
# The same with sun that sells for 0.30 up to 20:30 and 0.10 after it: 0.20.
SUNNY = Tariff(
    "Sunny",
    0.40,
    export_rate=0.10,
    export_windows=[Window("Evening", 0.30, 15 * 60, 20 * 60 + 30)],
)


def clock(ts: int) -> datetime:
    """Local time is UTC here."""
    return datetime.fromtimestamp(ts, UTC)


def evening(live: bool, **flows: float) -> HourRow:
    """The hour from 20:00, with its average prices when they were live."""
    prices = {"price_in": 0.35, "price_out": 0.0} if live else {}
    return HourRow(ts=EVENING, seconds=3600.0, **flows, **prices)


# Of a live hour only the average price is saved, so there the limit is wider: 0.01 kWh
# at a price of up to 1.00.
@pytest.mark.parametrize(("live", "most"), [(False, 0.0051), (True, 0.01)])
@pytest.mark.parametrize(
    "flows",
    [
        # Bought 1.8 kWh before 20:30 and 0.2 kWh after it: 0.90 + 0.04 = 0.94.
        # 0.01 kWh from the battery is worth 0.005 at most.
        {"load": 2.01, "grid_in": 2.0, "batt_out": 0.01, "cost": 0.94},
        # Bought 0.2 kWh before and 1.8 kWh after: 0.10 + 0.36 = 0.46.
        {"load": 2.01, "grid_in": 2.0, "batt_out": 0.01, "cost": 0.46},
        # The battery took 0.01 kWh of the 2 kWh that cost 0.94.
        {"load": 1.99, "grid_in": 2.0, "batt_in": 0.01, "cost": 0.94},
    ],
)
def test_lead_153_a_trace_of_battery_power_saves_next_to_nothing(
    live: bool, most: float, flows: dict[str, float]
) -> None:
    """The battery cannot save or lose more than its own energy is worth."""
    saved = bill([evening(live, **flows)], PEAKY, clock).saved_battery
    assert saved == pytest.approx(0.0, abs=most)


def test_lead_153_a_trace_of_power_beside_sold_sun_saves_next_to_nothing() -> None:
    """Sun that sold well early in the hour is no work of the battery."""
    # Sold 1.8 kWh at 0.30 and 0.2 kWh at 0.10: 0.54 + 0.02 = 0.56. The battery took
    # 0.01 kWh of sun, worth 0.003 at most.
    row = HourRow(
        ts=EVENING, pv=2.01, grid_out=2.0, batt_in=0.01, credit=0.56, seconds=3600.0
    )
    saved = bill([row], SUNNY, clock).saved_battery
    assert saved == pytest.approx(0.0, abs=0.0031)


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.parametrize(
    ("flows", "saved"),
    [
        # A house on 2 kW. The battery ran it up to 20:30 and the grid after that:
        # 1 kWh at 0.20 was paid. Without the battery 1 x 0.50 + 1 x 0.20 = 0.70.
        ({"load": 2.0, "grid_in": 1.0, "batt_out": 1.0, "cost": 0.20}, 0.50),
        # A house on 1 kW: 0.5 x 0.50 + 0.5 x 0.20 = 0.35. After 20:30 the battery
        # took 3 kWh at 0.20 as well: 0.95 was paid.
        ({"load": 1.0, "grid_in": 4.0, "batt_in": 3.0, "cost": 0.95}, -0.60),
        # A house on 2 kW that the battery helped with 0.5 kWh before 20:30:
        # 0.5 x 0.50 + 1 x 0.20 = 0.45 was paid instead of 0.70.
        ({"load": 2.0, "grid_in": 1.5, "batt_out": 0.5, "cost": 0.45}, 0.25),
        # The battery ran the house all hour.
        ({"load": 2.0, "batt_out": 2.0}, 0.70),
    ],
)
def test_lead_153_a_battery_that_worked_in_half_of_the_hour_keeps_its_saving(
    live: bool, flows: dict[str, float], saved: float
) -> None:
    """Control: work timed to the price inside the hour is still paid in full."""
    row = evening(live, **flows)
    assert bill([row], PEAKY, clock).saved_battery == pytest.approx(saved)


@pytest.mark.parametrize(
    ("first", "lost", "charges"),
    [
        # 30 days from noon touch 31 dates. One whole day without hours leaves
        # 696 hours, which is 29 days.
        pytest.param(12, {10}, 29, id="one-day-lost"),
        pytest.param(12, {10, 20}, 28, id="two-days-lost"),
        pytest.param(12, set(), 30, id="control-nothing-lost"),
        pytest.param(0, {10}, 29, id="control-from-midnight"),
    ],
)
def test_lead_154_a_day_without_hours_carries_no_supply_charge(
    first: int, lost: set[int], charges: int
) -> None:
    """A lost day takes its charge along, also when the days begin at noon."""
    rows = [
        HourRow(ts=START + hour * HOUR, seconds=3600.0)
        for hour in range(first, first + 30 * 24)
        if hour // 24 not in lost
    ]
    assert len(rows) == charges * 24
    plan = Tariff("Supply only", 0.0, supply_per_day=1.0)
    assert compare_plans(rows, [plan], clock) == [
        ("Supply only", pytest.approx(float(charges)))
    ]


@pytest.mark.parametrize(
    ("known", "cost"),
    [
        # 24 kWh at the 0.30 of the plan and 1.00 for the day: 7.20 + 1.00.
        pytest.param(False, 8.20, id="unknown-origin"),
        # 24 kWh at the 0.05 that was paid and 1.00 for the day: 1.20 + 1.00.
        pytest.param(True, 2.20, id="control-special-price"),
    ],
)
def test_lead_152_a_price_of_unknown_origin_is_no_special_price(
    known: bool, cost: float
) -> None:
    """Without a saved coverage, a kept price can be a live price of long ago."""
    midnight = int(datetime(2024, 3, 1, tzinfo=UTC).timestamp())
    rows = {
        ts: HourRow(
            ts, seconds=HOUR, grid_in=1.0, cost=0.05, price_in=0.05, price_out=0.05
        )
        for ts in range(midnight, midnight + 24 * HOUR, HOUR)
    }
    own = Tariff("Own", 0.30, supply_per_day=1.0)
    report = seasonal_comparison(
        rows,
        [own],
        datetime(2024, 3, 2, 15, tzinfo=UTC),
        own=own,
        kept_s={},
        covered=rows if known else {},
    )
    assert report["this_month"]["costs"][0]["cost"] == pytest.approx(cost)
