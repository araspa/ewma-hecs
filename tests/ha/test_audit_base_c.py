# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what HECS does with a car and a load that the owner's automations run.

The invented home heats water at 3.5 kW and charges a car and a van at 3.3 kW each. HECS knows
them by their own power meters only.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.setup import async_setup_component

from .common import FRONIUS, HOLDING, MODE, NORMAL, House, at, part
from .conftest import Sky
from .insight_helpers import saved_day
from .test_audit_base_a import (
    CAR,
    CAR_HOME,
    CAR_METER,
    CAR_PLUG,
    WATER,
    WATER_METER,
    WATTS,
    begin,
    car,
    night,
    until,
    water,
)

WATER_ON = "input_boolean.test_hot_water"
CAR_ON = "input_boolean.test_charger"
VAN_METER = "sensor.test_second_charger_power"
VAN = {"name": "Test van", "power": VAN_METER}  # a power sensor and nothing else
DULL = date(2026, 6, 10)  # a Wednesday


class Automations:
    """The owner's own automations, which run the cars and the hot water."""

    def __init__(self, house: House) -> None:
        """Nothing runs yet."""
        self.house, self.on = house, False
        usual, put = house.report, house.hass.states.async_set

        def report(seconds: float = 0.0) -> None:
            usual(seconds)
            put(CAR_HOME, "home")
            put(CAR_PLUG, "on")
            put(CAR_METER, str(round(self.kw(CAR_ON, 3.3) * 1000)), WATTS)
            put(VAN_METER, "3300" if self.on else "0", WATTS)
            put(WATER_METER, str(round(self.kw(WATER_ON, 3.5) * 1000)), WATTS)

        house.report = report  # type: ignore[method-assign]
        house.extra = lambda: (
            self.kw(CAR_ON, 3.3) + self.kw(WATER_ON, 3.5) + (3.3 if self.on else 0.0)
        )

    def kw(self, switch: str, kw: float) -> float:
        """What a device takes now, whoever started it."""
        return kw if self.on or self.house.hass.states.is_state(switch, "on") else 0.0


async def a_day(house: House, *, control: bool, switches: bool) -> None:
    """One day: a cheap night, an afternoon with spare sun, a stop and an unload.

    In each part the owner's automations rest, run every device, stop them and run them
    again, so all of them still run when HECS stops. With `switches`, HECS is told how to
    switch the hot water and the first car.
    """
    hass = house.hass
    assert await async_setup_component(
        hass,
        "input_boolean",
        {"input_boolean": {"test_hot_water": {}, "test_charger": {}}},
    )
    await house.add_inverter()
    run = Automations(house)
    options = {**FRONIUS, "watch_only": not control}
    extra = {"daily_minutes": 60}
    parts = [
        part(
            "load",
            "water",
            "Hot water",
            {**WATER, **extra, **({"entity": WATER_ON} if switches else {})},
        ),
        part(
            "car",
            "car",
            "Test car",
            {**CAR, **({"switch": CAR_ON} if switches else {})},
        ),
        part("car", "van", "Test van", VAN),
    ]
    await house.start(options, parts)
    if control:
        await house.control()
    if switches:  # let both use the cheap night too
        for key in ("car_car_mode", "water_load_mode"):
            await house.call(
                "select.select_option", house.entity("select", key), option="cheap"
            )
    for clock, sun, soc in (
        ("01:30", 0.0, 20.0),
        ("13:00", 9.0, 50.0),
        ("18:00", 0.0, 50.0),
    ):
        house.pv, house.soc = sun, soc
        await house.jump(at(f"{DULL}T{clock}"))
        for running in (False, True, False, True):
            run.on = running
            await house.tick(5, seconds=60)
    for meter, watts in (
        (WATER_METER, "3500"),
        (CAR_METER, "3300"),
        (VAN_METER, "3300"),
    ):
        assert hass.states.is_state(meter, watts)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def battery(option: str) -> tuple[str, dict[str, Any]]:
    """The call that sets how the inverter uses the battery."""
    return "input_select.select_option", {"entity_id": MODE, "option": option}


async def test_lead_118_watch_only_sends_nothing(house: House) -> None:
    """In Watch only a day with watched devices, a stop and an unload brings no call."""
    await a_day(house, control=False, switches=False)
    assert house.written() == []


async def test_lead_118_control_leaves_watched_devices_alone(house: House) -> None:
    """In control HECS steers the battery and never a device it only watches."""
    await a_day(house, control=True, switches=False)
    # It saves the battery while power is cheap and gives it back: not one other call.
    assert house.written() == [battery(HOLDING), battery(NORMAL)]


async def test_lead_118_control_the_same_day_switches_what_it_may(house: House) -> None:
    """The same day with switches does bring calls, so the empty lists mean something."""
    await a_day(house, control=True, switches=True)
    others = [call for call in house.written() if call[1]["entity_id"] != MODE]
    # Cheap power starts both and spare sun starts the hot water again.
    assert others == [
        ("input_boolean.turn_on", {"entity_id": CAR_ON}),
        ("input_boolean.turn_on", {"entity_id": WATER_ON}),
        ("input_boolean.turn_off", {"entity_id": WATER_ON}),
        ("input_boolean.turn_off", {"entity_id": CAR_ON}),
        ("input_boolean.turn_on", {"entity_id": WATER_ON}),
        ("input_boolean.turn_off", {"entity_id": WATER_ON}),
    ]


async def test_lead_118_a_device_nobody_named_counts_as_house_use(house: House) -> None:
    """Hot water that HECS was not told about raises always-on use."""
    await begin(house, [water()], [])
    await until(house, "03:02")
    # By hand: 0.85 kW at rest and 3.5 kW of hot water.
    assert night(house) == pytest.approx({2: 4.35}, abs=0.002)


async def test_lead_118_a_car_with_only_a_meter_counts_by_it(house: House) -> None:
    """Such a car is taken to charge here: its meter knows what is not always on."""
    begun = [part("car", "car", "Test car", {"name": "Test car", "power": CAR_METER})]
    await begin(house, [car()], begun)
    await until(house, "03:02")
    # By hand: 0.85 + 3.3 = 4.15 kW in the house, less the 3.3 kW of the meter.
    assert night(house) == pytest.approx({2: 0.85}, abs=0.002)
    ts = int(at(f"{DULL}T02:00").timestamp())
    (row,) = house.hub.ledger.between(ts, ts + 3600)
    assert house.hub.use_known(row)


@pytest.mark.parametrize(
    ("sun_taken", "expected", "bought", "held"),
    [
        pytest.param(0.0, 0.3, 0.0, set(), id="no_such_load"),
        pytest.param(2.0, 2.3, 4.6, {11, 12, 13}, id="load_on_spare_sun"),
    ],
)
async def test_lead_120_a_dull_day_after_six_sunny_days(
    house: House,
    sky: Sky,
    sun_taken: float,
    expected: float,
    bought: float,
    held: set[int],
) -> None:
    """Evidence, not a wish: use that followed the sun is expected on a dull day too.

    The house takes 0.3 kW all day. On six sunny days the owner's own automation also ran
    a watched load at 2 kW from 10:00 to 14:00, all on spare sun. The seventh day has no
    sun at all, so that load will not run.
    """
    sky.peak = 0.0
    house.load, house.soc = 0.3, 20.0
    house.freezer.move_to(at(f"{DULL}T00:20:00"))
    house.hass.states.async_set(WATER_METER, "0", WATTS)
    watched = {"name": "Hot water", "kind": "hot_water", "kw": 2.0}
    await house.start(
        {"watch_only": True},
        [part("load", "water", "Hot water", {**watched, "power": WATER_METER})],
    )
    hub = house.hub
    for number in range(4, 10):
        rows = saved_day(date(2026, 6, number), load=0.3, grid_in=0.3)
        for row in rows[10:14]:
            row.load, row.pv, row.grid_in = 0.3 + sun_taken, 3.0, 0.0
            row.grid_out = row.pv - row.load
        hub.learn_day(date(2026, 6, number), rows)
    await house.jump(at(f"{DULL}T00:30:00"))
    await house.minutes(6)
    plan = hub.data.plan
    assert plan is not None
    today = [slot for slot in plan.slots if slot.start.date() == DULL]
    midday = [slot for slot in today if 10 <= slot.start.hour < 14]
    # By hand: four hours at 0.3 kW are 1.2 kWh, four hours at 2.3 kW are 9.2 kWh.
    assert sum(slot.pv for slot in midday) == 0
    assert sum(slot.load for slot in midday) == pytest.approx(4 * expected, abs=0.01)
    # From 06:00 to midnight the house needs 18 x 0.3 = 5.4 kWh, which the battery of
    # 10 kWh has. With 8 kWh more it has not: the plan fills it to the top before 06:00,
    # keeps it for the dear hours after 15:00 and buys half of the midday use.
    full = max(slot.soc for slot in today)
    assert (full > 99) is bool(sun_taken)
    assert sum(slot.grid_in for slot in midday) == pytest.approx(bought, abs=0.3)
    assert {slot.start.hour for slot in midday if slot.action == "hold"} == held
