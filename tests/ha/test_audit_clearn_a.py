# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what counts as house use, and readings that say nothing about now."""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, House, at, part
from .test_car_timer import TIMER
from .test_cars import CAR, Charger
from .test_learning import saved_day

DAY = date(2026, 6, 10)
WATCHED = {"switch": "", "current": ""}


@pytest.fixture
async def charger(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    result = Charger(house)
    house.soc = 100
    await result.add()
    return result


def learned_at_11(house: House) -> float:
    """Teach the day with the measured hour from 11:00 in it. What 11:00 now holds."""
    hub = house.hub
    ts = int(at("2026-06-10T11:00").timestamp())
    # Without the outdoor temperature, so no part of the hour is put down to heat.
    real = [
        replace(r, t_out=None) for r in hub.ledger.between(ts, ts + 3600) if r.complete
    ]
    assert len(real) == 1
    rest: list[HourRow] = [
        r for r in saved_day(DAY, load=1.0, grid_in=1.0) if r.ts != ts
    ]
    hub.learn_day(DAY, sorted(rest + real, key=lambda r: r.ts))
    assert hub.load_model.work[12].value == pytest.approx(1.0)  # the day was learned
    value = hub.load_model.work[11].value
    assert value is not None
    return value


# ----------------------------------------------------- energy-07: a car without a switch


async def charge_from(house: House, charger: Charger, when: str, **data: str) -> None:
    """A car charges at 32 A x 230 V = 7.36 kW next to 1 kW of house use."""
    house.load = 1.0
    charger.stuck_on = True  # started at the car, not by HECS
    house.freezer.move_to(at(when))
    parts = [part("car", "car", "Test car", {**CAR, **data})]
    await house.start({"plan": FLAT}, parts)
    await house.minutes(62)
    assert house.hub.cars["car"].state.home_kw == pytest.approx(7.36)


async def test_energy_07_a_car_hecs_only_watches_stays_in_the_forecast(
    house: House, charger: Charger
) -> None:
    """Charging that HECS cannot plan is part of the use the plan must expect."""
    await charge_from(house, charger, "2026-06-10T10:59:40", **WATCHED)
    # By hand: 1 kW house + 7.36 kW car = 8.36 kWh in the hour. No job books the car.
    assert learned_at_11(house) == pytest.approx(8.36, abs=0.1)
    assert house.hub.data.base_kw == pytest.approx(8.36, abs=0.01)


@pytest.mark.parametrize(
    "data", [{}, {**TIMER, "current": ""}], ids=["switch", "timer"]
)
async def test_energy_07_control_a_car_hecs_books_is_taken_out(
    house: House, charger: Charger, data: dict[str, str]
) -> None:
    """A car with a switch or a timer is booked on its own, so it is not house use."""
    await charge_from(house, charger, "2026-06-10T10:59:40", **data)
    assert learned_at_11(house) == pytest.approx(1.0, abs=0.05)
    assert house.hub.data.base_kw == pytest.approx(1.0, abs=0.01)


async def test_energy_07_a_watched_car_is_not_always_on(
    house: House, charger: Charger
) -> None:
    """A car that charges at night is no fridge: always-on use leaves it out."""
    await charge_from(house, charger, "2026-06-10T00:59:40", **WATCHED)
    # The hour from 01:00 is one of the four that set the always-on figure.
    # It may be left out or read 1 kW, but not the 8.36 kW of house and car.
    first = house.hub.insight.baseload.hours.get(DAY, {}).get(1)
    assert first is None or first == pytest.approx(1.0, abs=0.05)
    charger.stuck_on = False
    await house.minutes(120)
    # 02:00 to 03:00 held the last minutes of the car. 03:00 to 04:00 is clean.
    assert house.hub.insight.baseload.hours[DAY][3] == pytest.approx(1.0, abs=0.01)
