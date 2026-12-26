# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sun that is held back is free to use, and a full day of use is a whole day."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import assist
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.plans import TEMPLATES

from .common import FLAT, House, at
from .test_audit_notify_b import plan
from .test_audit_wa_a import EV, begin

# ------------------------------------------------ lead-228: sun that is held back

# The plan is flat: 0.30 to buy a kWh and 0.05 for a kWh sold. The battery is full
# and the sun makes far more than the house takes.


@pytest.mark.parametrize(
    ("limit", "sold", "price"),
    [
        # Control: no limit, so a kWh more use is a kWh less sold.
        pytest.param(None, True, 0.05, id="control-no-limit"),
        # Nothing may be sold, so a kWh more use takes sun that is thrown away.
        pytest.param(0.0, False, 0.0, id="limit-of-nothing"),
        # 1 kW is sold and the rest thrown away: more use still costs nothing.
        pytest.param(1.0, True, 0.0, id="limit-cuts-a-part"),
    ],
)
async def test_lead_228_sun_held_back_by_the_limit_is_free_to_use(
    house: House, limit: float | None, sold: bool, price: float
) -> None:
    """Sun that the selling limit throws away is priced at nothing, not as bought."""
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv, house.load = 100.0, 3.0, 0.5
    options: dict[str, Any] = {"plan": FLAT, "watch_only": True}
    if limit is not None:
        options["export_limit"] = limit
    await house.start(options)
    await house.minutes(12)
    slots = house.hub.data.plan.slots
    assert any(s.grid_out > 0.05 for s in slots) is sold
    assert any(s.lost > 0.05 for s in slots) is (limit is not None)
    found = assist.cheapest_hours(house.hub, 1.0)
    assert (found["price_then"], found["on_spare_sun"]) == (price, True)


# ------------------------------------------ lead-210: a full day is a whole day


def record(house: House, first: str, end: str, kwh: float) -> None:
    """Every hour from the first moment to the end, with this use in each."""
    for ts in range(int(at(first).timestamp()), int(at(end).timestamp()), 3600):
        house.hub.ledger.rows[ts] = HourRow(
            ts=ts, load=kwh, grid_in=kwh, cost=0.0, seconds=3600
        )


# Middays of 12 kWh. Over four of them the EV Add-On costs about 9.56 and the
# Home Plan about 20.74. One more whole day keeps the EV Add-On far ahead.


@pytest.mark.parametrize(
    ("whole_day", "name", "days"),
    [
        pytest.param(False, "unknown", 0, id="middays-only"),
        # 24 hours of middays and 24 of one day: the costs rest on two days.
        pytest.param(True, EV, 2, id="control-and-one-whole-day"),
    ],
)
async def test_lead_210_middays_alone_name_no_cheapest_plan(
    hass: HomeAssistant, house: House, whole_day: bool, name: str, days: int
) -> None:
    """Hours from the middle of several days do not add up to one full day of use."""
    await begin(hass, house, TEMPLATES["synergy_a1"].options(), "Australia/Perth")
    for day in ("06", "07", "08", "09"):
        record(house, f"2026-06-{day}T09:00", f"2026-06-{day}T15:00", 2.0)
    if whole_day:
        record(house, "2026-06-05T00:00", "2026-06-06T00:00", 0.0)
        record(house, "2026-06-05T09:00", "2026-06-05T15:00", 2.0)
    house.hub.forget_bills()
    await house.tick()
    shown = house.attributes("sensor", "cheapest_plan")
    found = (house.state("sensor", "cheapest_plan"), shown["days_compared"])
    assert found == (name, days)


# 1 kWh in every hour. At 0.20 against the own 0.30, a day of 23 to 25 hours
# saves 2.30 to 2.50. That is above the 1.00 it takes to name another plan.


@pytest.mark.parametrize(
    ("zone", "day", "after", "missing", "name", "days"),
    [
        # The clocks go forward: the whole day has 23 hours.
        ("Australia/Sydney", "2026-10-04", "2026-10-05", 0, "Cheaper", 1),
        # The clocks go back: the whole day has 25 hours, and 24 are not all of it.
        ("Australia/Sydney", "2026-04-05", "2026-04-06", 0, "Cheaper", 1),
        ("Australia/Sydney", "2026-04-05", "2026-04-06", 1, "unknown", 0),
        # A zone half an hour off: the hours of a local day start at half past.
        ("Australia/Adelaide", "2026-06-09", "2026-06-10", 0, "Cheaper", 1),
        ("Australia/Adelaide", "2026-06-09", "2026-06-10", 1, "unknown", 0),
    ],
)
async def test_lead_210_a_full_day_is_every_hour_of_one_local_day(
    hass: HomeAssistant,
    house: House,
    zone: str,
    day: str,
    after: str,
    missing: int,
    name: str,
    days: int,
) -> None:
    """A full day is all the hours of one local day, also when the clocks change."""
    await hass.config.async_update(time_zone=zone)
    house.freezer.move_to(at(f"{after}T02:00:10"))
    await house.start(
        {"has_battery": False, "has_solar": False, "plan": FLAT},
        [plan("p1", "Cheaper", 0.20)],
    )
    # The first hour that starts inside the day, and the midnight that ends it.
    first = at(f"{day}T00:00")
    if zone == "Australia/Adelaide":
        first += timedelta(minutes=30)
    start = first + timedelta(hours=missing)
    record(house, start.isoformat(), f"{after}T00:00", 1.0)
    house.hub.forget_bills()
    await house.tick()
    shown = house.attributes("sensor", "cheapest_plan")
    found = (house.state("sensor", "cheapest_plan"), shown["days_compared"])
    assert found == (name, days)
