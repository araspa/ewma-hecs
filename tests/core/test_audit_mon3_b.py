# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the names of published prices, and the dates of ready-made plan prices."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from custom_components.hecs.core.cdr import to_plan

ON = date(2026, 12, 20)
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI"]
WEEKENDS = ["SAT", "SUN"]
ALL = WEEKDAYS + WEEKENDS

type Item = tuple[str, str, list[str], str, str]

NIGHT: Item = ("OFF_PEAK", "0.20", ALL, "21:00", "07:00")
WEEKDAY_PEAK: Item = ("PEAK", "0.50", WEEKDAYS, "15:00", "21:00")
WEEKEND_PEAK: Item = ("PEAK", "0.45", WEEKENDS, "15:00", "21:00")
DAY: Item = ("SHOULDER", "0.30", ALL, "07:00", "15:00")


def published(item: Item, times: str) -> dict[str, Any]:
    """One made-up published price with one stretch of time."""
    kind, price, days, start, end = item
    return {
        "type": kind,
        "rates": [{"unitPrice": price}],
        times: [{"days": days, "startTime": start, "endTime": end}],
    }


def bought(*items: Item) -> tuple[float, list[tuple[str, float]]]:
    """The price at all other times, and (name, price) of each buying period."""
    contract = {
        "timeZone": "LOCAL",
        "tariffPeriod": [
            {
                "startDate": "01-01",
                "endDate": "12-31",
                "dailySupplyCharge": "1.0",
                "rateBlockUType": "timeOfUseRates",
                "timeOfUseRates": [published(i, "timeOfUse") for i in items],
            }
        ],
    }
    plan = to_plan({"displayName": "Made up", "electricityContract": contract}, on=ON)
    windows = [(w["name"], w["rate"]) for w in plan.options["windows"]]
    return plan.options["base_rate"], windows


# Buying prices with the 10% GST by hand: 0.20 is 0.22, 0.30 is 0.33, 0.45 is 0.495,
# 0.50 is 0.55 and 0.60 is 0.66.
@pytest.mark.parametrize(
    ("items", "names"),
    [
        # Control: one price of each kind.
        ([NIGHT, WEEKDAY_PEAK, DAY], [("Peak", 0.55), ("Shoulder", 0.33)]),
        (
            [NIGHT, WEEKDAY_PEAK, WEEKEND_PEAK, DAY],
            [("Peak", 0.55), ("Peak", 0.495), ("Shoulder", 0.33)],
        ),
        (
            [NIGHT, WEEKDAY_PEAK, WEEKEND_PEAK],
            [("Peak", 0.55), ("Peak", 0.495)],
        ),
        # Only the kind HECS does not know is named by how dear it is.
        (
            [NIGHT, ("SUPER_PEAK", "0.60", ALL, "17:00", "18:00"), WEEKDAY_PEAK, DAY],
            [("Peak", 0.66), ("Peak", 0.55), ("Shoulder", 0.33)],
        ),
    ],
    ids=["one_of_each", "two_peaks_and_a_shoulder", "two_peaks", "unknown_kind"],
)
def test_gapmoney_04_a_repeated_kind_keeps_the_published_names(
    items: list[Item], names: list[tuple[str, float]]
) -> None:
    """A price the company calls a peak is called a peak, also when there are two."""
    assert bought(*items) == (0.22, names)


def test_gapmoney_04_one_kind_for_every_price_still_goes_by_price() -> None:
    """When the company gives every price the same kind, the kind says nothing.

    A control: this was right before the fix and stays so.
    """
    assert bought(
        ("PEAK", "0.20", ALL, "21:00", "07:00"),
        ("PEAK", "0.50", ALL, "15:00", "21:00"),
        ("PEAK", "0.30", ALL, "07:00", "15:00"),
    ) == (0.22, [("Peak", 0.55), ("Off-peak", 0.33)])


@pytest.mark.parametrize("all_day", [True, False], ids=["day_price", "timed_only"])
def test_gapmoney_04_selling_prices_keep_the_published_names(all_day: bool) -> None:
    """Two peak prices for selling are both called peak. Selling prices have no GST."""
    items: list[Item] = [
        ("PEAK", "0.12", WEEKDAYS, "15:00", "21:00"),
        ("PEAK", "0.10", WEEKENDS, "15:00", "21:00"),
    ]
    if not all_day:
        items.append(("OFF_PEAK", "0.02", ALL, "21:00", "15:00"))
    tariffs: list[dict[str, Any]] = [
        {
            "tariffUType": "timeVaryingTariffs",
            "timeVaryingTariffs": [published(i, "timeVariations") for i in items],
        }
    ]
    if all_day:
        single = {"rates": [{"unitPrice": "0.02"}]}
        tariffs.append({"tariffUType": "singleTariff", "singleTariff": single})
    contract = {"timeZone": "LOCAL", "solarFeedInTariff": tariffs}
    plan = to_plan({"electricityContract": contract}, on=ON)
    assert plan.options["export_rate"] == 0.02
    assert [(w["name"], w["rate"]) for w in plan.options["windows"]] == [
        ("Peak selling price", 0.12),
        ("Peak selling price", 0.10),
    ]
