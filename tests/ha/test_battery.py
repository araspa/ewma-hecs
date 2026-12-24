# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery end to end: what is sent, when, and what happens when it goes wrong."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.hecs.const import DOMAIN

from .common import (
    BATTERY,
    CHARGE_POWER,
    CHARGING,
    DISCHARGE_POWER,
    FLAT,
    FRONIUS,
    GRID,
    HOLDING,
    NORMAL,
    SELLING,
    SOC,
    SOLAR,
    TOU,
    House,
    at,
)

WATTS = {"unit_of_measurement": "W"}


async def follow(house: House, until: str, seconds: int = 120) -> list[str]:
    """Let time pass and note every change of the inverter's mode."""
    seen = [house.mode]
    while house.freezer() < at(until).replace(tzinfo=None) - at(until).utcoffset():
        await house.tick(seconds=seconds)
        if house.mode != seen[-1]:
            seen.append(house.mode)
    return seen


async def test_a_night_of_holding_charging_and_back(house: House, sky: Any) -> None:
    """Cheap power is bought, kept for the dear evening, and the house is let go."""
    sky.peak = 150
    house.soc = 40
    await house.add_inverter()
    await house.start(FRONIUS)
    await house.control()
    seen = await follow(house, "2026-06-10T06:20")
    assert seen[0] == NORMAL
    assert set(seen) == {NORMAL, CHARGING, HOLDING}
    assert house.soc > 80
    # Selling was never allowed.
    assert SELLING not in seen
    # The day: the battery runs the house through the dear hours, so nothing is bought.
    house.load = 1.0
    await house.jump(at("2026-06-10T15:05"))
    await house.minutes(10)
    assert house.mode == NORMAL
    assert house.state("sensor", "battery_action") != "charge"
    assert float(house.hass.states.get(GRID).state) == 0


async def test_selling_needs_permission(house: House, sky: Any) -> None:
    sky.peak = 0
    house.soc = 100
    plan = {
        **TOU,
        "export_rate": 0.05,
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
    house.freezer.move_to(at("2026-06-10T16:50:10"))
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": plan})
    await house.control()
    assert SELLING not in await follow(house, "2026-06-10T17:20")
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.minutes(6)
    assert house.mode == SELLING
    assert house.state("sensor", "battery_action") == "export"
    # It stops when the good price does.
    seen = await follow(house, "2026-06-10T19:20")
    assert seen == [SELLING, NORMAL]
    assert house.soc > 8  # the test only looks every two minutes


async def test_selling_stays_under_the_export_limit(house: House, sky: Any) -> None:
    house.soc = 100
    house.pv, house.load = 2.0, 1.0
    plan = {**FLAT, "export_rate": 2.0, "base_rate": 0.1}
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": plan, "export_limit": 3})
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.minutes(8)
    assert house.mode == SELLING
    sold = float(house.hass.states.get(DISCHARGE_POWER).state)
    assert sold + (house.pv - house.load) * 1000 <= 3000
    assert sold >= 1500


async def test_selling_stays_under_a_lower_sensor_limit(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """Flexible exports: the limit the sensor gives now caps what the battery sells."""
    house.soc = 100
    house.pv, house.load = 2.0, 1.0
    plan = {**FLAT, "export_rate": 2.0, "base_rate": 0.1}
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    hass.states.async_set("sensor.dynamic_export", "2", {"unit_of_measurement": "kW"})
    await house.add_inverter()
    await house.start(
        {
            **FRONIUS,
            "plan": plan,
            "export_limit": 5,
            "export_limit_entity": "sensor.dynamic_export",
        }
    )
    await house.control()
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    await house.minutes(8)
    assert house.mode == SELLING
    sold = float(house.hass.states.get(DISCHARGE_POWER).state)
    assert sold + (house.pv - house.load) * 1000 <= 2000


async def test_no_grid_charging_when_it_is_switched_off(house: House, sky: Any) -> None:
    sky.peak = 0
    house.soc = 15
    await house.add_inverter()
    await house.start(FRONIUS)
    await house.control()
    await house.call("switch.turn_off", house.entity("switch", "grid_charging"))
    assert CHARGING not in await follow(house, "2026-06-10T06:20")


async def test_switching_control_off_lets_go(house: House) -> None:
    house.soc = 15
    await house.add_inverter()
    await house.start(FRONIUS)
    await house.control()
    await house.minutes(10)
    assert house.mode != NORMAL
    await house.control(False)
    assert house.mode == NORMAL
    house.calls.clear()
    await house.minutes(30)
    assert house.sent() == []


async def test_orders_are_renewed_but_not_spammed(house: House) -> None:
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(5)
    assert house.mode == CHARGING
    house.calls.clear()
    await house.minutes(30)
    powers = house.sent("input_number.set_value")
    assert 2 <= len(powers) <= 4  # about every ten minutes
    assert {p[1]["value"] for p in powers} == {3000}


async def test_the_main_breaker_is_respected(house: House) -> None:
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "import_limit": 6})
    await house.control()
    house.load = 1.0
    await house.call("hecs.charge_battery", target=90, power=5)
    await house.minutes(5)
    assert float(house.hass.states.get(CHARGE_POWER).state) == 5000
    house.load = 4.0  # someone starts cooking
    await house.minutes(3)
    assert float(house.hass.states.get(CHARGE_POWER).state) == 2000
    assert float(house.hass.states.get(GRID).state) <= 6000
    house.load = 6.0
    await house.minutes(6)
    assert house.mode != CHARGING
    assert "power limit" in house.state("sensor", "why")


async def test_a_storm_fills_the_battery(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    warning = "binary_sensor.test_storm_warning"
    hass.states.async_set(warning, "off")
    sky.peak = 100
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, "storm": warning})
    await house.control()
    assert house.state("number", "storm_reserve") == "80.0"
    await house.minutes(10)
    assert house.mode == NORMAL
    hass.states.async_set(warning, "on")
    await house.minutes(12)
    assert house.mode == CHARGING
    assert "storm" in house.state("sensor", "why").lower()
    await house.tick(60, seconds=120)
    assert house.soc >= 79
    hass.states.async_set(warning, "unavailable")  # unknown is no warning
    await house.minutes(12)
    assert house.mode == NORMAL


async def test_the_reserve_is_kept(house: House, sky: Any) -> None:
    sky.peak = 0
    house.soc = 45
    house.load = 2.0
    house.freezer.move_to(at("2026-06-10T18:00:10"))
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert house.soc >= 38.5
    assert house.mode == HOLDING


async def test_the_reserve_in_the_cheap_night_is_not_running_low(
    house: House, sky: Any
) -> None:
    """On time of use the plan may empty the battery while power is cheapest."""
    house.soc = 11
    await house.start({"plan": TOU})
    await house.call("switch.turn_off", house.entity("switch", "grid_charging"))
    await house.tick()
    hub = house.hub
    slots = hub.data.plan.slots
    floor = max(hub.reserve_soc, hub.battery_spec().min_soc) + 1
    cheapest = min(s.buy for s in slots)
    # At the reserve now, in the cheapest power of the day: that is the plan working.
    assert slots[0].soc <= floor
    assert slots[0].buy == pytest.approx(cheapest)
    low = hub.data.runs_low_at
    assert low != slots[0].start
    if low is not None:
        when = next(s for s in slots if s.start == low)
        assert when.buy > cheapest * 1.15 + 0.005


# ------------------------------------------------------------------- faults


async def test_a_battery_that_does_not_listen(
    hass: HomeAssistant, house: House
) -> None:
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    house.obeys = False
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(15)
    assert "did not charge" in house.state("sensor", "health")
    assert house.state("binary_sensor", "problem") == "on"
    assert ir.async_get(hass).async_get_issue(DOMAIN, "inverter")
    house.obeys = True
    await house.minutes(15)
    assert house.state("binary_sensor", "problem") == "off"
    assert ir.async_get(hass).async_get_issue(DOMAIN, "inverter") is None


async def test_an_inverter_that_is_away(
    hass: HomeAssistant, house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("custom_components.hecs.inverters.WAIT_AVAILABLE_S", 1)
    real = __import__("asyncio").sleep
    monkeypatch.setattr(
        "custom_components.hecs.inverters.asyncio.sleep", lambda _s: real(0)
    )
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(5)
    assert "not available" in house.state("sensor", "health")
    assert house.hub.last_update_success
    await house.add_inverter()
    await house.minutes(12)
    assert house.mode == CHARGING
    assert house.state("binary_sensor", "problem") == "off"


@pytest.mark.parametrize(
    ("entity_id", "state", "words"),
    [
        (GRID, "unavailable", "grid"),
        (GRID, "unknown", "grid"),
        (GRID, "soon", "grid"),
        (GRID, "nan", "grid"),
        (BATTERY, "unavailable", "battery"),
        (SOC, "unavailable", "battery charge level"),
        (SOC, "140", "battery charge level"),
    ],
)
async def test_a_lost_meter_lets_the_battery_go(
    hass: HomeAssistant, house: House, entity_id: str, state: str, words: str
) -> None:
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=3)
    await house.minutes(5)
    assert house.mode == CHARGING

    def lost(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(entity_id, state, WATTS, force_update=True)

    real, house.report = house.report, lost
    await house.minutes(3)
    assert house.mode == CHARGING  # one bad reading is not a fault
    assert house.state("sensor", "why") == f"Waiting for {words}"
    await house.minutes(4)
    assert house.mode == NORMAL
    assert house.state("sensor", "house_power") == "unknown"
    house.calls.clear()
    await house.minutes(20)
    assert house.sent() == []
    house.report = real
    await house.minutes(8)
    assert "Waiting" not in house.state("sensor", "why")


async def test_a_plan_made_without_the_battery_level_is_made_again(
    hass: HomeAssistant, house: House
) -> None:
    """After a restart the battery level can arrive just after the first plan."""
    house.soc = 70
    real = house.report

    def not_yet(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(SOC, "unavailable")

    house.report = not_yet
    await house.start({"plan": FLAT})
    hub = house.hub
    assert house.state("sensor", "why") == "Waiting for battery charge level"
    # A guessed level says nothing about tonight.
    assert hub.data.runs_low_at is None
    assert house.state("binary_sensor", "battery_runs_low") == "unknown"
    house.report = real
    await house.tick()
    assert hub.data.plan.slots[0].soc > 60
    assert "Waiting" not in house.state("sensor", "why")
    assert "reserve" not in house.state("sensor", "why")


async def test_frozen_meters_let_the_battery_go(house: House) -> None:
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("hecs.charge_battery", target=90, power=3, hours=3)
    await house.minutes(5)
    house.silent = True  # the same numbers, and nobody reports them any more
    await house.minutes(14)
    assert house.mode == CHARGING
    await house.minutes(8)
    assert house.mode == NORMAL
    assert house.state("sensor", "why") == "Waiting for fresh readings"


async def test_panels_that_sleep_at_night_are_not_a_fault(
    hass: HomeAssistant, house: House
) -> None:
    real = house.report

    def asleep(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(SOLAR, "unavailable")

    house.report = asleep
    await house.start()
    assert house.state("sensor", "house_power") == "0.5"
    await house.jump(at("2026-06-10T12:00"))
    assert house.state("sensor", "why") == "Waiting for solar"


# -------------------------------------------------------------- how it is wired


async def test_meters_the_other_way_round(hass: HomeAssistant, house: House) -> None:
    real = house.report

    def turned(seconds: float = 0) -> None:
        real(seconds)
        for entity_id in (GRID, BATTERY):
            value = float(hass.states.get(entity_id).state)
            hass.states.async_set(entity_id, str(-value), WATTS)

    house.report = turned
    house.pv, house.load = 3.0, 1.0
    house.freezer.move_to(at("2026-06-10T12:00"))
    await house.start({"grid_flip": True, "battery_flip": True})
    assert house.state("sensor", "house_power") == "1.0"
    assert house.hub.data.meters.batt_in == 2.0
    house.pv = 0.0
    await house.tick()
    assert house.state("sensor", "house_power") == "1.0"
    assert house.hub.data.meters.batt_out == 1.0


async def test_a_wrong_sign_is_noticed(hass: HomeAssistant, house: House) -> None:
    """The battery fills while its meter says it empties."""
    real = house.report

    def turned(seconds: float = 0) -> None:
        real(seconds)
        value = float(hass.states.get(BATTERY).state)
        hass.states.async_set(BATTERY, str(-value), WATTS)

    house.report = turned
    house.pv, house.load = 1.5, 0.5
    house.soc = 20
    house.freezer.move_to(at("2026-06-10T08:00"))
    await house.start()
    await house.tick(200, seconds=120)
    found = {i for d, i in ir.async_get(hass).issues if d == DOMAIN}
    assert found & {"battery_sign", "sums"}


async def test_separate_meters_and_kilowatts(hass: HomeAssistant, house: House) -> None:
    kilowatts = {"unit_of_measurement": "kW"}
    real = house.report

    def split(seconds: float = 0) -> None:
        real(seconds)
        for entity_id, key in ((GRID, "grid"), (BATTERY, "battery")):
            value = float(hass.states.get(entity_id).state) / 1000
            hass.states.async_set(f"sensor.{key}_in", str(max(value, 0)), kilowatts)
            # Some meters give what goes out as a negative number.
            hass.states.async_set(f"sensor.{key}_out", str(min(value, 0)), kilowatts)
        half = {"unit_of_measurement": "W"}
        hass.states.async_set("sensor.roof_one", str(house.pv * 400), half)
        hass.states.async_set("sensor.roof_two", str(house.pv * 600), half)

    house.report = split
    house.pv, house.load, house.soc = 4.0, 1.0, 100
    house.freezer.move_to(at("2026-06-10T12:00"))
    await house.start(
        {
            "grid_layout": "split",
            "grid_import": ["sensor.grid_in"],
            "grid_export": ["sensor.grid_out"],
            "battery_layout": "split",
            "battery_charge": ["sensor.battery_in"],
            "battery_discharge": ["sensor.battery_out"],
            "solar_power": ["sensor.roof_one", "sensor.roof_two"],
        }
    )
    meters = house.hub.data.meters
    assert (meters.pv, meters.grid_out, meters.grid_in) == (4.0, 3.0, 0.0)
    assert house.state("sensor", "house_power") == "1.0"
    house.pv, house.load = 0.0, 1.5
    await house.tick()
    meters = house.hub.data.meters
    assert (meters.batt_in, meters.batt_out) == (0.0, 1.5)
    assert house.state("sensor", "house_power") == "1.5"


async def test_a_house_without_a_battery(house: House) -> None:
    await house.start({"has_battery": False})
    assert "no battery" in house.state("sensor", "why").lower()
    assert house.hub.data.plan.slots


async def test_a_house_without_solar(house: House, sky: Any) -> None:
    await house.start({"has_solar": False})
    assert sky.asked <= 1
    assert house.hub.data.plan.slots
    assert house.state("sensor", "house_power") == "0.5"
