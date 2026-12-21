# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Trace measured decisions through Home Assistant sensors, restarts and controls."""

from typing import Any

from homeassistant.const import STATE_UNKNOWN

from .common import House, at
from .test_loads import INDOOR, air, sunny

KEY = "field_comparison"


async def test_actual_intervals_and_reload(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T11:00:00"))
    await house.start({"watch_only": True})
    assert house.state("sensor", KEY) == STATE_UNKNOWN
    await house.minutes(11)
    a = house.attributes("sensor", KEY)
    assert a["matched_intervals"] >= 1
    assert a["measured_cost"] is not None
    assert a["last"] > a["first"]
    assert (
        abs(float(house.state("sensor", KEY)) - a["measured_cost"] + a["modelled_cost"])
        < 0.001
    )
    assert a["hours"] == round(a["matched_intervals"] / 12, 2)
    assert not house.sent()
    assert house.entry
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.tick(2)
    assert (
        house.attributes("sensor", KEY)["matched_intervals"] == a["matched_intervals"]
    )
    assert not house.sent()


async def test_actual_control_excludes_intervals(house: House) -> None:
    await house.start()
    await house.control()
    await house.minutes(7)
    attrs = house.attributes("sensor", KEY)
    assert attrs["matched_intervals"] == 0
    assert "Paused" in attrs["status"]
    assert house.state("sensor", KEY) == STATE_UNKNOWN


async def test_room_and_backup_sensor(house: House, sky: Any) -> None:
    await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "73.4", {"unit_of_measurement": "\u00b0F"})
    await house.start({"watch_only": True, "indoor_temp": [INDOOR]}, [air()])
    await house.tick(2)
    room = house.attributes("sensor", "room_forecasts")["rooms"][INDOOR]
    assert abs(room["temperature"] - 23) < 0.01
    assert room["forecast"] == room["temperature"]
    assert room["source"] == "persistence"
    assert room["samples"] == 0
    backup = house.attributes("sensor", "backup_time")
    assert backup["protected_ac_kwh"] >= 0
    assert backup["above_reserve_ac_kwh"] > 0
    assert not house.sent()


async def test_scenario_follows_computed_horizon(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T11:00:00"))
    await house.start({"watch_only": True, "has_solar": False})
    await house.call("switch.turn_on", house.entity("switch", "protect_peak"))
    await house.tick(2)
    details = house.attributes("sensor", "why")
    risk = details["weather_risk"]
    assert abs(risk["horizon_hours"] - sum(s.hours for s in house.hub.slots)) < 0.01
    assert risk["horizon_hours"] >= 48
    assert risk["solar_pct"] == 100
    assert risk["base_load_pct"] >= 100
    assert not house.sent()
