# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A bill is read for its prices, and nothing personal leaves the house."""

from __future__ import annotations

from custom_components.hecs.core.bill import question, rate_lines, read_plan

BILL = """
Mr A Example
12 Sample Street, Anytown 6000
Account number: 123 456 789
Customer reference 9988776655
Invoice 2026-000123   Due date 14 July 2026
Total amount due $182.45
Email: someone@example.com   Phone 08 5550 1234
NMI 80012345678
Your plan: Sunny Saver
Peak 3pm to 9pm every day 55.1200 c/kWh
Super off-peak 9:00 to 15:00 9.0200 cents per kWh
All other times 24.3400 c/kWh
Feed-in credit 2.25 c/kWh
Supply charge 31 days at 110.5 cents per day
Thank you for choosing us
Payment received 01/06/2026 $150.00
"""


def test_only_price_lines_are_kept():
    lines = rate_lines(BILL)
    assert "55.1200" in lines
    assert "9.0200" in lines
    assert "110.5" in lines
    assert "Sunny Saver" not in lines  # no number on the line, so it is not needed
    for private in (
        "Example",
        "Sample Street",
        "123 456 789",
        "9988776655",
        "someone@example.com",
        "5550",
        "80012345678",
        "182.45",
        "150.00",
        "000123",
    ):
        assert private not in lines
    assert question(lines).endswith(lines)


def test_empty_or_useless_text_gives_nothing():
    assert rate_lines("") == ""
    assert rate_lines("Hello\nThank you\nAccount 12345678 peak 55c") == ""
    assert (
        len(rate_lines("\n".join(f"Peak {i} c/kWh" for i in range(500))).splitlines())
        == 60
    )
    assert rate_lines("peak 1 c/kWh " + "x" * 300) == ""


def test_an_answer_becomes_a_plan():
    plan = read_plan(
        {
            "plan_name": "Sunny Saver",
            "base_rate": 0.2434,
            "export_rate": 2.25,
            "supply": 110.5,
            "periods": '[{"name": "Peak", "rate": 55.12, "start": "15:00", '
            '"end": "21:00", "days": "all", "direction": "import"}, '
            '{"name": "Midday", "rate": 0.0902, "start": "9.00", "end": "15:00"}, '
            '{"name": "Broken", "rate": 0.2, "start": "25:00", "end": "26:00"}, '
            '{"name": "Same", "rate": 0.2, "start": "10:00", "end": "10:00"}, '
            '"nonsense"]',
        }
    )
    assert plan is not None
    assert plan["plan_type"] == "tou"
    assert plan["base_rate"] == 0.2434
    assert plan["export_rate"] == 0.0225  # typed in cents, put right
    assert plan["supply"] == 1.105
    assert [w["name"] for w in plan["windows"]] == ["Peak", "Midday"]
    peak, midday = plan["windows"]
    assert peak["rate"] == 0.5512
    assert peak["start"] == "15:00"
    assert midday["start"] == "09:00"
    assert midday["days"] == "all"
    assert midday["direction"] == "import"
    assert midday["months"] == []


def test_money_without_cents_is_left_alone():
    plan = read_plan({"base_rate": 31, "supply": 120, "periods": []}, cents=False)
    assert plan is not None
    assert plan["base_rate"] == 31
    assert plan["supply"] == 120


def _sold(answer: dict, **kw) -> float:
    plan = read_plan({"periods": [], **answer}, **kw)
    assert plan is not None
    return plan["export_rate"]


def test_a_small_export_price_in_cents_is_put_right():
    """An export price of a whole unit or more is cents, so 1.5 means 1.5 cents."""
    assert _sold({"base_rate": 28.5, "export_rate": 1.5}) == 0.015
    assert _sold({"base_rate": 0.285, "export_rate": 1.5}) == 0.015
    assert _sold({"base_rate": 0.30, "export_rate": 0.05}) == 0.05
    assert _sold({"base_rate": 31, "export_rate": 5}, cents=False) == 5
    plan = read_plan(
        {
            "base_rate": 30,
            "periods": [
                {
                    "name": "Sell",
                    "rate": 1.5,
                    "start": "15:00",
                    "end": "21:00",
                    "direction": "export",
                },
            ],
        }
    )
    assert plan is not None
    assert [w["rate"] for w in plan["windows"]] == [0.015]


def test_one_price_all_day():
    plan = read_plan({"base_rate": 0.31, "periods": []})
    assert plan is not None
    assert plan["plan_type"] == "flat"
    assert plan["plan_name"] == "My plan"
    assert plan["windows"] == []
    assert plan["export_rate"] == 0.0


def test_answers_that_are_no_use():
    assert read_plan({}) is None
    assert read_plan({"base_rate": "lots", "periods": "not json"}) is None
    assert read_plan({"base_rate": 0, "periods": []}) is None
    assert read_plan({"base_rate": True}) is None
    assert read_plan({"base_rate": 99999}) is None
    # No base price, but the periods show what power costs.
    plan = read_plan(
        {
            "periods": [
                {"rate": 0.5, "start": "15:00", "end": "21:00"},
                {
                    "rate": 0.2,
                    "start": "21:00",
                    "end": "24:00",
                    "days": "weekends",
                    "direction": "export",
                },
            ]
        }
    )
    assert plan is not None
    assert plan["base_rate"] == 0.5
    assert plan["windows"][1]["end"] == "00:00"
    assert plan["windows"][1]["days"] == "weekends"
    assert plan["windows"][1]["direction"] == "export"


def test_an_address_or_a_phone_beside_a_price_is_dropped():
    for line in (
        "Unit 4, 22 Peak Hill Rd, Anytown 6000",
        "J Example, 12 Sample St: 28.5c/kWh",
        "Supply to 7 Export Avenue 24.3 c/kWh",
        "Anytown WA 6000 peak 55c",
        "Call 1300.555.010 about tariffs 9am to 5pm",
        "Issued to J Example 14.01.2026",
        "Peak rates apply to this property 55c",
    ):
        assert rate_lines(line) == "", line


def test_a_price_word_in_a_rate_line_does_not_drop_it():
    kept = "\n".join(
        (
            "Flat rate 28.5 c/kWh",
            "Unit rate 24.5p per kWh",
            "Peak 14.00 to 20.00",
            "Daily charge $1.10",
            "Off-peak 0.2850 $/kWh",
        )
    )
    assert rate_lines(kept) == kept
