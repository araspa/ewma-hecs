# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: load meters that are quiet at rest or give no power, and stopped sales.

The invented home uses 0.85 kW at rest. Its heater takes 3.5 kW when it heats.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .common import FLAT, House, at
from .insight_helpers import saved_day
from .test_audit_base4_a import PLUG, dryer, hours_of, restart_ha
from .test_audit_base_a import (
    DAY,
    SWITCHED,
    WATER_METER,
    WATER_SWITCH,
    Use,
    begin,
    minute,
    night,
    until,
    water,
)
from .test_curtail import limits, sunny

AMPS = {"unit_of_measurement": "A", "device_class": "power"}

# --------------------------------------- lead-282: a meter that is quiet at rest


@pytest.mark.parametrize(
    ("rest", "silent"),
    [
        pytest.param(0.0, False, id="control-reports"),
        pytest.param(0.0, True, id="quiet"),
        pytest.param(0.02, True, id="quiet-with-a-small-lamp"),
    ],
)
async def test_lead_282_a_quiet_meter_at_rest_does_not_empty_the_house(
    house: House, rest: float, silent: bool
) -> None:
    """A load that rests takes nothing off, also when its meter reports only changes.

    The switch is on and the water is hot, so the meter said its last word at 01:30.
    By hand: all 0.85 kW is house use. With the 3.5 kW of the form off it is 0.
    """
    rests = Use(WATER_METER, 3.5, 400, 500, rest=rest, silent=silent)
    await begin(house, [rests], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    data = house.hub.data
    assert data.load_kw == pytest.approx(0.85 + rest)
    assert data.base_kw == pytest.approx(0.85)
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    assert house.written() == []


async def test_lead_282_control_a_meter_that_froze_while_the_load_ran(
    house: House,
) -> None:
    """An old reading of a run proves nothing, so the power on the form comes off."""
    runs = water(silent=True)
    await begin(house, [runs], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    runs.kw = 3.6  # and the meter does not follow
    house.hass.states.async_set(WATER_METER, "3400", {"unit_of_measurement": "W"})
    runs.shown = lambda: "3400"  # type: ignore[method-assign]
    await until(house, "02:20")
    # By hand: 0.85 + 3.6 = 4.45 kW less the typed 3.5 kW is 0.95 kW.
    assert house.hub.data.base_kw == pytest.approx(0.95)


async def test_lead_282_control_switching_still_doubts_a_quiet_meter(
    house: House,
) -> None:
    """The power limit of the site counts a quiet load that is on at full power."""
    rests = Use(WATER_METER, 3.5, 400, 500, silent=True)
    await begin(house, [rests], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    load = house.hub.loads["water"]
    assert (load.is_on, load.kw) == (True, 3.5)


# ------------------------------- lead-283: a meter that never gives a power


async def test_lead_283_a_meter_in_amps_is_left_out_for_one_day_only(
    house: House,
) -> None:
    """Each new value in amps is no power, so it does not start the day again.

    By hand: 0.85 + 3.5 = 4.35 kW less the typed 3.5 kW is 0.85 kW.
    """
    await begin(house, [], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    house.extra = lambda: 3.5
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        amps = round(15 + minute() % 5 / 10, 1)
        house.hass.states.async_set(WATER_METER, str(amps), AMPS)

    house.report = report  # type: ignore[method-assign]
    await until(house, "02:05")
    assert house.hub.data.base_kw is None  # control: on the first day nobody knows
    await house.jump(at("2026-06-11T02:07:00"))
    assert house.hub.data.load_kw == pytest.approx(4.35)
    assert house.hub.data.base_kw == pytest.approx(0.85)
    assert house.written() == []


async def test_lead_283_a_restart_does_not_start_the_day_again(house: House) -> None:
    """A restart gives the lost meter a new time of change, which is no news."""
    gone = at(f"{DAY}T02:05")
    runs = water()
    runs.end = 1440
    await begin(house, [runs], [SWITCHED], {WATER_SWITCH: lambda: "on"})
    await until(house, "02:05")
    runs.lost = (0, 1440)
    await until(house, "02:20")
    assert house.hub.data.base_kw is None
    await house.jump(at("2026-06-11T01:40:00"))
    await restart_ha(house, WATER_METER)
    shown = house.hass.states.get(WATER_METER)
    assert shown is not None
    assert shown.last_changed > gone
    await house.jump(at("2026-06-11T01:50:00"))
    assert house.hub.data.base_kw is None  # control: not a day yet
    await house.jump(at("2026-06-11T02:06:00"))
    assert house.hub.data.base_kw == pytest.approx(0.85)


async def test_lead_283_one_lost_load_does_not_hide_the_meter_of_the_next(
    house: House,
) -> None:
    """The day of each meter starts at its own last reading.

    The plug goes at 02:05. The meter of the heater goes a day later, at 02:10.
    """
    gone, later = at(f"{DAY}T02:05"), at("2026-06-11T02:10")
    rests = Use(WATER_METER, 3.5, 1440, 1440)
    await begin(
        house,
        [rests],
        [dryer(0.6), SWITCHED],
        {
            PLUG: lambda: "on" if dt_util.now() < gone else "unavailable",
            WATER_SWITCH: lambda: "on",
        },
    )
    await until(house, "02:20")
    await house.jump(at("2026-06-11T01:58:00"))
    await until(house, "02:01")
    assert dt_util.now() < later
    rests.lost = (130, 1440)
    await until(house, "02:20")
    # Not 0 kW, which the typed 3.5 kW taken off would leave.
    assert house.hub.data.base_kw is None
    assert hours_of(house, "2026-06-11") == {}


# ------------------------------------- lead-248: sales that HECS stops, looked back


@pytest.mark.parametrize(
    ("control", "planned"),
    [
        pytest.param(True, 0.0, id="hecs-stops-the-sale"),
        pytest.param(False, 4.0, id="control-nobody-stops-it"),
    ],
)
async def test_lead_248_the_look_back_pays_for_no_sale_that_hecs_stops(
    hass: HomeAssistant, house: House, control: bool, planned: float
) -> None:
    """The planned days of the look back sell nothing while HECS stops a losing sale.

    By hand: a full battery, no use and 5 kWh of sun at noon at a price of -0.10.
    The real house paid 0.50 on each of 8 days, which is 4.00.
    """
    await sunny(hass, house, {"plan": {**FLAT, "export_rate": -0.10}})
    if control:
        await house.control()
    await house.minutes(5)
    assert limits(house) == ([0.0] if control else [])
    hub = house.hub
    hub.ledger.rows.clear()
    for day in range(2, 10):
        for hour, row in enumerate(saved_day(date(2026, 6, day), soc=100.0)):
            if hour == 12:
                row.pv = row.grid_out = 5.0
            hub.ledger.rows[row.ts] = row
    await hub.insight.async_replay()
    found: Any = hub.insight.replayed
    assert found is not None
    assert found.actual == pytest.approx(4.0)  # what the meters say stays
    assert found.planned == pytest.approx(planned)
