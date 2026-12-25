# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The money of today, checked against sums worked by hand."""

from __future__ import annotations

from collections.abc import Iterable

import pytest

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, TOU, House, at

BARE = {"has_battery": False, "has_solar": False}


async def test_lead_99_an_event_set_in_the_hour_saves_nothing(house: House) -> None:
    """A house without solar or battery has nothing to save with."""
    house.battery = 0.0
    house.load = 2.0
    house.freezer.move_to(at("2026-06-10T16:00"))
    await house.start({**BARE, "plan": TOU})
    await house.tick(60)  # to 16:30
    await house.call("hecs.set_event", price=0.0, end="2026-06-10 17:00:00")
    await house.tick(62)  # to 17:01
    row = house.hub.ledger.rows[int(at("2026-06-10T16:00").timestamp())]
    # 1 kWh at the peak price of 0.60, then 1 kWh for nothing.
    assert row.cost == pytest.approx(0.60, abs=0.01)
    house.hub.forget_bills()
    await house.tick()
    # And 90 seconds of 2 kW at 0.60 after the event: 0.03. The supply charge is 1.00.
    today = house.hub.data.today
    assert today is not None
    assert today.actual == pytest.approx(1.63, abs=0.011)
    assert today.saved_total == pytest.approx(0.0, abs=0.001)
    assert house.written() == []


async def test_lead_57_the_cost_of_today_starts_over_at_midnight(house: House) -> None:
    """Just after midnight, the cost of today is not the cost of yesterday."""
    house.battery = 0.0
    house.load = 5.0
    house.freezer.move_to(at("2026-06-10T23:48:00"))
    await house.start({**BARE, "plan": FLAT})
    await house.tick(22)  # to 23:59
    # The supply charge of 1.00, and up to 11 minutes of 5 kW at 0.30: 0.275.
    before = float(house.state("sensor", "cost_today"))
    assert 1.15 < before < 1.28
    await house.tick(4)  # to 00:01
    # The supply charge of the new day, and one minute of 5 kW at 0.30: 0.025.
    assert float(house.state("sensor", "cost_today")) == pytest.approx(1.02, abs=0.011)
    # The month goes on: two supply charges and at least 11 minutes: 0.275.
    assert 2.27 < float(house.state("sensor", "cost_month")) < 2.35
    assert house.written() == []


async def test_lead_57_a_bill_made_at_midnight_itself(house: House) -> None:
    """An update at midnight itself has no reading of the new day. The next one has."""
    house.battery = 0.0
    house.load = 5.0
    house.freezer.move_to(at("2026-06-10T23:58:00"))
    await house.start({**BARE, "plan": FLAT})
    await house.jump(at("2026-06-11T00:00:00"))
    await house.tick()  # to 00:01
    assert float(house.state("sensor", "cost_today")) == pytest.approx(1.02, abs=0.011)


# Each case: the hours measured in full on 2 June, then the hours without readings
# of the day and of the month at 15:00. The month is 24 hours of 1 June longer.
@pytest.mark.parametrize(
    ("hours", "today", "month"),
    [
        pytest.param(range(6, 15), 6.0, 30.0, id="started-at-six"),
        pytest.param(range(10), 5.0, 29.0, id="nothing-since-ten"),
        pytest.param(range(6, 10), 11.0, 35.0, id="both"),
        pytest.param([*range(5), *range(8, 15)], 3.0, 27.0, id="a-gap-between"),
        pytest.param(range(-24, 15), 0.0, 0.0, id="control-all-measured"),
    ],
)
async def test_lead_65_hours_without_readings_count_from_midnight_to_now(
    house: House, hours: Iterable[int], today: float, month: float
) -> None:
    """Time before the first reading and after the last one was not measured either."""
    await house.start({**BARE, "plan": FLAT})
    day = int(at("2026-06-02T00:00").timestamp())
    stamps = [day + hour * 3600 for hour in hours]
    house.hub.ledger.rows = {ts: HourRow(ts=ts, seconds=3600) for ts in stamps}
    data = house.hub.data
    house.hub._money(at("2026-06-02T15:00"), data)
    assert data.today is not None
    assert data.month is not None
    assert data.today.missing_hours == pytest.approx(today)
    assert data.month.missing_hours == pytest.approx(month)


async def test_lead_65_the_sensor_says_how_much_of_today_is_missing(
    house: House,
) -> None:
    """HECS that starts at noon has not measured the twelve hours before it."""
    house.freezer.move_to(at("2026-06-02T12:00"))
    await house.start({**BARE, "plan": FLAT})
    await house.minutes(6)
    assert house.attributes("sensor", "cost_today")["hours_missing"] == 12.0
    assert house.attributes("sensor", "cost_month")["hours_missing"] == 36.0
    assert house.written() == []
