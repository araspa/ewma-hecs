# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Demand charges, bills and published plans, checked against sums worked by hand."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.bill import read_plan
from custom_components.hecs.core.cdr import Parsed, to_plan
from custom_components.hecs.core.demand import DemandSpec, DemandTracker
from custom_components.hecs.prices import build_tariff

START = datetime(2026, 6, 10, 16, 0, tzinfo=UTC)
WEEK = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]


def evening() -> DemandTracker:
    """A charge of 0.35 per kW per day on the highest half hour, 16:00 to 21:00."""
    return DemandTracker(DemandSpec(rate=0.35, start=16 * 60, end=21 * 60))


def read(tracker: DemandTracker, seconds: int, kw: float | None) -> None:
    """One reading of the grid meter, this long after the window opens."""
    local = START + timedelta(seconds=seconds)
    tracker.update(local.timestamp(), local, kw)


def half_hour(tracker: DemandTracker, missing: range) -> None:
    """A steady 5 kW, read every 30 seconds, with no reading at some of them."""
    for second in range(0, 1800, 30):
        read(tracker, second, None if second in missing else 5.0)
    read(tracker, 1800, 5.0)


# ---------------------------------------------------------- the demand charge


# money-05: 5 kW all the time is 5 kW on average: 5 x 0.35 x 30 days = 52.50.
@pytest.mark.parametrize("missing", [range(0), range(600, 690), range(600, 780)])
def test_money_05_missing_minutes_are_not_zero_power(missing: range) -> None:
    """Minutes without a reading do not pull the month's highest half hour down."""
    tracker = evening()
    half_hour(tracker, missing)
    assert tracker.peak == pytest.approx(5.0)
    assert tracker.cost(30) == pytest.approx(52.50)


def test_money_05_an_hour_mostly_unread_still_does_not_count() -> None:
    """A half hour with more than a tenth of it unread sets no peak."""
    tracker = evening()
    half_hour(tracker, range(600, 900))
    assert tracker.peak == 0.0


# 15 minutes at 1.5 kW were read, 10 were not, and 5 are left. The aim is 2 kW, so
# the 20 known minutes hold 2 x 20/60 = 0.6667 kWh. 0.375 is used. The 0.2917 left
# over 5 minutes is 3.5 kW. Counting the 10 unread minutes as nothing gives 7.5 kW.
def test_money_05_room_left_does_not_grow_with_unread_minutes() -> None:
    """Time without a reading is not room a car may use."""
    tracker = evening()
    for second in range(0, 900, 30):
        read(tracker, second, 1.5)
    read(tracker, 900, None)
    read(tracker, 1500, 1.5)
    assert tracker.headroom == pytest.approx(3.5)
    # 1.5 kW before and 1.5 kW now is 1.5 kW, not 1.0.
    assert tracker.projected == pytest.approx(1.5)


def test_money_05_room_left_with_every_minute_read() -> None:
    """Control: 25 minutes at 1.5 kW leave (1 - 0.625) / (5/60) = 4.5 kW."""
    tracker = evening()
    for second in range(0, 1530, 30):
        read(tracker, second, 1.5)
    assert tracker.headroom == pytest.approx(4.5)


@pytest.mark.parametrize(("then", "held"), [(None, True), (0.0, False), (5.0, True)])
def test_money_05_the_guard_does_not_let_go_on_an_unknown_reading(
    then: float | None, held: bool
) -> None:
    """A meter that went away is not proof that the house stopped buying."""
    tracker = evening()
    read(tracker, 0, 5.0)
    read(tracker, 30, 5.0)
    assert tracker.guard
    for second in (60, 90, 120):
        read(tracker, second, then)
    assert tracker.guard is held


# On 5 April 2026 the clock on Lord Howe goes back from 02:00 to 01:30, so
# 01:30 to 02:00 happens twice: 14:30 to 15:00 UTC, then 15:00 to 15:30 UTC.
@pytest.mark.parametrize("zone", ["Australia/Lord_Howe", "Australia/Sydney"])
def test_money_15_a_repeated_half_hour_is_two_half_hours(zone: str) -> None:
    """A steady 4 kW has a peak of 4 kW on the night the clocks go back too."""
    tracker = DemandTracker(DemandSpec(rate=0.35, start=0, end=1440))
    begin = datetime(2026, 4, 4, 13, 0, tzinfo=UTC)
    for minute in range(5 * 60):
        now = begin + timedelta(minutes=minute)
        tracker.update(now.timestamp(), now.astimezone(ZoneInfo(zone)), 4.0)
    assert tracker.peak == pytest.approx(4.0)


# Monday 8 June 2026 is made a public holiday here; Monday 15 June is an ordinary one.
@pytest.mark.parametrize(
    ("days", "holiday", "monday"),
    [("weekdays", False, True), ("weekends", True, False), ("all", True, True)],
)
def test_money_14_a_public_holiday_counts_as_a_weekend_day(
    days: str, holiday: bool, monday: bool
) -> None:
    """The demand window follows the same day rule as the prices do."""
    spec = DemandSpec(
        rate=0.35,
        start=16 * 60,
        end=21 * 60,
        days=days,
        is_holiday=lambda day: day == date(2026, 6, 8),
    )
    assert spec.on(datetime(2026, 6, 8, 17, 0)) is holiday
    assert spec.on(datetime(2026, 6, 15, 17, 0)) is monday


# ------------------------------------------------------------ prices on a bill


def on_the_bill(base: float, *periods: dict[str, Any], sold: float = 0) -> Any:
    """What HECS charges and pays once an AI has read these prices."""
    plan = read_plan({"base_rate": base, "export_rate": sold, "periods": list(periods)})
    assert plan is not None
    return build_tariff(plan)


WEEKEND = {"name": "Weekend", "rate": 0.20, "start": "00:00", "days": "weekends"}
PEAK = {"name": "Peak", "rate": 0.55, "start": "15:00", "end": "21:00"}
SATURDAY = datetime(2026, 6, 13, 10, 0, tzinfo=UTC)
MONDAY = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize("end", ["23:59", "24:00", "00:00"])
def test_money_08_a_price_for_the_whole_weekend_is_kept(end: str) -> None:
    """A price from midnight to midnight is a price for the whole day."""
    plan = on_the_bill(0.40, WEEKEND | {"end": end}, PEAK | {"days": "weekdays"})
    assert plan.import_rate(SATURDAY) == 0.20
    assert plan.import_rate(SATURDAY.replace(hour=16)) == 0.20
    assert plan.import_rate(MONDAY) == 0.40
    assert plan.import_rate(MONDAY.replace(hour=16)) == 0.55


def test_money_08_a_price_for_every_hour_does_not_hide_the_timed_ones() -> None:
    """The price for a set time beats a price for all hours, in any order."""
    always = {"name": "Anytime", "rate": 0.30, "start": "00:00", "end": "24:00"}
    sell = {"name": "Solar", "rate": 0.05, "direction": "export"}
    plan = on_the_bill(0.30, always, PEAK, sell | {"start": "00:00", "end": "24:00"})
    assert plan.import_rate(MONDAY) == 0.30
    assert plan.import_rate(MONDAY.replace(hour=16)) == 0.55
    assert plan.export_price(MONDAY) == 0.05


# money-09: 0.45 for one kWh, on a plan that charges 0.30, is 45 cents and not 0.45 cents.
@pytest.mark.parametrize("sold", [0.45, 0.05])
def test_money_09_a_selling_price_above_the_buying_price_is_kept(sold: float) -> None:
    """A selling price given in whole units is not divided by a hundred."""
    evening_only = PEAK | {"rate": sold, "direction": "export"}
    plan = on_the_bill(0.30, evening_only, sold=sold)
    assert plan.export_price(MONDAY.replace(hour=16)) == sold
    assert plan.export_price(MONDAY) == sold


def test_money_09_a_selling_price_that_can_only_be_cents_is_put_right() -> None:
    """Control: nobody pays 7.5 or 1.5 whole units for one kWh, so those are cents."""
    assert on_the_bill(0.30, sold=7.5).export_price(MONDAY) == 0.075
    assert on_the_bill(0.30, sold=1.5).export_price(MONDAY) == 0.015
    assert on_the_bill(28.5, sold=0.9).export_price(MONDAY) == 0.009


# ------------------------------------------------------------- published plans


def published(
    selling: list[dict[str, Any]] | None = None, **prices: Any
) -> dict[str, Any]:
    """A made-up plan in the published shape, 0.20 before GST unless told otherwise."""
    period = {
        "startDate": "01-01",
        "endDate": "12-31",
        "dailySupplyCharge": "1.0",
        "singleRate": {"rates": [{"unitPrice": "0.2"}]},
        **prices,
    }
    contract: dict[str, Any] = {"timeZone": "LOCAL", "tariffPeriod": [period]}
    if selling is not None:
        contract["solarFeedInTariff"] = [
            {"tariffUType": "timeVaryingTariffs", "timeVaryingTariffs": selling}
        ]
    return {"data": {"displayName": "Test plan", "electricityContract": contract}}


def timed(price: str, *spans: tuple[str, str], key: str, kind: str = "") -> Any:
    """One price and the times it is for, every day."""
    times = [{"days": WEEK, "startTime": a, "endTime": b} for a, b in spans]
    return {"type": kind, "rates": [{"unitPrice": price}], key: times}


def parsed(plan: dict[str, Any]) -> Parsed:
    return to_plan(plan, on=date(2026, 6, 15))


def test_money_10_solar_earns_nothing_at_hours_without_a_selling_price() -> None:
    """A selling price for the evening is not a price for the middle of the day."""
    evening_only = [timed("0.10", ("16:00", "20:59"), key="timeVariations")]
    found = parsed(published(evening_only))
    plan = build_tariff(found.options)
    assert plan.export_price(MONDAY.replace(hour=12)) == 0
    assert plan.export_price(MONDAY.replace(hour=18)) == 0.10
    assert found.notes == (
        "This plan gives no selling price for some hours; HECS uses 0 then.",
    )


def test_money_10_two_selling_prices_with_a_gap_are_both_kept() -> None:
    """Each published price stays at its own hours and the gap earns nothing."""
    two = [
        timed("0.10", ("16:00", "20:59"), key="timeVariations"),
        timed("0.03", ("09:00", "15:59"), key="timeVariations"),
    ]
    plan = build_tariff(parsed(published(two)).options)
    paid = [plan.export_price(MONDAY.replace(hour=h)) for h in (8, 9, 15, 16, 20, 21)]
    assert paid == [0, 0.03, 0.03, 0.10, 0.10, 0]


def test_money_10_selling_prices_for_the_whole_day_need_no_note() -> None:
    """Control: two prices that fill the day between them leave nothing to assume."""
    two = [
        timed("0.10", ("16:00", "20:44"), key="timeVariations"),
        timed("0.03", ("20:45", "15:59"), key="timeVariations"),
    ]
    found = parsed(published(two))
    assert found.notes == ()
    plan = build_tariff(found.options)
    paid = [plan.export_price(MONDAY.replace(hour=h)) for h in (8, 16, 20, 21)]
    assert paid == [0.03, 0.10, 0.10, 0.03]


@pytest.mark.parametrize(("until", "gap"), [("06:59", False), ("05:59", True)])
def test_money_10_hours_without_a_buying_price_are_named(until: str, gap: bool) -> None:
    """HECS says so when it had to pick a price for hours the plan leaves out."""
    prices = [
        timed("0.40", ("07:00", "21:59"), key="timeOfUse", kind="PEAK"),
        timed("0.10", ("22:00", until), key="timeOfUse", kind="OFF_PEAK"),
    ]
    found = parsed(published(rateBlockUType="timeOfUseRates", timeOfUseRates=prices))
    note = (
        "This plan gives no buying price for some hours; HECS uses 0.11 per kWh then."
    )
    assert found.notes == ((note,) if gap else ())


# money-12: 9.00 and 0.30 before the 10 % GST are 9.90 and 0.33.
@pytest.mark.parametrize(
    ("charges", "said"),
    [
        ([("9.00", "MONTH")], "a demand charge of 9.9 per kW a month"),
        ([("9.00", "P1M")], "a demand charge of 9.9 per kW a month"),
        ([("0.30", "DAY")], "a demand charge of 0.33 per kW a day"),
        ([("0.30", "")], "a demand charge of 0.33 per kW"),
        (
            [("0.30", "DAY"), ("0.10", "DAY"), ("9.00", "MONTH")],
            "demand charges of up to 0.33 per kW a day and 9.9 per kW a month",
        ),
    ],
)
def test_money_12_the_demand_note_gives_the_unit_and_what_to_do(
    charges: list[tuple[str, str]], said: str
) -> None:
    """The note says what the amount is for and where the owner can type it in."""
    listed = [{"amount": a, "chargePeriod": p} for a, p in charges]
    assert parsed(published(demandCharges=listed)).notes == (
        f"This plan has {said} that HECS does not fill in. If it is on your bill, "
        "type it in as a price per kW per day.",
    )
