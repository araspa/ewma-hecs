# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Reading published Australian power plans into HECS plans.

Every plan here is made up. The shapes follow the published energy product data.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from custom_components.hecs.core.cdr import Listed, brands, plans_for, to_plan
from custom_components.hecs.core.tariff import Window, parse_time

ON = date(2026, 12, 20)
WEEKDAYS = ["MON", "TUE", "WED", "THU", "FRI"]
WEEKENDS = ["SAT", "SUN"]
ALL = WEEKDAYS + WEEKENDS


def rates(
    *prices: str, volume: float | None = None, period: str = "P1D"
) -> dict[str, Any]:
    blocks: list[dict[str, Any]] = [
        {"unitPrice": p, "measureUnit": "KWH"} for p in prices
    ]
    if volume is not None:
        blocks[0]["volume"] = volume
    return {"rates": blocks, "period": period}


def tou(
    kind: str, price: str, *spans: tuple[list[str] | None, str, str]
) -> dict[str, Any]:
    times = []
    for days, start, end in spans:
        span: dict[str, Any] = {"startTime": start, "endTime": end}
        if days is not None:
            span["days"] = days
        times.append(span)
    return {"type": kind, **rates(price), "timeOfUse": times}


def single_period(
    price: str = "0.2", supply: str | None = "1.0", **extra: Any
) -> dict[str, Any]:
    period: dict[str, Any] = {
        "startDate": "01-01",
        "endDate": "12-31",
        "rateBlockUType": "singleRate",
        "singleRate": rates(price),
        **extra,
    }
    if supply is not None:
        period["dailySupplyCharge"] = supply
    return period


def tou_period(*items: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "startDate": "01-01",
        "endDate": "12-31",
        "dailySupplyCharge": "1.0",
        "rateBlockUType": "timeOfUseRates",
        "timeOfUseRates": list(items),
        **extra,
    }


def detail(
    *periods: dict[str, Any], wrap: bool = True, **contract: Any
) -> dict[str, Any]:
    plan = {
        "planId": "TEST1@EME",
        "displayName": "Test Saver",
        "electricityContract": {
            "pricingModel": "SINGLE_RATE",
            "timeZone": "LOCAL",
            "tariffPeriod": list(periods),
            **contract,
        },
    }
    return {"data": plan} if wrap else plan


def fit(
    price: str, *, payer: str = "RETAILER", volume: float | None = None, **dates: str
) -> dict[str, Any]:
    return {
        "displayName": "Feed-in",
        "scheme": "CURRENT",
        "payerType": payer,
        "tariffUType": "singleTariff",
        "singleTariff": rates(price, volume=volume),
        **dates,
    }


def timed_fit(*items: tuple[str, str, str, str]) -> dict[str, Any]:
    return {
        "payerType": "RETAILER",
        "tariffUType": "timeVaryingTariffs",
        "timeVaryingTariffs": [
            {
                "type": kind,
                **rates(price),
                "timeVariations": [{"days": ALL, "startTime": start, "endTime": end}],
            }
            for kind, price, start, end in items
        ],
    }


def windows_of(parsed: Any) -> list[dict[str, Any]]:
    return list(parsed.options["windows"])


# ---------------------------------------------------------------- single rate


def test_single_rate_plan_adds_gst_and_rounds() -> None:
    parsed = to_plan(
        detail(single_period("0.2565", "1.2345678")),
        on=ON,
    )
    assert parsed.options == {
        "plan_type": "flat",
        "plan_name": "Test Saver",
        "base_rate": 0.28215,
        "export_rate": 0.0,
        "supply": 1.35802,
        "windows": [],
    }
    assert parsed.notes == ()


def test_plan_without_data_wrapper_and_without_name() -> None:
    plan = detail(single_period(), wrap=False)
    del plan["displayName"]
    parsed = to_plan(plan, on=ON)
    assert parsed.options["plan_name"] == "My plan"
    assert parsed.options["base_rate"] == 0.22


def test_single_rate_without_block_type_is_still_read() -> None:
    period = single_period("0.3")
    del period["rateBlockUType"]
    assert to_plan(detail(period), on=ON).options["base_rate"] == 0.33


def test_stepped_rate_uses_first_block_with_note() -> None:
    period = single_period()
    period["singleRate"] = rates("0.2", "0.25", volume=10)
    parsed = to_plan(detail(period), on=ON)
    assert parsed.options["base_rate"] == 0.22
    assert parsed.notes == (
        "This plan charges more after the first 10 kWh a day; HECS uses the first rate.",
    )


def test_stepped_rate_that_drops_says_less_and_names_the_period() -> None:
    period = single_period()
    period["singleRate"] = rates("0.3", "0.2", volume=4900.5, period="P1Y")
    parsed = to_plan(detail(period), on=ON)
    assert parsed.notes == (
        "This plan charges less after the first 4900.5 kWh a year; HECS uses the first rate.",
    )


def test_steps_at_the_same_price_or_unknown_period_give_no_odd_words() -> None:
    period = single_period()
    period["singleRate"] = rates("0.2", "0.2", volume=10)
    assert to_plan(detail(period), on=ON).notes == ()
    period["singleRate"] = rates("0.2", "0.3", volume=10, period="P2D")
    assert to_plan(detail(period), on=ON).notes == (
        "This plan charges more after the first 10 kWh; HECS uses the first rate.",
    )


def test_unreadable_price_leaves_base_unknown() -> None:
    period = single_period()
    period["singleRate"] = {"rates": [{"unitPrice": "lots"}]}
    parsed = to_plan(detail(period), on=ON)
    assert parsed.options["base_rate"] is None
    assert parsed.notes == (
        "HECS could not read this plan's price per kWh. Type it in by hand.",
    )


def test_empty_rates_and_missing_supply_are_unknown() -> None:
    period = single_period(supply=None)
    period["singleRate"] = {"rates": []}
    parsed = to_plan(detail(period), on=ON)
    assert parsed.options["base_rate"] is None
    assert parsed.options["supply"] is None


def test_banded_supply_uses_first_band() -> None:
    period = single_period(supply=None)
    period["dailySupplyChargeType"] = "BAND"
    period["bandedDailySupplyCharges"] = [
        {"unitPrice": "1.0", "measureUnit": "DAYS", "volume": 30},
        {"unitPrice": "1.5"},
    ]
    parsed = to_plan(detail(period), on=ON)
    assert parsed.options["supply"] == 1.1
    assert parsed.notes == (
        "This plan's daily charge changes with use; HECS uses the first band.",
    )


def test_no_contract_raises_plain_sentence() -> None:
    for plan in ({"data": {"planId": "X"}}, {"electricityContract": {}}, {}):
        with pytest.raises(
            ValueError, match=r"^This plan has no electricity prices\.$"
        ):
            to_plan(plan, on=ON)


def test_no_tariff_period_gives_a_plan_with_a_note() -> None:
    parsed = to_plan(detail(), on=ON)
    assert parsed.options["base_rate"] is None
    assert parsed.options["supply"] is None
    assert "Type it in by hand" in parsed.notes[0]


@pytest.mark.parametrize(
    "junk",
    [
        {"tariffPeriod": "nope"},
        {
            "tariffPeriod": [
                None,
                3,
                {"rateBlockUType": "timeOfUseRates", "timeOfUseRates": [7]},
            ]
        },
        {
            "tariffPeriod": [
                {"rateBlockUType": "timeOfUseRates", "timeOfUseRates": [{"rates": "x"}]}
            ]
        },
        {
            "solarFeedInTariff": [
                None,
                {"tariffUType": "timeVaryingTariffs", "timeVaryingTariffs": [1]},
            ]
        },
        {"controlledLoad": [None, {"singleRate": "x"}], "discounts": "yes"},
        {"controlledLoad": [{"singleRate": {"rates": [{"unitPrice": "?"}, None]}}]},
        {
            "tariffPeriod": [
                {
                    "rateBlockUType": "timeOfUseRates",
                    "timeOfUseRates": [
                        {"type": "PEAK", **rates("0.5"), "timeOfUse": [None, "x"]}
                    ],
                }
            ]
        },
        {"tariffPeriod": [{"demandCharges": [None, {"amount": True}]}]},
    ],
)
def test_garbage_never_raises(junk: dict[str, Any]) -> None:
    plan = {"electricityContract": {"pricingModel": "TIME_OF_USE", **junk}}
    parsed = to_plan(plan, on=ON)
    assert isinstance(parsed.notes, tuple)


# ---------------------------------------------------------------- time of use


def classic_tou() -> dict[str, Any]:
    return tou_period(
        tou("PEAK", "0.4", (WEEKDAYS, "07:00", "08:59"), (WEEKDAYS, "17:00", "19:59")),
        tou(
            "OFF_PEAK",
            "0.2",
            (WEEKDAYS, "22:00", "06:59"),
            (WEEKENDS, "00:00", "23:59"),
        ),
        tou(
            "SHOULDER",
            "0.3",
            (WEEKDAYS, "09:00", "16:59"),
            (WEEKDAYS, "20:00", "21:59"),
        ),
    )


def test_time_of_use_uses_off_peak_as_base_and_others_as_windows() -> None:
    parsed = to_plan(detail(classic_tou(), pricingModel="TIME_OF_USE"), on=ON)
    assert parsed.options["plan_type"] == "tou"
    assert parsed.options["base_rate"] == 0.22
    assert windows_of(parsed) == [
        {
            "name": "Peak",
            "rate": 0.44,
            "start": "07:00",
            "end": "09:00",
            "days": "weekdays",
            "months": [],
            "direction": "import",
        },
        {
            "name": "Peak",
            "rate": 0.44,
            "start": "17:00",
            "end": "20:00",
            "days": "weekdays",
            "months": [],
            "direction": "import",
        },
        {
            "name": "Shoulder",
            "rate": 0.33,
            "start": "09:00",
            "end": "17:00",
            "days": "weekdays",
            "months": [],
            "direction": "import",
        },
        {
            "name": "Shoulder",
            "rate": 0.33,
            "start": "20:00",
            "end": "22:00",
            "days": "weekdays",
            "months": [],
            "direction": "import",
        },
    ]
    assert parsed.notes == ()


def test_windows_load_into_tariff_windows() -> None:
    parsed = to_plan(detail(classic_tou()), on=ON)
    for item in windows_of(parsed):
        window = Window(
            item["name"],
            item["rate"],
            parse_time(item["start"]),
            parse_time(item["end"]),
            item["days"],
        )
        assert window.start != window.end


def test_lowest_rate_is_base_without_off_peak_and_names_follow_price() -> None:
    period = tou_period(
        tou("SHOULDER", "0.35", (ALL, "16:00", "21:00")),
        tou("SHOULDER", "0.25", (ALL, "21:00", "16:00")),
        tou("SHOULDER", "0.30", (WEEKENDS, "10:00", "14:00")),
        tou("SHOULDER", "0.20", (WEEKDAYS, "10:00", "14:00")),
    )
    parsed = to_plan(detail(period), on=ON)
    assert parsed.options["base_rate"] == 0.22
    names = [(w["name"], w["rate"]) for w in windows_of(parsed)]
    assert names == [("Peak", 0.385), ("Off-peak", 0.275), ("Shoulder", 0.33)]


def test_wrapping_window_is_kept_whole_and_midnight_written_as_00_00() -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "07:00", "21:00")),
        tou("PEAK", "0.5", (ALL, "21:00", "06:59")),
    )
    (window,) = windows_of(to_plan(detail(period), on=ON))
    assert (window["start"], window["end"]) == ("21:00", "07:00")


def test_pieces_meeting_at_midnight_are_joined() -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "06:00", "22:00")),
        tou("PEAK", "0.5", (ALL, "22:00", "23:59"), (ALL, "00:00", "05:59")),
    )
    (window,) = windows_of(to_plan(detail(period), on=ON))
    assert (window["start"], window["end"]) == ("22:00", "06:00")


def test_half_hour_ends_and_odd_time_forms() -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "00:00", "23:59")),
        tou(
            "PEAK", "0.5", (WEEKDAYS, "T06:30:00", "0929"), (WEEKENDS, "16:00", "24:00")
        ),
    )
    found = [(w["start"], w["end"]) for w in windows_of(to_plan(detail(period), on=ON))]
    assert found == [("06:30", "09:30"), ("16:00", "00:00")]


def test_missing_times_mean_the_whole_day() -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (WEEKDAYS, "00:00", "23:59")),
        {"type": "PEAK", **rates("0.5"), "timeOfUse": [{"days": WEEKENDS}]},
    )
    (window,) = windows_of(to_plan(detail(period), on=ON))
    assert (window["start"], window["end"], window["days"]) == (
        "00:00",
        "00:00",
        "weekends",
    )


def test_times_with_an_offset_are_read_as_local_with_note() -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "00:00", "23:59")),
        tou("PEAK", "0.5", (ALL, "17:00+10:00", "20:59Z")),
    )
    parsed = to_plan(detail(period), on=ON)
    assert (windows_of(parsed)[0]["start"], windows_of(parsed)[0]["end"]) == (
        "17:00",
        "21:00",
    )
    assert parsed.notes == ("HECS reads this plan's times as local time.",)


@pytest.mark.parametrize("bad", ["7am", "25:00", "07:60", "24:30", "", 700])
def test_unreadable_times_are_left_out_with_note(bad: Any) -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "00:00", "23:59")),
        tou("PEAK", "0.5", (ALL, bad, "20:59"), (WEEKDAYS, "07:00", "08:59")),
    )
    parsed = to_plan(detail(period), on=ON)
    assert len(windows_of(parsed)) == 1
    assert (
        "HECS could not read some times in this plan and left them out." in parsed.notes
    )


def test_a_rate_with_no_times_is_left_out_with_note() -> None:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "00:00", "23:59")),
        {"type": "PEAK", **rates("0.5")},
    )
    parsed = to_plan(detail(period), on=ON)
    assert windows_of(parsed) == []
    assert parsed.options["plan_type"] == "flat"
    assert parsed.notes == (
        "HECS could not read the times of a price in this plan and left it out.",
    )


def test_free_power_window_and_stepped_timed_rate() -> None:
    free = tou("SHOULDER", "0", (ALL, "11:00", "13:59"))
    free["rates"] = [{"unitPrice": "0", "volume": 24}, {"unitPrice": "0.12"}]
    period = tou_period(tou("OFF_PEAK", "0.3", (ALL, "14:00", "10:59")), free)
    parsed = to_plan(detail(period), on=ON)
    (window,) = windows_of(parsed)
    assert (window["name"], window["rate"]) == ("Free power", 0.0)
    assert parsed.notes == (
        "This plan charges for shoulder power more after the first 24 kWh a day; "
        "HECS uses the first rate.",
    )


def test_unknown_kind_is_called_timed_in_notes() -> None:
    item = tou("SUPER_PEAK", "0.6", (ALL, "17:00", "18:00"))
    item["rates"] = [{"unitPrice": "0.6", "volume": 5}, {"unitPrice": "0.7"}]
    period = tou_period(tou("OFF_PEAK", "0.1", (ALL, "18:00", "17:00")), item)
    parsed = to_plan(detail(period), on=ON)
    assert windows_of(parsed)[0]["name"] == "Peak"
    assert parsed.notes[0].startswith("This plan charges for timed power more after")


def test_standard_time_plans_get_a_note() -> None:
    parsed = to_plan(detail(classic_tou(), timeZone="AEST"), on=ON)
    assert parsed.notes == (
        "This plan's times follow standard time all year, so in summer its prices "
        "change an hour later on the clock where clocks go forward.",
    )
    contract_less = detail(classic_tou())
    del contract_less["data"]["electricityContract"]["timeZone"]
    assert len(to_plan(contract_less, on=ON).notes) == 1
    local_period = classic_tou()
    local_period["timeZone"] = "LOCAL"
    assert to_plan(detail(local_period, timeZone="AEST"), on=ON).notes == ()


def test_flat_plans_never_get_the_time_zone_note() -> None:
    assert to_plan(detail(single_period(), timeZone="AEST"), on=ON).notes == ()


# ---------------------------------------------------------------- days


def days_case(days: list[str] | None) -> tuple[str, tuple[str, ...]]:
    period = tou_period(
        tou("OFF_PEAK", "0.1", (ALL, "00:00", "23:59")),
        tou("PEAK", "0.5", (days, "17:00", "20:59")),
    )
    parsed = to_plan(detail(period), on=ON)
    return windows_of(parsed)[0]["days"], parsed.notes


def test_day_names_map_to_window_groups() -> None:
    assert days_case(ALL) == ("all", ())
    assert days_case(["sat", " SUN "]) == ("weekends", ())
    assert days_case([*WEEKENDS, "PUBLIC_HOLIDAYS"]) == ("weekends", ())
    assert days_case(["BUSINESS_DAYS"]) == ("weekdays", ())
    assert days_case([*ALL, "PUBLIC_HOLIDAYS"]) == ("all", ())


def test_weekdays_with_holidays_say_holidays_count_as_weekends() -> None:
    assert days_case([*WEEKDAYS, "PUBLIC_HOLIDAYS"]) == (
        "weekdays",
        (
            "HECS counts public holidays as weekends, so it does not use the peak price on them.",
        ),
    )


def test_odd_days_use_nearest_group_with_note() -> None:
    assert days_case(["MON", "TUE", "WED"]) == (
        "weekdays",
        ("HECS could not match the days of the peak price exactly and uses weekdays.",),
    )
    assert days_case(["SUN"]) == (
        "weekends",
        ("HECS could not match the days of the peak price exactly and uses weekends.",),
    )
    assert days_case(["MON", "TUE", "WED", "THU", "FRI", "SAT"])[0] == "all"


def test_missing_or_holiday_only_days() -> None:
    assert days_case(None) == (
        "all",
        ("Some peak times give no days; HECS uses them every day.",),
    )
    assert days_case(["PUBLIC_HOLIDAYS"]) == (
        "weekends",
        (
            "This plan has a peak price only on public holidays; HECS uses it on weekends.",
        ),
    )


# ---------------------------------------------------------------- seasons


def seasonal() -> dict[str, Any]:
    summer = single_period("0.3", startDate="11-01", endDate="03-31")
    winter = single_period("0.25", startDate="06-01", endDate="08-31")
    autumn = single_period("0.2", startDate="04-01", endDate="05-31")
    spring = single_period("0.22", startDate="09-01", endDate="10-31")
    return detail(summer, winter, autumn, spring)


@pytest.mark.parametrize(
    ("on", "base", "words"),
    [
        (date(2026, 12, 20), 0.33, "from 1 November to 31 March"),
        (date(2027, 1, 5), 0.33, "from 1 November to 31 March"),
        (date(2026, 3, 31), 0.33, "from 1 November to 31 March"),
        (date(2026, 7, 1), 0.275, "from 1 June to 31 August"),
        (date(2026, 4, 1), 0.22, "from 1 April to 31 May"),
        (date(2026, 10, 31), 0.242, "from 1 September to 31 October"),
    ],
)
def test_season_covering_the_day_is_used(on: date, base: float, words: str) -> None:
    parsed = to_plan(seasonal(), on=on)
    assert parsed.options["base_rate"] == base
    assert parsed.notes == (
        f"This plan's prices change with the season; HECS uses the prices {words}.",
    )


def test_no_season_covers_the_day_falls_back_to_first() -> None:
    plan = detail(
        single_period("0.3", startDate="01-01", endDate="01-31"),
        single_period("0.2", startDate="bad", endDate="02-28"),
    )
    parsed = to_plan(plan, on=date(2026, 6, 1))
    assert parsed.options["base_rate"] == 0.33
    assert parsed.notes == (
        "HECS could not tell which dates this plan's prices are for and uses the first set.",
    )


def test_overlapping_seasons_use_first_with_note() -> None:
    plan = detail(
        single_period("0.3"), single_period("0.2", startDate="06-01", endDate="13-40")
    )
    parsed = to_plan(plan, on=date(2026, 6, 15))
    assert parsed.options["base_rate"] == 0.33
    assert parsed.notes == (
        "This plan's prices change with the season; HECS uses the prices from 1 January to 31 December.",
    )
    both = detail(single_period("0.3"), single_period("0.2"))
    assert to_plan(both, on=ON).notes[0] == (
        "This plan lists more than one set of prices for the same dates; HECS uses the first."
    )


def test_unreadable_season_date_is_named_plainly() -> None:
    plan = detail(
        single_period("0.3", startDate="01-01", endDate="12-31"),
        single_period("0.2", startDate="x"),
    )
    assert to_plan(plan, on=ON).notes == (
        "This plan's prices change with the season; HECS uses the prices from 1 January to 31 December.",
    )


# ---------------------------------------------------------------- selling


def test_retailer_feed_in_is_taken_as_published() -> None:
    parsed = to_plan(
        detail(single_period(), solarFeedInTariff=[fit("0.0512345")]), on=ON
    )
    assert parsed.options["export_rate"] == 0.05123
    assert parsed.notes == ()


def test_government_feed_in_is_skipped_with_note() -> None:
    parsed = to_plan(
        detail(
            single_period(),
            solarFeedInTariff=[fit("0.4", payer="GOVERNMENT"), fit("0.03")],
        ),
        on=ON,
    )
    assert parsed.options["export_rate"] == 0.03
    assert parsed.notes == (
        "This plan also lists a government payment for selling power; "
        "HECS uses the retailer's own selling price.",
    )
    only_government = detail(
        single_period(), solarFeedInTariff=[fit("0.4", payer="GOVERNMENT")]
    )
    assert to_plan(only_government, on=ON).options["export_rate"] == 0.0


def test_feed_in_outside_its_dates_is_skipped() -> None:
    plan = detail(
        single_period(),
        solarFeedInTariff=[
            fit("0.1", startDate="2027-01-01"),
            fit("0.2", endDate="2026-06-30"),
            fit("0.05", startDate="2026-10-01T00:00:00Z", endDate="9999-12-31"),
            fit("0.07", startDate="garbage"),
        ],
    )
    parsed = to_plan(plan, on=ON)
    assert parsed.options["export_rate"] == 0.05
    assert parsed.notes == (
        "This plan lists more than one selling price; HECS uses 0.05 per kWh.",
    )


def test_feed_in_step_split_into_two_entries() -> None:
    plan = detail(
        single_period(), solarFeedInTariff=[fit("0.03"), fit("0.08", volume=8)]
    )
    parsed = to_plan(plan, on=ON)
    assert parsed.options["export_rate"] == 0.08
    assert parsed.notes == (
        "This plan pays less after the first 8 kWh a day; HECS uses the first rate.",
    )


def test_feed_in_step_inside_one_entry() -> None:
    entry = fit("0.05")
    entry["singleTariff"] = rates("0.05", "0.07", volume=10)
    parsed = to_plan(detail(single_period(), solarFeedInTariff=[entry]), on=ON)
    assert parsed.options["export_rate"] == 0.05
    assert parsed.notes == (
        "This plan pays more after the first 10 kWh a day; HECS uses the first rate.",
    )


def test_unreadable_feed_in_gives_zero_with_note() -> None:
    entry = fit("x")
    parsed = to_plan(detail(single_period(), solarFeedInTariff=[entry]), on=ON)
    assert parsed.options["export_rate"] == 0.0
    assert parsed.notes == (
        "HECS could not read this plan's selling price and uses 0.",
    )


def test_time_varying_feed_in_widest_rate_is_all_day_and_others_export_windows() -> (
    None
):
    plan = detail(
        single_period(),
        solarFeedInTariff=[
            timed_fit(
                ("PEAK", "0.15", "17:00", "20:59"),
                ("OFF_PEAK", "0.00", "21:00", "16:59"),
            )
        ],
    )
    parsed = to_plan(plan, on=ON)
    assert parsed.options["export_rate"] == 0.0
    assert parsed.options["plan_type"] == "tou"
    assert windows_of(parsed) == [
        {
            "name": "Peak selling price",
            "rate": 0.15,
            "start": "17:00",
            "end": "21:00",
            "days": "all",
            "months": [],
            "direction": "export",
        }
    ]


def test_all_day_feed_in_wins_over_timed_and_zero_timed_is_named() -> None:
    plan = detail(
        single_period(),
        solarFeedInTariff=[fit("0.04"), timed_fit(("OFF_PEAK", "0", "10:00", "14:00"))],
    )
    parsed = to_plan(plan, on=ON)
    assert parsed.options["export_rate"] == 0.04
    assert windows_of(parsed)[0]["name"] == "No selling price"


# ---------------------------------------------------------------- left out


TYPE_IT_IN = (
    " that HECS does not fill in. If it is on your bill, "
    "type it in as a price per kW per day."
)


def test_demand_charge_note_carries_the_price_with_gst() -> None:
    period = single_period(
        demandCharges=[{"amount": "0.2272727", "measureUnit": "KWH"}]
    )
    assert to_plan(detail(period), on=ON).notes == (
        "This plan has a demand charge of 0.25 per kW" + TYPE_IT_IN,
    )


def test_several_or_unpriced_demand_charges() -> None:
    period = single_period(
        demandCharges=[{"amount": "0.1"}, {"amount": "0.3"}, {"amount": "0.1"}]
    )
    assert to_plan(detail(period), on=ON).notes == (
        "This plan has demand charges of up to 0.33 per kW" + TYPE_IT_IN,
    )
    period = single_period(demandCharges=[{"displayName": "Demand"}])
    assert to_plan(detail(period), on=ON).notes == (
        "This plan has a demand charge" + TYPE_IT_IN,
    )


def test_controlled_load_note_carries_prices() -> None:
    loads = [
        {
            "rateBlockUType": "singleRate",
            "singleRate": {"dailySupplyCharge": "0.1", **rates("0.15")},
        },
        {
            "rateBlockUType": "timeOfUseRates",
            "timeOfUseRates": [rates("0.2"), rates("0.15")],
        },
    ]
    assert to_plan(detail(single_period(), controlledLoad=loads), on=ON).notes == (
        "This plan has controlled load prices of 0.165 and 0.22 per kWh that HECS does not count yet.",
    )
    notes = to_plan(detail(single_period(), controlledLoad=loads[:1]), on=ON).notes
    assert notes == (
        "This plan has a controlled load price of 0.165 per kWh that HECS does not count yet.",
    )
    notes = to_plan(
        detail(single_period(), controlledLoad=[{"displayName": "CL1"}]), on=ON
    ).notes
    assert notes == (
        "This plan has a controlled load price that HECS does not count yet.",
    )


def test_other_extras_get_one_note_each() -> None:
    plan = detail(
        single_period(),
        discounts=[{"displayName": "Pay on time"}],
        fees=[{"type": "LATE_PAYMENT"}],
        incentives=[{"displayName": "Gift card"}],
        greenPowerCharges=[{"displayName": "GreenPower"}],
        eligibility=[{"type": "OTHER"}],
    )
    assert to_plan(plan, on=ON).notes == (
        "This plan has discounts that HECS does not count.",
        "This plan has fees that HECS does not count.",
        "This plan has rewards or sign-up offers that HECS does not count.",
        "This plan offers GreenPower at an extra cost that HECS does not count.",
    )


def test_market_and_quota_pricing_notes() -> None:
    assert to_plan(
        detail(single_period(), pricingModel="FLEXIBLE_CONT_LOAD"), on=ON
    ).notes == (
        "This plan's prices follow the market, so these prices are only a guide.",
    )
    assert to_plan(detail(single_period(), pricingModel="QUOTA"), on=ON).notes == (
        "This plan includes a set amount of power for a fixed fee; HECS uses the price per kWh.",
    )


def test_notes_are_plain() -> None:
    plan = detail(
        classic_tou(),
        timeZone="AEST",
        pricingModel="FLEXIBLE",
        discounts=[1],
        fees=[1],
        incentives=[1],
        greenPowerCharges=[1],
        controlledLoad=[{"singleRate": rates("0.1")}],
        solarFeedInTariff=[
            fit("0.1", payer="GOVERNMENT"),
            fit("0.03"),
            fit("0.08", volume=8),
        ],
    )
    for note in to_plan(plan, on=ON).notes:
        assert note.endswith(".")
        assert not any(
            mark in note for mark in ("—", "!", "->", "please", "SOC", " PV")
        )


# ---------------------------------------------------------------- the lists


def listed(plan_id: str, name: str, **extra: Any) -> dict[str, Any]:
    plan: dict[str, Any] = {
        "planId": plan_id,
        "displayName": name,
        "brand": "test-retail",
        "brandName": "Test Retail",
        "type": "MARKET",
        "fuelType": "ELECTRICITY",
        "customerType": "RESIDENTIAL",
        "geography": {
            "distributors": ["Grid Co", " "],
            "includedPostcodes": ["2000", "2001"],
        },
    }
    plan.update(extra)
    return plan


def page(*plans: Any) -> dict[str, Any]:
    return {"data": {"plans": list(plans)}, "meta": {"totalPages": 1}}


def test_plans_for_keeps_matching_plans_sorted_without_duplicates() -> None:
    pages = [
        page(listed("B@EME", "beta"), listed("A@EME", "Alpha")),
        page(listed("B@EME", "beta again"), listed("C@EME", "Alpha")),
    ]
    found = plans_for(pages, " 2000 ")
    assert [p.plan_id for p in found] == ["A@EME", "C@EME", "B@EME"]
    assert found[0] == Listed("A@EME", "Alpha", "Test Retail", "MARKET", ("Grid Co",))


def test_plans_for_filters_fuel_customer_and_postcode() -> None:
    pages = [
        page(
            listed("GAS@EME", "Gas", fuelType="GAS"),
            listed("DUAL@EME", "Dual", fuelType="DUAL"),
            listed("BIZ@EME", "Business", customerType="BUSINESS"),
            listed("FAR@EME", "Far", geography={"includedPostcodes": ["3000"]}),
            listed("ANY@EME", "Anywhere", geography={}),
            listed("NOT@EME", "Not here", geography={"excludedPostcodes": ["2000"]}),
            listed(
                "BOTH@EME",
                "Both",
                geography={
                    "includedPostcodes": ["2000"],
                    "excludedPostcodes": [" 2000"],
                },
            ),
            listed("", "No id"),
            "junk",
            None,
        )
    ]
    assert [p.plan_id for p in plans_for(pages, "2000")] == ["ANY@EME", "DUAL@EME"]
    business = plans_for(pages, "2000", customer="business")
    assert [p.plan_id for p in business] == ["BIZ@EME"]


def test_plans_for_fills_missing_names_and_survives_garbage_pages() -> None:
    plan = listed(
        "X@EME", "", brandName=None, type=None, geography={"distributors": "Grid"}
    )
    found = plans_for([{"data": "x"}, {}, "nope", page(plan)], "2000")  # type: ignore[list-item]
    assert found == [Listed("X@EME", "X@EME", "test-retail", "", ())]


def test_brands_use_product_address_then_regulator_address() -> None:
    summary = {
        "data": [
            {
                "brandName": "Zed Power",
                "productBaseUri": "https://cdr.energymadeeasy.gov.au/zed/",
                "industries": ["energy"],
            },
            {
                "brandName": "alpha energy",
                "publicBaseUri": "https://cdr.energymadeeasy.gov.au/alpha",
            },
            {"brandName": "Own Site", "publicBaseUri": "https://public.example.com.au"},
            {
                "brandName": "Own Product",
                "productBaseUri": "https://plans.example.com.au/",
                "publicBaseUri": "https://x.example",
            },
            {
                "brandName": "Bank",
                "productBaseUri": "https://bank.example",
                "industries": ["banking"],
            },
            {
                "brandName": "Plain",
                "productBaseUri": "http://cdr.energymadeeasy.gov.au/plain",
            },
            {
                "brandName": "",
                "productBaseUri": "https://cdr.energymadeeasy.gov.au/blank",
            },
            {
                "brandName": "Zed Power",
                "productBaseUri": "https://cdr.energymadeeasy.gov.au/other",
            },
            "junk",
        ]
    }
    assert brands(summary) == [
        ("alpha energy", "https://cdr.energymadeeasy.gov.au/alpha"),
        ("Own Product", "https://plans.example.com.au"),
        ("Zed Power", "https://cdr.energymadeeasy.gov.au/zed"),
    ]


def test_brands_of_garbage_is_empty() -> None:
    assert brands({}) == []
    assert brands({"data": "x"}) == []
    assert brands("x") == []  # type: ignore[arg-type]
