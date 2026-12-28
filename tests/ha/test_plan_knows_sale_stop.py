# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A plan that knows when selling stops, and the cost of a peak next month."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    EXPORT,
    Limits,
    Slot,
    plan_battery,
)

from .common import FLAT, FRONIUS, TOU, House, at
from .test_curtail import LIMIT, WATTS

# ------------------------------------- E1: a peak in the next month has its own days

# 0.50 for each kW and day: 15.00 per kW in June (30 days), 15.50 in July (31 days).
MIDNIGHT = {
    "demand_rate": 0.5,
    "demand_start": "00:00",
    "demand_end": "01:00",
    "demand_days": "all",
    "demand_keep_under": 0.0,
}


@pytest.mark.parametrize(
    ("evening", "bought"),
    [
        ("2026-06-30T22:30", 0.0),
        pytest.param("2026-06-29T22:30", 1.0, id="control-same-month"),
    ],
)
async def test_e1_a_peak_next_month_costs_the_days_of_that_month(
    house: House, evening: str, bought: float
) -> None:
    """A new high is paid for every day of the month it falls in, not of this month.

    From midnight to 01:00 the house needs 1 kWh. The grid adds 1 kW to the month's
    high. The battery saves that, for a wear of 15.25. In July the kW costs 15.50, so
    the battery is cheaper by 0.25. In June it costs 15.00, so the grid is.
    """
    when = at(evening)
    house.freezer.move_to(when)
    await house.start({"plan": {**FLAT, **MIDNIGHT}})
    foresight = house.hub.foresight
    first = when + timedelta(minutes=30)
    slots = [
        Slot(first, 1.0, 0.0, 0.0, 0.30, 0.0),
        Slot(first + timedelta(hours=1), 1.0, 0.0, 1.0, 0.30, 0.0),
    ]
    now = when.timestamp()
    limits = foresight.limits(Limits(wear=15.25, allow_grid_charge=False), now)
    spec = BatterySpec(capacity=10, max_charge=5, max_discharge=5, round_trip=1.0)
    plan = plan_battery(foresight.shape(slots, now, limits), 50, spec, limits)
    assert plan.slots[1].grid_in == pytest.approx(bought)


# -------------------------------- haeo-core-i1: selling stops while it costs money


def loss(start: str, end: str) -> dict[str, Any]:
    """Hours in which selling costs 0.10 per kWh."""
    return {
        "name": f"Loss from {start}",
        "rate": -0.10,
        "start": start,
        "end": end,
        "days": "all",
        "months": [],
        "direction": "export",
    }


# Selling costs 0.10 from 10:00 to 12:00 and from 13:00 to 15:00, and pays 0.02 in
# the hour between. The battery wears by 0.05 per kWh.
#   Paid for as metered: a kWh sold at 12:00 earns 0.02 - 0.05 = -0.03 and makes room
#   for sun that would have cost 0.10 after 13:00. That is 0.07 better, so it sells.
#   With selling stopped the sun after 13:00 costs nothing, so the sale loses 0.03.
GAP = {
    **TOU,
    "export_rate": 0.02,
    "windows": [*TOU["windows"], loss("10:00", "12:00"), loss("13:00", "15:00")],
}


async def between_losses(
    hass: HomeAssistant, house: House, *, stops: bool = True, **options: Any
) -> None:
    """Ten in the morning, a full battery that may sell, and sun to spare."""
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv, house.load = 100.0, 3.0, 0.5
    assert await async_setup_component(
        hass,
        "input_number",
        {
            "input_number": {
                "test_export_limit": {"min": 0, "max": 10000, "initial": 5000},
                "test_charge_power": WATTS,
                "test_discharge_power": WATTS,
            }
        },
    )

    def obeys() -> float:
        state = hass.states.get(LIMIT)
        stopped = stops and state is not None and float(state.state) == 0
        return max(house.pv - house.load, 0.0) if stopped else 0.0

    house.extra = obeys
    await house.add_inverter()
    chosen = {"export_control": LIMIT, "curtail": True, "wear": 0.05, **options}
    await house.start({**FRONIUS, "plan": GAP, **chosen})
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))


def sales(house: House) -> list[str]:
    """When the plan sells from the battery before three in the afternoon."""
    slots = house.hub.data.plan.slots
    assert slots
    end = at("2026-06-10T15:00")
    return [f"{s.start:%H:%M}" for s in slots if s.action == EXPORT and s.start < end]


def shown(house: House) -> list[float]:
    """The selling price on the plan's rows from 11:30 to 13:30."""
    first, last = at("2026-06-10T11:30"), at("2026-06-10T13:00")
    return [s.sell for s in house.hub.data.plan.slots if first <= s.start <= last]


async def test_haeo_core_i1_no_battery_sale_to_make_room_for_sun_that_is_not_sold(
    hass: HomeAssistant, house: House
) -> None:
    """While HECS stops selling below zero, the plan does not count that price."""
    await between_losses(hass, house)
    await house.control()
    await house.minutes(12)
    assert house.state("binary_sensor", "selling_stopped") == "on"
    assert sales(house) == []
    # The price that is shown stays what the owner's plan says.
    assert shown(house) == [-0.10, 0.02, 0.02, -0.10]


@pytest.mark.parametrize(
    ("options", "control"),
    [
        pytest.param({"watch_only": True}, False, id="control-watch-only"),
        pytest.param({}, False, id="control-hecs-off"),
        pytest.param({"curtail": False}, True, id="control-option-off"),
        pytest.param({"export_control": None}, True, id="control-no-setting"),
    ],
)
async def test_haeo_core_i1_the_plan_stays_when_nothing_stops_the_sales(
    hass: HomeAssistant, house: House, options: dict[str, Any], control: bool
) -> None:
    """Without a working stop, a price below zero is paid, and the plan counts it."""
    await between_losses(hass, house, **options)
    if control:
        await house.control()
    await house.minutes(12)
    assert sales(house) == ["12:30"]
    assert shown(house) == [-0.10, 0.02, 0.02, -0.10]


async def test_haeo_core_i1_the_plan_stays_after_a_stop_that_failed(
    hass: HomeAssistant, house: House
) -> None:
    """An inverter that keeps selling at a limit of zero is paid the price below zero."""
    await between_losses(hass, house, stops=False)
    await house.control()
    await house.minutes(12)
    assert house.hub.guard.curtail.state == "failed"
    assert sales(house) == ["12:30"]


async def test_haeo_core_i1_the_plan_stays_after_a_change_by_hand(
    hass: HomeAssistant, house: House
) -> None:
    """The owner's own export limit stands, so the price below zero is paid."""
    await between_losses(hass, house)
    await house.control()
    await house.minutes(4)
    await house.call("input_number.set_value", LIMIT, value=3000)
    await house.minutes(12)
    assert house.hub.guard.curtail.blocked
    assert sales(house) == ["12:30"]


# ------------------------------- haeo-core-i5: a sun forecast shorter than the plan

ENDS = "The sun forecast ends at 00:00 on Thursday"


def hourly(first: str, count: int) -> dict[int, float]:
    """A forecast of 1 kWh in every half hour from a local time."""
    start = int(at(first).timestamp())
    return {start + i * 1800: 1.0 for i in range(count)}


async def forecast_of(house: House, tables: dict[str, dict[int, float]]) -> str:
    """Plan again with only these forecasts, and give what the plan says."""
    hub = house.hub
    hub.forecasts.solar = tables
    hub.replan()
    await house.tick()
    assert hub.forecasts.solar.keys() == tables.keys()
    assert hub.data.plan.slots
    return house.state("sensor", "why")


async def test_haeo_core_i5_a_forecast_that_ends_before_the_plan_is_said(
    house: House,
) -> None:
    """Sun hours past the end of the forecast are unknown, so the plan says so."""
    house.freezer.move_to(at("2026-06-10T09:00:10"))
    await house.start()
    # The plan runs to 21:00 on Thursday. The forecast has Wednesday only.
    why = await forecast_of(house, {"roof": hourly("2026-06-10T00:00", 48)})
    assert ENDS in why
    # Nothing is filled in for the hours that nobody forecast.
    midnight = at("2026-06-11T00:00")
    later = [s.pv for s in house.hub.data.plan.slots if s.start >= midnight]
    assert set(later) == {0.0}


async def test_haeo_core_i5_a_plan_without_any_sun_left_is_said(house: House) -> None:
    """A forecast that is nearly over is not used at all, and the plan says so."""
    house.freezer.move_to(at("2026-06-10T09:00:10"))
    await house.start()
    # It ends within six hours, and this new home has no week of its own yet.
    why = await forecast_of(house, {"roof": hourly("2026-06-10T00:00", 28)})
    assert "The plan has no sun forecast" in why


@pytest.mark.parametrize(
    ("now", "parts"),
    [
        # Both days, without the night slots. The sun sets before 18:00.
        (
            "2026-06-10T10:00:10",
            {"roof": [("2026-06-10T06:00", 24), ("2026-06-11T06:00", 24)]},
        ),
        # The last half hour or so of low sun is no reason for a note.
        ("2026-06-10T10:00:10", {"roof": [("2026-06-10T00:00", 82)]}),
        # The plan ends at 05:00 on Thursday, before the sun is up.
        ("2026-06-09T17:00:10", {"roof": [("2026-06-09T00:00", 96)]}),
        # One short forecast beside one that is long enough.
        (
            "2026-06-10T09:00:10",
            {"short": [("2026-06-10T00:00", 48)], "long": [("2026-06-10T00:00", 144)]},
        ),
        # None at all is for the message about a forecast that does not come.
        ("2026-06-10T09:00:10", {}),
    ],
    ids=["nights-left-out", "low-sun", "plan-ends-in-the-dark", "one-is-long", "none"],
)
async def test_haeo_core_i5_no_note_when_no_daylight_is_missing(
    house: House, now: str, parts: dict[str, list[tuple[str, int]]]
) -> None:
    """Only hours with the sun up count, and one long forecast is enough."""
    house.freezer.move_to(at(now))
    await house.start()
    # Made here, as the time zone of the test is not set before it starts.
    tables = {
        name: {ts: kwh for part in days for ts, kwh in hourly(*part).items()}
        for name, days in parts.items()
    }
    why = await forecast_of(house, tables)
    assert "sun forecast" not in why
    # The plan is as long as the comment says, so these hours were looked at.
    hours = sum(s.hours for s in house.hub.data.plan.slots)
    assert hours > 35


async def test_haeo_core_i5_no_note_without_panels(house: House) -> None:
    """A home without panels has no use for a sun forecast."""
    house.freezer.move_to(at("2026-06-10T09:00:10"))
    await house.start({"has_solar": False, "solar_power": [], "arrays": []})
    why = await forecast_of(house, {"roof": hourly("2026-06-10T00:00", 48)})
    assert "sun forecast" not in why


async def test_haeo_core_i5_no_note_around_the_clock_or_after_a_restart(
    hass: HomeAssistant, house: House
) -> None:
    """The ordinary forecast is longer than the plan at every hour of the day."""
    await house.start()
    for hour in (5, 9, 13, 17, 21):
        await house.jump(datetime.fromisoformat(f"2026-06-10T{hour:02d}:05+10:00"))
        assert "sun forecast" not in house.state("sensor", "why")
    assert house.entry is not None
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert house.hub.data.plan.slots
    assert "sun forecast" not in house.state("sensor", "why")
