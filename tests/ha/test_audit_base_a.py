# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: always-on use in a home that keeps its own automations.

The invented home uses 0.85 kW at rest. Its own automations heat water at 3.5 kW and
charge a car at 3.3 kW on a cheap night rate. Each has its own power meter. HECS only
watches.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import pytest
from homeassistant.util import dt as dt_util

from .common import House, at, part
from .insight_helpers import reload
from .test_learning import saved_day

DAY = date(2026, 6, 10)  # a Wednesday
REST = 0.85
WATTS = {"unit_of_measurement": "W", "device_class": "power"}
STEP = 180  # seconds between two updates: the longest gap that still counts as measured

WATER_METER = "sensor.test_hot_water_power"
WATER_SWITCH = "switch.test_hot_water"
CAR_METER = "sensor.test_charger_power"
CAR_SWITCH = "switch.test_charger"
CAR_PLUG = "binary_sensor.test_plug"
CAR_WORD = "sensor.test_charger_status"
CAR_HOME = "device_tracker.test_car"
PLUG_METER = "sensor.test_plug_power"

WATER = {"name": "Hot water", "kind": "hot_water", "kw": 3.5, "power": WATER_METER}
CAR = {
    "name": "Test car",
    "tracker": CAR_HOME,
    "plugged": CAR_PLUG,
    "power": CAR_METER,
    "volts": 230,
    "phases": 1,
    "min_amps": 6,
    "max_amps": 32,
    "car_kwh": 60,
}


def minute() -> float:
    """Minutes since midnight."""
    now = dt_util.now()
    return now.hour * 60 + now.minute + now.second / 60


@dataclass
class Use:
    """Something that runs from one minute of the night to another, and its meter."""

    meter: str
    kw: float
    start: float
    end: float
    rest: float = 0.0  # what it takes while it does not run
    lost: tuple[float, float] = (0, 0)  # the meter is unavailable between these
    late: float = 0  # the meter still shows the last run for this many minutes
    silent: bool = False  # the meter reports only when its value changes

    @property
    def on(self) -> bool:
        """Whether it runs now."""
        return self.start <= minute() < self.end

    def takes(self) -> float:
        """What it draws now, in kW."""
        return self.kw if self.on else self.rest

    def shown(self) -> str:
        """What its meter says."""
        if self.lost[0] <= minute() < self.lost[1]:
            return "unavailable"
        late = self.start <= minute() < self.end + self.late
        return str(round((self.kw if late else self.rest) * 1000))


async def begin(
    house: House,
    uses: list[Use],
    parts: list[Any],
    says: dict[str, Callable[[], str]] | None = None,
) -> None:
    """The home a minute before 02:00, in Watch only. One hour is enough to see.

    `says` holds more entities and what each of them shows.
    """
    house.load, house.battery, house.soc = REST, 0.0, 100.0
    house.extra = lambda: sum(u.takes() for u in uses)
    usual, put = house.report, house.hass.states.async_set

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        put(CAR_HOME, "home")
        for use in uses:
            old = house.hass.states.get(use.meter)
            if not (use.silent and old and old.state == use.shown()):
                put(use.meter, use.shown(), WATTS)
        for entity_id, value in (says or {}).items():
            put(entity_id, value())

    house.report = report  # type: ignore[method-assign]
    house.freezer.move_to(at(f"{DAY}T01:30:00"))
    await house.start({"watch_only": True}, parts)
    await house.jump(at(f"{DAY}T01:55:30"))
    await until(house, "01:59")


async def until(house: House, clock: str) -> None:
    """Live on until a time of the same day."""
    left = at(f"{dt_util.now().date()}T{clock}") - dt_util.now()
    await house.tick(round(left.total_seconds() / STEP), seconds=STEP)


def night(house: House) -> dict[int, float]:
    """The hours of the open night that count for the figure, in kW."""
    found = house.hub.insight.baseload.hours.get(DAY, {})
    return {hour: round(kw, 4) for hour, kw in found.items()}


def water(**more: Any) -> Use:
    """Hot water from midnight to 04:10."""
    return Use(WATER_METER, 3.5, 0, 250, **more)


def car(end: float = 340) -> Use:
    """A car that charges from 00:20, to 05:40 when nothing else is said."""
    return Use(CAR_METER, 3.3, 20, end)


HEATER = part("load", "water", "Hot water", WATER)
SWITCHED = part("load", "water", "Hot water", {**WATER, "entity": WATER_SWITCH})
WATCHED_CAR = part("car", "car", "Test car", CAR)


# ----------------------------------------------------------------- what was wrong


async def test_lead_116_watched_night_use_is_not_always_on(house: House) -> None:
    """The figure is the house at rest, without what HECS sees on a device's own meter.

    Slow, because the sensor says nothing before three nights of three hours each.
    """
    charge = car()
    await begin(
        house,
        [water(), charge],
        [HEATER, part("car", "car", "Test car", {**CAR, "switch": CAR_SWITCH})],
        {CAR_PLUG: lambda: "on", CAR_SWITCH: lambda: "on" if charge.on else "off"},
    )
    for day in (11, 12, 13):
        await house.jump(at(f"2026-06-{day}T00:58:30"))
        await until(house, "04:02")
        await house.jump(at(f"2026-06-{day}T05:01:00"))
    # By hand: 0.85 kW is 850 W. With the hot water left in it is 0.85 + 3.5 = 4.35 kW.
    assert house.state("sensor", "always_on") == "850.0"
    assert house.attributes("sensor", "always_on")["yearly_kwh"] == 7446  # 0.85 x 8760
    assert house.written() == []


async def test_lead_116_a_watched_car_that_stops_before_the_hour_ends(
    house: House,
) -> None:
    """The energy of the hour counts, not what the car does as the hour closes."""
    await begin(
        house,
        [water(), car(end=170)],  # the car stops at 02:50
        [HEATER, WATCHED_CAR],
        {CAR_PLUG: lambda: "on"},
    )
    await until(house, "03:02")
    # By hand: the hour holds 50 minutes of 3.3 kW, 2.75 kWh, and 3.5 kWh of hot water.
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)


async def test_lead_116_a_watched_car_that_charges_all_hour(house: House) -> None:
    """A whole hour of charging can be taken off too: its meter knows the energy."""
    await begin(house, [car()], [WATCHED_CAR], {CAR_PLUG: lambda: "on"})
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)


async def test_lead_116_a_load_that_another_switch_runs(house: House) -> None:
    """A switch that says off proves nothing while the load's meter reads 3.5 kW."""
    await begin(house, [water()], [SWITCHED], {WATER_SWITCH: lambda: "off"})
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    assert house.written() == []


@pytest.mark.parametrize("heater", [HEATER, SWITCHED], ids=["meter_only", "off"])
async def test_lead_116_an_hour_with_a_lost_meter_is_left_out(
    house: House, heater: Any
) -> None:
    """Six minutes without the meter of a load: nobody knows what that hour held."""
    await begin(
        house,
        [water(lost=(130, 136))],  # 02:10 to 02:16
        [heater],
        {WATER_SWITCH: lambda: "off"},
    )
    await until(house, "04:02")
    assert night(house) == pytest.approx({3: 0.85}, abs=0.002)


async def test_lead_116_an_hour_cut_by_a_restart_is_left_out(house: House) -> None:
    """What a watched load used before a restart is not known after it."""
    await begin(house, [water()], [HEATER])
    await until(house, "02:20")
    await reload(house)
    await until(house, "04:02")
    assert night(house) == pytest.approx({3: 0.85}, abs=0.002)


async def test_lead_116_a_car_without_a_meter_is_not_guessed(house: House) -> None:
    """A charger that only says it charges has no energy to take off: leave it out."""
    no_meter = {k: v for k, v in CAR.items() if k != "power"} | {"plugged": CAR_WORD}
    charge = car(end=170)
    await begin(
        house,
        [charge],
        [part("car", "car", "Test car", no_meter)],
        {CAR_WORD: lambda: "charging" if charge.on else "connected"},
    )
    await until(house, "04:02")
    # It could take 32 A x 230 V = 7.36 kW. Nobody measured that, so nothing is taken.
    assert night(house) == pytest.approx({3: 0.85}, abs=0.002)


# ------------------------------------------------- what must stay exactly as it was


# Runs from 02:10 to 02:40. It takes 4 W at rest. Its meter is one update late.
TIMED = Use(WATER_METER, 3.5, 130, 160, rest=0.004, late=3)
IDLE = Use(WATER_METER, 3.5, 400, 500)
COOL = {"name": "Air con", "kind": "ac", "kw": 1.2, "power": WATER_METER}


@pytest.mark.parametrize(
    ("uses", "parts", "expected"),
    [
        pytest.param([], [], 0.85, id="no_devices"),
        # Standby is always on: 4 W for the 30 minutes that the load does not run.
        pytest.param([TIMED], [SWITCHED], 0.852, id="load_with_its_own_switch"),
        # Air conditioning and a plug on an appliance stay in the figure, as before.
        pytest.param(
            [replace(IDLE, kw=1.2, start=0)],
            [part("load", "water", "Air con", COOL)],
            2.05,
            id="air_con",
        ),
        pytest.param(
            [Use(PLUG_METER, 0.2, 0, 300)],
            [part("appliance", "plug", "Dryer", {"power": PLUG_METER})],
            1.05,
            id="appliance_plug",
        ),
        # A meter that reports only changes is still known to be at rest.
        pytest.param([replace(IDLE, silent=True)], [HEATER], 0.85, id="quiet_meter"),
        # The load is off by its switch, and its meter died long ago.
        pytest.param(
            [replace(IDLE, lost=(0, 1440))], [SWITCHED], 0.85, id="dead_meter"
        ),
    ],
)
async def test_lead_116_control_an_ordinary_home_keeps_its_figures(
    house: House, uses: list[Use], parts: list[Any], expected: float
) -> None:
    """A home without a watched car or load gets the hours it got before."""
    await begin(
        house,
        uses,
        parts,
        {WATER_SWITCH: lambda: "on" if any(u.on for u in uses) else "off"},
    )
    await until(house, "03:02")
    assert night(house) == pytest.approx({2: expected}, abs=0.0005)


async def test_lead_116_control_a_restart_costs_an_ordinary_home_nothing(
    house: House,
) -> None:
    """An hour measured on both sides of a restart still counts without such devices."""
    await begin(house, [], [])
    await until(house, "02:20")
    await reload(house)
    await until(house, "03:02")
    assert night(house) == {2: 0.85}


async def test_lead_116_control_the_plan_still_expects_watched_use(
    house: House,
) -> None:
    """The plan books neither the car nor the hot water, so both stay in its forecast."""
    await begin(
        house, [water(), car()], [HEATER, WATCHED_CAR], {CAR_PLUG: lambda: "on"}
    )
    await until(house, "03:02")
    hub = house.hub
    # By hand: 0.85 + 3.5 + 3.3 = 7.65 kW.
    assert hub.data.base_kw == pytest.approx(7.65, abs=0.001)
    ts = int(at(f"{DAY}T02:00").timestamp())
    (row,) = hub.ledger.between(ts, ts + 3600)
    assert (row.ev, row.flex) == (0, 0)
    assert row.base_load == pytest.approx(7.65, abs=0.001)
    # Without the outdoor temperature, so no part of the hour is put down to cold.
    rest = [r for r in saved_day(DAY, load=REST, grid_in=REST) if r.ts != ts]
    hub.learn_day(DAY, sorted([*rest, replace(row, t_out=None)], key=lambda r: r.ts))
    assert hub.load_model.work[2].value == pytest.approx(7.65, abs=0.01)
