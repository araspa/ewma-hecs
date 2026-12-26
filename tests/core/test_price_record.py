# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a price forecast said, beside the price that applied."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.price_record import (
    LEADS_H,
    SHOWN_AFTER,
    SLOT_S,
    PriceRecord,
    Side,
    mean_price,
)

START = 1_000_000 * SLOT_S


def run(side: Side, slots: int, actual: float, forecast: float, begin: int = 0) -> int:
    """Forecasts that say one price while another applies."""
    compared = 0
    rows = [(float(START), float(START + 400 * SLOT_S), forecast)]
    for step in range(begin * 60, (begin + slots) * 60):
        compared += side.observe(START + step * 30, actual, rows)
    return compared


def test_the_error_and_which_way_it_leans() -> None:
    side = Side("sensor.test_price")
    run(side, 60, actual=0.20, forecast=0.30)
    hour = side.errors[1]
    assert hour.count == 57  # the first hour ahead had no forecast yet
    assert hour.size.value == pytest.approx(0.10)
    assert hour.lean.value == pytest.approx(0.10)
    assert side.errors[24].count == 11
    low = Side("sensor.test_price")
    run(low, 60, actual=0.30, forecast=0.20)
    assert low.errors[1].size.value == pytest.approx(0.10)
    assert low.errors[1].lean.value == pytest.approx(-0.10)


def test_nothing_is_shown_before_enough_half_hours() -> None:
    record = PriceRecord("sensor.test_price", None)
    run(record.sides["buy"], SHOWN_AFTER + 1, actual=0.2, forecast=0.3)
    assert record.shown("buy", 1) is None
    figures = record.figures()["buy"]["1h"]
    assert figures == {
        "typical_error": None,
        "lean": None,
        "half_hours": SHOWN_AFTER - 2,
    }
    run(record.sides["buy"], 3, actual=0.2, forecast=0.3, begin=SHOWN_AFTER + 1)
    assert record.shown("buy", 1) == pytest.approx(0.1)
    assert record.figures()["buy"]["1h"]["lean"] == pytest.approx(0.1)
    assert "sell" not in record.figures()


def test_an_unknown_price_is_never_compared() -> None:
    side = Side("sensor.test_price")
    rows = [(float(START), float(START + 100 * SLOT_S), 0.3)]
    for step in range(600):
        side.observe(START + step * 30, None, rows)
    assert all(not error.count for error in side.errors.values())


def test_a_half_hour_mostly_unknown_is_left_out() -> None:
    side = Side("sensor.test_price")
    rows = [(float(START), float(START + 100 * SLOT_S), 0.3)]
    for step in range(600):  # ten minutes of every half hour have a price
        side.observe(START + step * 30, 0.2 if step % 60 < 20 else None, rows)
    assert not side.errors[1].count


def test_a_forecast_must_cover_the_whole_half_hour() -> None:
    assert mean_price([(0, 900, 0.1), (900, 1800, 0.3)], 0, 1800) == pytest.approx(0.2)
    assert mean_price([(0, 900, 0.1)], 0, 1800) is None
    assert mean_price([(900, 1800, 0.3)], 0, 1800) is None
    assert mean_price([], 0, 1800) is None


def test_one_spike_does_not_set_the_typical_error() -> None:
    side = Side("sensor.test_price")
    error = side.errors[1]
    for _ in range(20):
        error.add(0.04)
    error.add(-15.0)
    assert error.size.value is not None
    assert error.size.value < 0.05


def test_what_is_waiting_stays_small() -> None:
    side = Side("sensor.test_price")
    run(side, 200, actual=0.2, forecast=0.3)
    assert len(side.pending) <= 49
    assert sum(len(v) for v in side.pending.values()) <= len(LEADS_H) * 49
    side.observe(START - 10 * 86400, 0.2, [])  # the clock was set back
    assert not side.pending


def test_a_restart_keeps_the_record_and_refuses_damage() -> None:
    record = PriceRecord("sensor.test_price", "sensor.test_sell")
    run(record.sides["buy"], 60, actual=0.2, forecast=0.3)
    saved = record.dump()
    again = PriceRecord("sensor.test_price", "sensor.test_sell")
    again.load(saved)
    assert again.dump() == saved
    other = PriceRecord("sensor.another", None)
    other.load(saved)
    assert other.figures() == {}
    for damaged in (
        None,
        [],
        {"buy": 3},
        {"buy": {"source": "sensor.test_price", "errors": [], "pending": {}}},
        {
            "buy": {
                "source": "sensor.test_price",
                "errors": {"1": {"count": 99, "size": {"value": -1}, "lean": None}},
                "pending": [["x", 1, 2], [START, 7, 0.1], [START, 1, "nan"], 5],
                "now": ["x", 1, 2, 3],
            }
        },
    ):
        fresh = PriceRecord("sensor.test_price", "sensor.test_sell")
        fresh.load(damaged)
        assert fresh.figures() == {}
        assert not fresh.sides["buy"].pending


def test_another_added_cost_drops_forecasts_still_waiting() -> None:
    old = Side("sensor.price", 0.0)
    old.pending = {1800: {1: 0.3}}
    new = Side("sensor.price", 0.05)
    new.load(old.dump())
    assert new.pending == {}


def test_a_damaged_running_total_is_dropped() -> None:
    side = Side("sensor.price")
    side.load({"source": "sensor.price", "now": [1800, 1e300, 900.0, 2000.0]})
    assert (side.slot, side.sum, side.seconds) == (0, 0.0, 0.0)
