# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Prices and household modes that only the history can tell later."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.loads import DONE, SMART, LoadController, LoadSpec
from custom_components.hecs.core.savings import (
    bill,
    compare_plans,
    cost_gap,
    hour_rates,
)
from custom_components.hecs.core.tariff import Tariff, Window
from custom_components.hecs.core.thermal import Thermal, advise

DAY = datetime(2026, 6, 10, tzinfo=UTC)


def test_hour_prices_use_exact_minutes_for_both_directions():
    plan = Tariff(
        "Clock",
        0.30,
        [Window("Free", 0, 0, 5)],
        export_windows=[Window("Bonus", 0.60, 10, 20)],
    )
    assert hour_rates(plan, DAY) == pytest.approx((0.275, 0.10))


def clock(ts):
    return datetime.fromtimestamp(ts, UTC)


def snap(minute, **kwargs):
    ts = DAY.timestamp() + minute * 60
    base = {
        "pv": 0.0,
        "load": 1.0,
        "grid_in": 1.0,
        "grid_out": 0.0,
        "batt_in": 0.0,
        "batt_out": 0.0,
        "soc": None,
        "ev": 0.0,
        "flex": 0.0,
        "t_out": None,
        "t_in": None,
        "price_in": 0.3,
        "price_out": 0.05,
    }
    return Snapshot(ts=ts, **{**base, **kwargs})


def live_row(hour, price, kwh=1.0):
    return HourRow(
        ts=int(DAY.timestamp()) + hour * 3600,
        load=kwh,
        grid_in=kwh,
        cost=kwh * price,
        seconds=3600,
        price_in=price,
        price_out=0.0,
    )


def test_history_saved_before_the_new_fields_still_loads():
    """15 numbers were saved for each hour before prices were kept."""
    old = [DAY.timestamp(), 1.0, 2.0, 0, 0, 1.0, 0, 0, 0, 0.3, 0, 3600, 0, 20.5, 55]
    ledger = Ledger()
    ledger.load([old, old[:14], [*old, 0, 0, 0, 0]])
    (row,) = ledger.rows.values()
    assert (row.load, row.soc, row.unusual_s, row.price_in) == (2.0, 55, 0.0, None)
    again = Ledger()
    again.load(ledger.dump())
    assert again.rows == ledger.rows


def test_an_hour_remembers_its_average_live_price():
    ledger = Ledger()
    for minute in range(61):
        price = 0.10 if minute < 30 else 0.50
        ledger.add(snap(minute, price_in=price, keep_price=True, usual=minute < 45))
    row = ledger.rows[int(DAY.timestamp())]
    assert row.price_in == pytest.approx(0.30)
    assert row.unusual_s == pytest.approx(900, abs=60)


def test_a_kept_price_is_averaged_over_the_whole_hour():
    """A free-power event starts half way through the hour."""
    ledger = Ledger()
    for minute in range(61):
        if minute < 30:
            ledger.add(snap(minute))
        else:
            price = 0.0 if minute < 45 else 0.2
            ledger.add(snap(minute, price_in=price, keep_price=True))
    row = ledger.rows[int(DAY.timestamp())]
    # 30 minutes at 0.30, 15 for nothing and 15 at 0.20, as the hour was paid.
    assert row.price_in == pytest.approx(0.2)
    assert row.cost == pytest.approx(0.2)


def test_an_hour_on_the_fallback_price_keeps_none():
    ledger = Ledger()
    for minute in range(61):
        ledger.add(snap(minute))
    assert ledger.rows[int(DAY.timestamp())].price_in is None


def test_own_live_plan_is_compared_at_the_prices_really_paid():
    own = Tariff("Live", base_rate=9.0, supply_per_day=1.0, live=True)
    flat = Tariff("Flat", 0.30, supply_per_day=1.0)
    rows = [live_row(h, 0.10 if h < 12 else 0.40) for h in range(24)]
    ranked = compare_plans(rows, [flat, own], clock, own)
    assert ranked == [
        ("Live", pytest.approx(12 * 0.1 + 12 * 0.4 + 1)),
        ("Flat", pytest.approx(24 * 0.3 + 1)),
    ]


def test_a_live_plan_without_its_prices_is_not_compared():
    own = Tariff("Live", base_rate=0.01, live=True)
    other = Tariff("Other live", base_rate=0.01, live=True)
    flat = Tariff("Flat", 0.30)
    rows = [live_row(h, 0.1) for h in range(23)]
    blind = replace(live_row(23, 0.1), price_in=None)
    assert dict(compare_plans([*rows, blind], [own, other, flat], clock, own)) == {
        "Flat": pytest.approx(7.2),
        "Live": None,
        "Other live": None,
    }
    assert compare_plans(rows, [other, flat], clock, own)[-1] == ("Other live", None)


def test_bills_use_the_price_of_the_hour():
    """A live plan's typed price is only a fallback and must not be billed."""
    own = Tariff("Live", base_rate=9.0, live=True)
    rows = [live_row(h, 0.10 if h < 12 else 0.40) for h in range(24)]
    result = bill(rows, own, clock)
    assert result.actual == pytest.approx(6.0)
    assert result.saved_total == pytest.approx(0)
    assert cost_gap(rows, own, clock) == pytest.approx(12 * 0.3)


def test_a_free_hour_counts_in_the_bill():
    plan = Tariff("Flat", 0.30)
    rows = [live_row(0, 0.0), HourRow(ts=int(DAY.timestamp()) + 3600, load=1.0)]
    rows[1].grid_in, rows[1].cost = 1.0, 0.3
    assert bill(rows, plan, clock).saved_total == pytest.approx(0)
    assert cost_gap(rows, plan, clock) == pytest.approx(0.3)


def test_keeping_prices():
    plan = Tariff("TOU", 0.3, [Window("Night", 0.1, 0, 360)])
    assert plan.is_known(DAY)
    assert not plan.keep_price(DAY)
    event = (DAY + timedelta(minutes=15), DAY + timedelta(minutes=30), 0.0)
    plan.events = [event]
    # The whole clock hour is kept, so its average is right.
    assert plan.keep_price(DAY)
    assert plan.keep_price(DAY + timedelta(minutes=45))
    assert not plan.keep_price(DAY + timedelta(minutes=61))
    live = Tariff("Live", 0.3, live=True)
    assert not live.is_known(DAY)
    assert not live.keep_price(DAY)
    live.dynamic_import = [(DAY, DAY + timedelta(minutes=30), 0.2)]
    assert live.keep_price(DAY)
    assert not live.keep_price(DAY + timedelta(minutes=30))


HOT = {
    "cooling": True,
    "comfort": 26.0,
    "pre_target": 22.0,
    "weather": [(40.0, 0.9)] * 16,
    "prices": [0.09] * 3 + [0.55] * 13,
    "ac_kw": 2.5,
    "step_h": 0.5,
}


def test_no_pre_cooling_before_the_house_is_known():
    """With made-up physics a forecast of the rooms means nothing."""
    new = Thermal()
    assert not new.ready
    for surplus in (0, 4):
        advice = advise(new, t_in=24.5, surplus_kw=surplus, **HOT)
        assert advice.action == "idle"
        assert "learning" in advice.reason
    known = Thermal(n=100)
    assert advise(known, t_in=24.5, surplus_kw=4, **HOT).action == "run"


def test_spare_sun_may_cool_a_house_that_is_already_too_hot():
    new = Thermal()
    assert advise(new, t_in=27.0, surplus_kw=4, **HOT).action == "run"
    assert advise(new, t_in=27.0, surplus_kw=0, **HOT).action == "idle"
    # Once running it goes on to the target, not just below the limit.
    assert advise(new, t_in=24.0, surplus_kw=2, running=True, **HOT).action == "run"
    assert advise(new, t_in=21.9, surplus_kw=4, running=True, **HOT).action == "idle"
    cold = {**HOT, "cooling": False, "comfort": 18.0, "pre_target": 21.0}
    assert advise(new, t_in=17.0, surplus_kw=4, **cold).action == "run"
    assert advise(new, t_in=19.0, surplus_kw=4, **cold).action == "idle"


def test_a_finished_load_still_runs_its_shortest_time():
    """A cloud must not switch a compressor off a minute after it started."""
    control = LoadController(LoadSpec("ac", "AC", 2.0, min_on_s=900))
    on = control.decide(SMART, 0, False, 0, booked=True)
    assert on.on is True
    control.observe(30, True)
    soon = control.decide(SMART, 60, True, 0, satisfied=True)
    assert soon.on is None
    later = control.decide(SMART, 901, True, 0, satisfied=True)
    assert (later.on, later.reason) == (False, DONE)
