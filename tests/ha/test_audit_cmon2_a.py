# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The money of today, checked against sums worked by hand."""

from __future__ import annotations

import pytest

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
