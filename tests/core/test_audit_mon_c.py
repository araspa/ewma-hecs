# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Prices on the nights the clocks change, and what the bill filter lets through."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.bill import rate_lines
from custom_components.hecs.core.planner import CHARGE, Limits, Slot, plan_battery
from custom_components.hecs.core.tariff import Tariff, Window

SYDNEY = ZoneInfo("Australia/Sydney")
ADELAIDE = ZoneInfo("Australia/Adelaide")
STOCKHOLM = ZoneInfo("Europe/Stockholm")

# Two hours or more before each change, in UTC. The clocks change at 16:00 UTC in
# Sydney, 16:30 UTC in Adelaide and 01:00 UTC in Stockholm.
NIGHTS = [
    pytest.param(SYDNEY, datetime(2027, 4, 3, 13, 0, tzinfo=UTC), id="sydney back"),
    pytest.param(SYDNEY, datetime(2027, 10, 2, 13, 0, tzinfo=UTC), id="sydney forward"),
    pytest.param(
        STOCKHOLM, datetime(2027, 10, 30, 22, 0, tzinfo=UTC), id="stockholm back"
    ),
    pytest.param(
        STOCKHOLM, datetime(2027, 3, 27, 22, 0, tzinfo=UTC), id="stockholm forward"
    ),
    pytest.param(STOCKHOLM, datetime(2027, 6, 1, 22, 0, tzinfo=UTC), id="ordinary"),
]


def rows(
    start: datetime, minutes: int, *prices: float
) -> list[tuple[datetime, datetime, float]]:
    """Prices one after another, with their times in UTC as a price feed sends them."""
    step = timedelta(minutes=minutes)
    return [(start + step * n, start + step * (n + 1), p) for n, p in enumerate(prices)]


def early(until: str) -> Tariff:
    """0.10 from midnight to the given time, then 0.40 to 06:00."""
    hour, minute = (int(part) for part in until.split(":"))
    edge = hour * 60 + minute
    return Tariff(
        "Plan", 0.30, [Window("Night", 0.10, 0, edge), Window("Early", 0.40, edge, 360)]
    )


# ------------------------------------------------- platform-02: the average price


@pytest.mark.parametrize("step", [5, 15, 30])
@pytest.mark.parametrize(("zone", "begin"), NIGHTS)
def test_platform_02_equal_live_prices_average_to_that_price(
    zone: ZoneInfo, begin: datetime, step: int
) -> None:
    """When every live price is 0.20, every half hour costs 0.20 and sells for 0.20."""
    flat = rows(begin, step, *[0.20] * (8 * 60 // step))
    tariff = Tariff("Live", 0.30, dynamic_import=flat, dynamic_export=flat)
    half = timedelta(minutes=30)
    for n in range(14):
        start = (begin + half * n).astimezone(zone)
        end = (begin + half * (n + 1)).astimezone(zone)
        assert tariff.import_over(start, end) == pytest.approx(0.20), start
        assert tariff.export_over(start, end) == pytest.approx(0.20), start


@pytest.mark.parametrize(("zone", "begin"), NIGHTS)
def test_platform_02_a_clock_change_alone_never_charges_the_battery(
    zone: ZoneInfo, begin: datetime
) -> None:
    """With one price all night there is nothing to gain from charging off the grid."""
    flat = rows(begin, 15, *[0.20] * 40)
    tariff = Tariff("Live", 0.30, dynamic_import=flat)
    slots = []
    for n in range(14):
        start = (begin + timedelta(minutes=30 * n)).astimezone(zone)
        end = (begin + timedelta(minutes=30 * (n + 1))).astimezone(zone)
        slots.append(Slot(start, 0.5, 0.0, 0.2, tariff.import_over(start, end), 0.05))
    spec = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=0.9)
    plan = plan_battery(slots, 50, spec, Limits())
    assert [s.start.isoformat() for s in plan.slots if s.action == CHARGE] == []


def test_platform_02_a_price_edge_in_the_missing_hour_waits_for_the_change() -> None:
    """Clocks jump from 02:00 to 03:00, so the 02:30 price starts at 03:00."""
    plan = early("02:30")
    # 15:30 to 16:00 UTC is 01:30 up to the jump: all of it at the night price.
    start = datetime(2027, 10, 2, 15, 30, tzinfo=UTC)
    half = timedelta(minutes=30)
    slots = [(start + half * n).astimezone(SYDNEY) for n in range(3)]
    assert [s.hour * 60 + s.minute for s in slots] == [90, 180, 210]
    assert plan.import_over(slots[0], slots[1]) == pytest.approx(0.10)
    assert plan.import_over(slots[1], slots[2]) == pytest.approx(0.40)


def test_platform_02_a_price_edge_in_the_double_hour_counts_both_times() -> None:
    """Clocks go back from 03:00 to 02:00, so 02:15 comes twice, an hour apart."""
    plan = early("02:15")
    # Each time: 15 minutes at 0.10 and 15 at 0.40 make 0.25.
    for hour in (15, 16):
        start = datetime(2027, 4, 3, hour, 0, tzinfo=UTC)
        end = start + timedelta(minutes=30)
        assert (start.astimezone(SYDNEY).hour, start.astimezone(SYDNEY).minute) == (
            2,
            0,
        )
        assert plan.import_over(
            start.astimezone(SYDNEY), end.astimezone(SYDNEY)
        ) == pytest.approx(0.25)


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        # Forward, 01:30 to 02:00 at 0.10, then 03:00 to 03:30 at 0.40: 0.25.
        (datetime(2027, 10, 2, 16, 0, tzinfo=UTC), 0.25),
        # Back, 02:30 to 02:45 at 0.10, to 03:00 at 0.40, then 02:00 to 02:30 at
        # 0.10 again: (15 x 0.10 + 15 x 0.40 + 30 x 0.10) / 60 = 0.175.
        (datetime(2027, 4, 3, 16, 0, tzinfo=UTC), 0.175),
        # An ordinary day, 01:30 to 02:30: 0.10.
        (datetime(2027, 6, 2, 16, 0, tzinfo=UTC), 0.10),
    ],
)
def test_platform_02_an_hour_with_the_clock_change_inside_it(
    day: datetime, expected: float
) -> None:
    """Adelaide's clocks change in the middle of a UTC hour; each minute counts once."""
    end = day + timedelta(hours=1)
    cost = early("02:45").import_over(
        day.astimezone(ADELAIDE), end.astimezone(ADELAIDE)
    )
    assert cost == pytest.approx(expected)


# --------------------------------------------- platform-02: when the price changes


def test_platform_02_the_next_live_price_after_the_clocks_went_back() -> None:
    """In the second 02:00 hour, the next change is not looked up in the first one."""
    begin = datetime(2027, 4, 3, 15, 0, tzinfo=UTC)
    tariff = Tariff("Live", 0.30, dynamic_import=rows(begin, 60, 0.50, 0.20, 0.35))
    now = datetime(2027, 4, 3, 16, 10, tzinfo=UTC).astimezone(SYDNEY)
    assert now.isoformat() == "2027-04-04T02:10:00+10:00"
    assert tariff.import_rate(now) == 0.20
    found = tariff.next_change(now)
    assert found is not None
    assert found.isoformat() == "2027-04-04T03:00:00+10:00"  # 17:00 UTC


def test_platform_02_the_next_price_after_the_missing_hour() -> None:
    """A price that starts in the missing hour starts when the clocks have jumped."""
    now = datetime(2027, 10, 2, 15, 50, tzinfo=UTC).astimezone(SYDNEY)
    assert now.isoformat() == "2027-10-03T01:50:00+10:00"
    found = early("02:30").next_change(now)
    assert found is not None
    assert found.isoformat() == "2027-10-03T03:00:00+11:00"
    # Control: a day earlier 02:30 exists.
    found = early("02:30").next_change(now - timedelta(days=1))
    assert found is not None
    assert found.isoformat() == "2027-10-02T02:30:00+10:00"


# ------------------------------------------------- ai-06 and security-02: the bill


@pytest.mark.parametrize(
    "line",
    [
        # An account, however it is shortened.
        "Acct 1234567 Peak usage 28.5c/kWh",
        "Acc. 1234567 Peak usage 28.5c/kWh",
        "A/C 1234567 Peak usage 28.5c/kWh",
        # A street, not only a Street or a Road.
        "12 Example Circuit $85.10",
        "Supply at 14 Sample Loop 28.5c/kWh",
        "Supply at 9 The Esplanade 28.5c/kWh",
        "Unit 3, 7 Test Mews 24 kWh",
        "5/21 Example Dr 28.5c/kWh",
        "3 Demo Rise $1",
        "3 DEMO RISE $1",
        "18 Sample View 28.5c/kWh",
        # A postcode with its state in small letters.
        "Exampleton wa 6000 $85.10",
        "Exampleton Vic 3000 28.5c/kWh",
        # A date of birth, and the health of the people who live there.
        "Date of birth 01/02/1980 1:30 pm",
        "Medical cooling concession -$27.10",
        "Pension discount -$27.10",
        "Life support at home: yes, 24 kWh",
    ],
)
def test_ai_06_security_02_personal_lines_are_dropped_beside_a_price(line: str) -> None:
    """A line that names an account, a street, a postcode or health is not sent."""
    price = "Peak 3pm to 9pm 41.2 c/kWh"
    assert rate_lines(f"{line}\n{price}") == price


@pytest.mark.parametrize(
    "line",
    [
        "Peak 7am to 9am 41.2 c/kWh",
        "Step 1 first 1000 kWh 28.5 c/kWh",
        "Peak Act 1234 kWh at 28.5 c/kWh",  # an actual reading, not Canberra
        "Peak 1200 $0.2850 $342.00",  # columns with no units
        "From 1 July after the price rise 28.5 c/kWh",
        "New from 1 July price rise 28.5 c/kWh",
        "Tariff 33 economy circuit 17.2 c/kWh",
        "Tariff 31 controlled load circuit 17.2 c/kWh",
        "A/C on its own meter 17.2 c/kWh",  # air conditioning, not an account
        "Controlled load 17.2 c/kWh",
        "Off peak 9pm to 7am 2 way meter 18.1 c/kWh",
        "Supply charge 31 days at 110.5 cents per day",
        "Solar feed-in 5 c/kWh accrued daily",
    ],
)
def test_ai_06_security_02_price_lines_are_still_kept(line: str) -> None:
    """Control: a line that only says what power costs is kept."""
    assert rate_lines(line) == line
