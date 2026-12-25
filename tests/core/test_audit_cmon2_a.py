# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An hour with two prices, checked against sums worked by hand."""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime

import pytest

from custom_components.hecs.core.ledger import HourRow, Ledger, Snapshot
from custom_components.hecs.core.savings import bill
from custom_components.hecs.core.tariff import Tariff, Window

START = int(datetime(2026, 6, 10, 16, tzinfo=UTC).timestamp())
PEAK = Tariff("Peaky", 0.30, [Window("Peak", 0.60, 900, 1260)])

Part = tuple[int, float, bool]  # until this minute, price, price worth keeping


def clock(ts: int) -> datetime:
    return datetime.fromtimestamp(ts, UTC)


def price_at(minute: int, parts: Iterable[Part]) -> tuple[float, bool]:
    """The price of this minute and whether HECS keeps it with the hour."""
    return next((price, kept) for until, price, kept in parts if minute < until)


def measured(
    *parts: Part, pv: float = 0.0, live: bool = False, restart: int | None = None
) -> HourRow:
    """An hour of 2 kW, read minute by minute; HECS may restart in the middle."""
    ledger = Ledger()
    for minute in range(61):
        price, kept = price_at(min(minute, 59), parts)
        ledger.add(
            Snapshot(
                ts=START + minute * 60,
                pv=pv,
                load=2.0,
                grid_in=2.0 - pv,
                grid_out=0.0,
                price_in=price,
                keep_price=kept,
                live_price=live and kept,
            )
        )
        if minute == restart:
            saved = json.dumps([ledger.dump(), ledger.dump_kept()])
            # The first reading after the restart is of the same minute.
            last, ledger = ledger.last, Ledger()
            ledger.load(*json.loads(saved))
            ledger.last = last
    return ledger.rows[START]


# 2 kW is 1 kWh in each half hour. The money is worked out per part of the hour.
@pytest.mark.parametrize(
    ("parts", "cost"),
    [
        # Control: the event was known when the hour began. 1 x 0.60 + 1 x 0.
        pytest.param([(30, 0.60, True), (60, 0.0, True)], 0.60, id="control-known"),
        # The same event, set at 16:30.
        pytest.param([(30, 0.60, False), (60, 0.0, True)], 0.60, id="set-late"),
        # A free hour, cancelled at 16:30.
        pytest.param([(30, 0.0, True), (60, 0.60, False)], 0.60, id="cancelled"),
        # 1 x 0.30 + 0.5 x 0.60, then a free quarter: the plan itself had two prices.
        pytest.param(
            [(30, 0.30, False), (45, 0.60, False), (60, 0.0, True)],
            0.60,
            id="a-step-and-an-event",
        ),
    ],
)
def test_lead_99_an_event_set_in_the_hour_saves_nothing(
    parts: list[Part], cost: float
) -> None:
    """A house without solar or battery saves nothing, whatever each part cost."""
    row = measured(*parts)
    result = bill([row], PEAK, clock)
    assert result.actual == pytest.approx(cost)
    assert result.saved_total == pytest.approx(0.0)
    assert result.saved_battery == pytest.approx(0.0)


def test_lead_99_solar_is_worth_the_price_of_each_part() -> None:
    """Sun that ran the house until a free half hour saved what that power cost."""
    row = measured((30, 0.60, False), (60, 0.0, True), pv=2.0)
    # 1 kWh at 0.60 was not bought, and 1 kWh that was free anyway.
    assert bill([row], PEAK, clock).saved_total == pytest.approx(0.60)


@pytest.mark.parametrize("live_first", [False, True])
def test_lead_99_an_hour_with_and_without_a_live_price(live_first: bool) -> None:
    """The fallback price of half an hour is no saving and no loss."""
    fallback, real = 0.30, 0.10
    parts = [(30, fallback, False), (60, real, True)]
    if live_first:
        parts = [(30, real, True), (60, fallback, False)]
    row = measured(*parts, live=True)
    result = bill([row], Tariff("Live", fallback, live=True), clock)
    # 1 x 0.30 + 1 x 0.10.
    assert result.actual == pytest.approx(0.40)
    assert result.saved_total == pytest.approx(0.0)


@pytest.mark.parametrize("restart", [15, 45])
def test_lead_99_holds_when_hecs_restarts_in_that_hour(restart: int) -> None:
    """The first part of the hour keeps its price over a restart."""
    row = measured((30, 0.60, False), (60, 0.0, True), restart=restart)
    result = bill([row], PEAK, clock)
    assert result.actual == pytest.approx(0.60, abs=0.001)
    assert result.saved_total == pytest.approx(0.0, abs=0.001)


def test_lead_99_an_hour_the_plan_can_tell_keeps_no_price() -> None:
    """Control: without an event or a live price the plan itself is asked later."""
    row = measured((60, 0.60, False))
    assert row.price_in is None
    assert row.price_out is None
