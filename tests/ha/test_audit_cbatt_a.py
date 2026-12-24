# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: selling on an old battery level, and lost sun in a home without a battery."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest

from custom_components.hecs.coordinator import HecsCoordinator
from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.planner import (
    Job,
    Limits,
    Slot,
    schedule,
    spare_energy,
)

from .common import FRONIUS, MODE, NORMAL, SELLING, TOU, House, at
from .test_loads import PUMP, add_pump, pump, set_mode

# The level as HECS reads it. The house itself keeps the true level in house.soc.
PANEL = "sensor.test_panel_level"
LOWEST = 30
SALE: dict[str, Any] = {
    **TOU,
    "windows": [
        *TOU["windows"],
        {
            "name": "Event",
            "rate": 2.0,
            "start": "17:00",
            "end": "19:00",
            "days": "all",
            "months": [],
            "direction": "export",
        },
    ],
}


def tell_level(house: House, level: float = 80) -> None:
    """The battery level reports, even when the number is the same."""
    house.hass.states.async_set(
        PANEL,
        str(level),
        {"unit_of_measurement": "%", "device_class": "battery"},
        force_update=True,
    )


def modes(house: House) -> list[str]:
    """Every mode sent to the inverter, in order."""
    return [
        data["option"]
        for _, data in house.sent("input_select.select_option")
        if data["entity_id"] in (MODE, [MODE])
    ]


async def watch(house: House, start: str) -> None:
    """A battery at 80% that HECS only watches, with a dear sale from 17:00."""
    house.freezer.move_to(at(start))
    house.soc = 80
    tell_level(house)
    await house.add_inverter()
    await house.start(
        {**FRONIUS, "plan": SALE, "battery_soc": PANEL, "min_soc": LOWEST}
    )


async def allow_selling(house: House) -> None:
    """Turn on control, and selling from the battery."""
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))


async def test_energy_06_no_sale_starts_on_an_old_level(house: House, sky: Any) -> None:
    """A battery level that is over six hours old never starts a sale."""
    sky.peak = 0
    await watch(house, "2026-06-10T10:30:10")
    # The house takes 0.6 kW. The level sensor says nothing more.
    # 6.5 hours at 0.6 kW is 3.9 of the 10 kWh: the true level is then 80 - 39 = 41%.
    house.load = 0.6
    await house.tick(78, seconds=300)
    assert house.freezer().hour == 7  # 17:00 here is 07:00 UTC
    assert house.soc == pytest.approx(41, abs=1)
    assert house.sent() == []
    await allow_selling(house)
    await house.minutes(40)
    assert modes(house) == []
    assert house.sent() == []
    # Six tenths of a kW for 40 minutes is 4%: only the house used the battery.
    assert house.soc == pytest.approx(37, abs=1.5)
    assert house.soc >= LOWEST
    assert "has not reported for hours" in house.state("sensor", "why")
    # The level reports again, up to 19:00: selling is back, and ends in time.
    for _ in range(78):
        tell_level(house, round(house.soc, 1))
        await house.tick(seconds=60)
    assert SELLING in modes(house)
    assert house.soc >= LOWEST - 1  # a minute at 5 kW is 0.8%


async def test_energy_06_a_running_sale_stops_on_an_old_level(
    house: House, sky: Any
) -> None:
    """A sale stops when the battery level gets older than six hours."""
    sky.peak = 0
    # The last report is from 11:10, so it is six hours old at 17:10.
    await watch(house, "2026-06-10T11:10:10")
    house.load = 0.5
    # 5.75 hours at 0.5 kW is 2.9 kWh: the true level is about 51% at 16:55.
    await house.tick(69, seconds=300)
    assert house.soc == pytest.approx(51, abs=1)
    await allow_selling(house)
    await house.minutes(9)
    assert house.mode == SELLING
    # From 17:00 to 17:11 at 5 kW is 0.9 kWh, or 9%.
    await house.minutes(100)
    assert modes(house)[-2:] == [SELLING, NORMAL]
    assert modes(house).count(SELLING) == 1
    assert "has not reported for hours" in house.state("sensor", "why")


async def test_energy_06_a_steady_level_that_reports_still_sells(
    house: House, sky: Any
) -> None:
    """The same number, reported again and again, is not old: the sale goes on."""
    sky.peak = 0
    await watch(house, "2026-06-10T10:30:10")
    house.load = 0.0
    for _ in range(78):
        tell_level(house)
        await house.tick(seconds=300)
    await allow_selling(house)
    for _ in range(20):
        tell_level(house)
        await house.tick()
    assert modes(house) == [SELLING]


def two_hours(limit: float) -> tuple[Any, Any]:
    """A home without a battery: one cheap dark hour, then one hour of sun.

    Midnight: no sun, no use, 0.10 to buy.
    Noon: 3 kWh of sun, 1 kWh of use, 0.30 to buy and 0.05 to sell.
    So 2 kWh is left over at noon.
    """
    first = datetime(2026, 6, 10, tzinfo=UTC)
    slots = [
        Slot(first, 1.0, 0.0, 0.0, 0.10, 0.05),
        Slot(first + timedelta(hours=12), 1.0, 3.0, 1.0, 0.30, 0.05),
    ]
    hub = cast("HecsCoordinator", SimpleNamespace(has_battery=False))
    limits = Limits(export_kw=limit, import_kw=10)
    plan = HecsCoordinator._one_plan(
        hub, slots, 0.0, BatterySpec(0, 0, 0), limits, None, {}
    )
    # A pump of 1 kW that has to run for one hour.
    bookings, _ = schedule(
        [Job("pump", 1.0, 1.0, fixed=True, min_on_s=900)],
        slots,
        spare_energy(plan),
        limits.import_kw,
        [s.grid_in for s in plan.slots],
        [s.lost for s in plan.slots],
    )
    return plan, bookings[0]


def test_planner_05_sun_over_the_limit_is_lost_and_free() -> None:
    """Without a battery, sun above the export limit counts as lost, so it is free."""
    plan, pump_run = two_hours(0.5)
    # At noon 2 kWh is left over: 0.5 is sold and 1.5 is thrown away.
    assert [s.lost for s in plan.slots] == pytest.approx([0.0, 1.5])
    assert [s.grid_out for s in plan.slots] == pytest.approx([0.0, 0.5])
    assert plan.cost == pytest.approx(-0.5 * 0.05)
    # The pump takes 1 of the lost 1.5 kWh. Midnight would cost 0.10.
    assert sorted(pump_run.slots) == [1]
    assert pump_run.cost == pytest.approx(0.0)


def test_planner_05_nothing_is_lost_below_the_limit() -> None:
    """When everything left over can be sold, nothing is lost and the plan is as was."""
    plan, pump_run = two_hours(5.0)
    assert [s.lost for s in plan.slots] == pytest.approx([0.0, 0.0])
    assert [s.grid_out for s in plan.slots] == pytest.approx([0.0, 2.0])
    assert plan.cost == pytest.approx(-2.0 * 0.05)
    # Not selling 1 kWh at noon costs 0.05, less than the 0.10 of midnight.
    assert sorted(pump_run.slots) == [1]
    assert pump_run.cost == pytest.approx(0.05)


@pytest.mark.parametrize("limit", [0, None])
async def test_planner_05_the_pump_waits_for_sun_that_cannot_be_sold(
    house: House, limit: int | None
) -> None:
    """A home that may not sell runs its pump on spare sun, not on bought night power.

    With no limit (the control) the pump also waits: the sun then costs 0.05, the
    price it would sell for, and the night costs 0.08.
    """
    await add_pump(house)
    options: dict[str, Any] = {"has_battery": False, **FRONIUS}
    if limit is not None:
        options["export_limit"] = limit
    await house.add_inverter()
    await house.start(options, [pump(daily_minutes=60)])
    await house.control()
    await set_mode(house, "smart")
    await house.tick(170, seconds=100)  # the whole cheap night, up to about 05:45
    assert house.hass.states.is_state(PUMP, "off")
    assert house.sent() == []  # nothing to the pump, and nothing to an inverter
    start = house.hub.loads["pump"].next_start
    assert start is not None
    assert 8 <= start.astimezone(at("2026-06-10T00:00").tzinfo).hour < 16
