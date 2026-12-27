# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The nightly safety margin, and peak protection in zones between whole hours."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, TOU, House, at


def window(rate: float, start: str, end: str, days: str = "all") -> dict[str, Any]:
    """One price period."""
    return {
        "name": f"{start} at {rate}",
        "rate": rate,
        "start": start,
        "end": end,
        "days": days,
        "months": [],
        "direction": "import",
    }


# One dear block, 25c the rest of the day.
EVENING = {**TOU, "base_rate": 0.25, "windows": [window(0.45, "15:00", "21:00")]}
WORKDAYS = {
    **TOU,
    "base_rate": 0.25,
    "windows": [window(0.45, "15:00", "21:00", "weekdays")],
}

# The level at the end of each hour from 17:00 to 09:00. The dear time ends at 21:00.
EMPTIED_CHEAP = [75, 65, 55, 45, 30, 20, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10]
RAN_OUT = [40, 25, 11, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10]
CLOSE = [60, 40, 25, 15, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10]


async def night(
    house: House, morning: datetime, levels: list[int | None] | None
) -> None:
    """Put one measured night in the history and let the clock reach 09:00.

    None as a level is an hour that nobody measured.
    """
    hub = house.hub
    evening = morning.replace(hour=17, minute=0, second=0) - timedelta(days=1)
    first = int(evening.timestamp())
    for index, level in enumerate(levels or []):
        ts = first + 3600 * index
        if level is not None:
            hub.ledger.rows[ts] = HourRow(ts, load=1.0, seconds=3600, soc=float(level))
    known = [float(level) for level in levels or [] if level is not None]
    hub.lowest_soc = min(known, default=None)
    house.soc = known[-1] if known else 50.0
    await house.jump(morning)
    assert hub.lowest_soc is None  # the night was closed by the hub itself


async def nights(house: House, plan: dict[str, Any], week: list[Any]) -> list[float]:
    """The margin in kWh after each night, on a 10 kWh battery with a 10% reserve."""
    house.freezer.move_to(at("2026-06-10T09:00:10"))
    await house.start({"plan": plan})
    hub = house.hub
    hub.reserve_soc = 10.0
    assert hub.margin.value == 0.5  # the small surplus that is always kept
    seen = []
    for index, levels in enumerate(week):
        morning = at("2026-06-11T09:00:10") + timedelta(days=index)
        await night(house, morning, levels)
        seen.append(round(hub.margin.value, 6))
    return seen


async def test_gapplan_02_emptying_on_cheap_power_is_not_running_out(
    house: House, sky: Any
) -> None:
    """A battery that is used up while power is at its cheapest did not run short."""
    # 45% is left when the dear time ends, 35 points above the reserve of 10%.
    # With nothing learned yet there is also nothing to take back.
    assert await nights(house, EVENING, [EMPTIED_CHEAP] * 7) == [0.5] * 7


async def test_gapplan_02_a_weekend_on_one_low_price_is_not_running_out(
    house: House, sky: Any
) -> None:
    """A weekend at the low price of a plan with dear workdays is cheap as well."""
    # The nights end on Thursday 11, Friday 12, Saturday 13, Sunday 14 and Monday 15.
    week = [EMPTIED_CHEAP, EMPTIED_CHEAP, EMPTIED_CHEAP, RAN_OUT, RAN_OUT]
    assert await nights(house, WORKDAYS, week) == [0.5] * 5


@pytest.mark.parametrize(
    ("plan", "week", "margin"),
    [
        # At the reserve at 20:00, an hour of 45c to go: 7% of 10 kWh each time.
        pytest.param(EVENING, [RAN_OUT, RAN_OUT], [1.2, 1.9], id="ran-out"),
        # 15% at 21:00 is 5 points above the reserve: 3.5% of 10 kWh.
        pytest.param(EVENING, [CLOSE], [0.85], id="close"),
        # On one price all day the lowest level counts whenever it was.
        pytest.param(FLAT, [EMPTIED_CHEAP], [1.2], id="one-price"),
        # A night without readings, then one with only its cheap hours measured.
        pytest.param(
            EVENING,
            [RAN_OUT, None, [None] * 4 + RAN_OUT[4:]],
            [1.2, 1.2, 1.2],
            id="not-measured",
        ),
    ],
)
async def test_gapplan_02_running_out_on_dear_power_still_counts(
    house: House, sky: Any, plan: dict[str, Any], week: list[Any], margin: list[float]
) -> None:
    """A battery at its reserve while power is dear makes HECS more careful."""
    assert await nights(house, plan, week) == pytest.approx(margin)


async def test_gapplan_02_a_margin_that_was_not_needed_comes_down(
    house: House, sky: Any
) -> None:
    """Charge left at the end of the dear time makes an easy night, if it was seen."""
    house.freezer.move_to(at("2026-06-10T09:00:10"))
    await house.start({"plan": EVENING})
    hub = house.hub
    hub.reserve_soc, hub.margin.value = 10.0, 3.5
    # One dear hour of each night was not measured, so nobody knows how low it was.
    unseen = [75, 65, 55, None, *EMPTIED_CHEAP[4:]]
    for index, levels in enumerate([unseen] * 5 + [EMPTIED_CHEAP] * 5):
        morning = at("2026-06-11T09:00:10") + timedelta(days=index)
        await night(house, morning, levels)
        # The fifth easy night in a row takes off 1.2% of 10 kWh.
        assert hub.margin.value == pytest.approx(3.38 if index == 9 else 3.5)


@pytest.mark.parametrize(
    ("zone", "by"),
    [
        ("Australia/Perth", "2026-06-10T15:00"),
        ("Australia/Adelaide", "2026-06-10T15:00"),
        # The last half hour that is cheap to its end finishes at 14:45 there.
        ("Asia/Kathmandu", "2026-06-10T14:45"),
    ],
)
async def test_gapplan_05_peak_protection_works_between_whole_hours(
    house: House, sky: Any, zone: str, by: str
) -> None:
    """The switch does the same for a house in Adelaide or Kathmandu as in Perth."""
    await house.hass.config.async_update(time_zone=zone)
    when = at("2026-06-10T12:00:10")
    house.freezer.move_to(when)
    own = {**TOU, "export_rate": 0, "base_rate": 0.10}
    await house.start({"watch_only": True, "plan": own})
    hub = house.hub
    last = int(when.timestamp()) // 3600 * 3600
    for ts in range(last - 15 * 86400, last, 3600):
        hub.ledger.rows[ts] = HourRow(ts, load=1.0, seconds=3600)
    await house.call("switch.turn_on", house.entity("switch", "protect_peak"))
    await house.tick(2)
    found = house.attributes("sensor", "why")["peak_protection"]
    assert found is not None
    assert found["sample_days"] == 14
    assert found["by"].startswith(by)
    # Six dear hours at 1 kW, and the square root of 90% is lost on the way out.
    assert found["history_kwh"] == pytest.approx(6 / 0.9**0.5, abs=0.01)
    assert not hub.control
    assert not house.sent()
