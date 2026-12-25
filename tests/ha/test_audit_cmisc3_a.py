# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Three follow-ups: the forecast message, stopped sales and a full day of use."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.hecs.core import forecast_trial
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits, Slot

from .common import BASE, House, at
from .conftest import Sky
from .test_prices import OTHER

NO_SOLAR: dict[str, Any] = {"has_solar": False, "solar_power": [], "arrays": []}
ASK = (
    "Nothing is sent until you say so, so there is no built-in forecast of the sun "
    "or the temperature. Turn on Use the built-in forecast in Configure, under Your "
    "house, or fill in Weather there for the temperature"
)


@pytest.mark.parametrize("home", [NO_SOLAR, {}], ids=["no_solar", "solar"])
async def test_lead_238_a_home_never_asked_is_told_so_and_keeps_being_told(
    house: House, sky: Sky, monkeypatch: pytest.MonkeyPatch, home: dict[str, Any]
) -> None:
    """Health says at once where to answer, and never calls that a late forecast."""
    monkeypatch.delitem(BASE, "open_meteo")  # a home never asked
    await house.start(home)
    assert house.hub.data.problems.get("forecast") == ASK
    for hour in range(2, 9):  # past the six hours of the late forecast message
        await house.jump(at(f"2026-06-10T{hour:02}:10"))
    assert house.hub.data.problems.get("forecast") == ASK
    assert sky.asked == 0


DAY = date(2026, 6, 9)


def sunny_day() -> list[HourRow]:
    """5 kWh of sun at noon at a selling price of -0.10, no use, a full battery."""
    first = int(dt_util.start_of_local_day(DAY).timestamp())
    return [
        HourRow(
            ts=first + hour * 3600,
            pv=5.0 if hour == 12 else 0.0,
            soc=100.0,
            seconds=3600.0,
            price_in=0.30,
            price_out=-0.10 if hour == 12 else 0.0,
        )
        for hour in range(24)
    ]


# Nobody stops the sale: the 5 kWh are paid for at 0.10, which is 0.50.
STOPS = pytest.mark.parametrize(
    ("stops", "cost"), [(True, 0.0), (False, 0.50)], ids=["stopped", "not_stopped"]
)


@STOPS
async def test_lead_239_the_look_back_counts_no_loss_for_stopped_sales(
    house: House, monkeypatch: pytest.MonkeyPatch, stops: bool, cost: float
) -> None:
    """A finished day is judged without a loss for sales that HECS stops."""
    await house.start()
    hub = house.hub
    monkeypatch.setattr(hub.foresight, "selling_stops", lambda _now: stops)
    rows = sunny_day()
    hub.ledger.rows.update({row.ts: row for row in rows})
    await hub._judge(DAY, rows)
    assert hub.hindsight[-1].day == "2026-06-09"
    assert hub.hindsight[-1].simple == pytest.approx(cost)


@STOPS
async def test_lead_239_the_ai_comparison_counts_no_loss_for_stopped_sales(
    house: House, monkeypatch: pytest.MonkeyPatch, stops: bool, cost: float
) -> None:
    """Both simulated days of the AI comparison leave out sales that HECS stops."""
    await house.start()
    hub = house.hub
    monkeypatch.setattr(hub.foresight, "selling_stops", lambda _now: stops)
    rows = sunny_day()
    hub.ledger.rows.update({row.ts: row for row in rows})
    start = dt_util.start_of_local_day(DAY)
    planned = [
        Slot(
            start + timedelta(hours=hour),
            1.0,
            row.pv,
            0.0,
            0.30,
            row.price_out or 0.0,
        )
        for hour, row in enumerate(rows)
    ]
    frozen = forecast_trial.capture(
        planned, start, BatterySpec(10, 5, 5, round_trip=1), Limits(), 100
    )
    assert frozen is not None
    hub.comparison.pending[DAY.isoformat()] = frozen
    pair = {"solar": 5.0, "load": 0.0, "own_solar": 5.0, "own_load": 0.0}
    hub.comparison.record(DAY.isoformat(), pair, 5.0, 0.0)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    point = hub.comparison.results[DAY.isoformat()]
    assert (point["local_cost"], point["ai_cost"]) == pytest.approx((cost, cost))


@pytest.mark.parametrize(
    ("first", "days"),
    [(0, 1), (12, 0)],
    ids=["one_whole_day", "noon_to_noon"],
)
async def test_lead_240_the_compare_action_needs_one_whole_local_day(
    house: House, first: int, days: int
) -> None:
    """The action and the sensor both wait for one whole local day of use."""
    await house.start({}, [OTHER])  # a second plan, to have something to compare
    start = dt_util.start_of_local_day(date(2026, 6, 8)) + timedelta(hours=first)
    for hour in range(24):
        ts = int(start.timestamp()) + hour * 3600
        house.hub.ledger.rows[ts] = HourRow(
            ts=ts, load=1.0, grid_in=1.0, seconds=3600.0
        )
    house.hub.forget_bills()
    await house.tick()
    assert house.attributes("sensor", "cheapest_plan")["days_compared"] == days
    if days:
        answer = await house.call("hecs.compare_plans", days=30)
        assert answer["days"] == days
    else:
        with pytest.raises(ServiceValidationError, match="no full day of history"):
            await house.call("hecs.compare_plans", days=30)
