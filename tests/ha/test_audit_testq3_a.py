# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: behaviour that other tests only looked up in the program text."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings

from .common import FLAT, House, at, part
from .test_audit_clearn_a import WATTS, each_report, learned_at_11
from .test_loads import CLIMATE, INDOOR

HEATER = "input_boolean.test_hot_water"
METER = "sensor.test_unit_power"


# ------------------------------------------- lead-73: air conditioning is house use


@pytest.mark.parametrize(
    ("kind", "entity", "state", "learned"),
    [
        # By hand: 1 kW of house and 2 kW of cooling for an hour is 3 kWh, all kept.
        ("ac", CLIMATE, "cool", 3.0),
        # Control: hot water with the same 2 kW is booked on its own: 3 - 2 = 1 kWh.
        ("hot_water", HEATER, "on", 1.0),
    ],
)
async def test_lead_73_air_conditioning_stays_in_learned_use(
    hass: HomeAssistant,
    house: House,
    kind: str,
    entity: str,
    state: str,
    learned: float,
) -> None:
    """An hour of cooling is kept in what the house uses. An hour of hot water is not."""
    house.freezer.move_to(at("2026-06-10T10:59:40"))
    house.soc, house.load, house.battery = 100.0, 3.0, 0.0
    doing: dict[str, Any] = {"hvac_action": "cooling"} if kind == "ac" else {}

    def unit() -> None:
        hass.states.async_set(entity, state, doing)
        hass.states.async_set(METER, "2000", WATTS, force_update=True)

    each_report(house, unit)
    data = {"name": "Unit", "kind": kind, "kw": 2.0, "entity": entity, "power": METER}
    await house.start({"plan": FLAT}, [part("load", "unit", "Unit", data)])
    await house.minutes(62)
    assert house.hub.loads["unit"].is_on
    assert house.hub.loads["unit"].kw == pytest.approx(2.0)
    assert learned_at_11(house) == pytest.approx(learned, abs=0.05)
    assert house.hub.data.base_kw == pytest.approx(learned, abs=0.01)
    assert house.calls == []


async def test_lead_73_an_indoor_temperature_counts_for_one_hour(
    hass: HomeAssistant, house: House
) -> None:
    """A room sensor that is silent for more than an hour is left out of the mean."""
    hass.states.async_set(INDOOR, "24")
    house.freezer.tick(timedelta(minutes=60))
    hass.states.async_set("sensor.other_room", "20")
    both = [INDOOR, "sensor.other_room"]
    # By hand: (24 + 20) / 2 = 22 at one hour. A second later only the 20 is left.
    assert readings.average_temperature(hass, both) == pytest.approx(22.0)
    assert readings.average_temperature(hass, [INDOOR]) == pytest.approx(24.0)
    house.freezer.tick(timedelta(seconds=1))
    assert readings.average_temperature(hass, both) == pytest.approx(20.0)
    assert readings.average_temperature(hass, [INDOOR]) is None
    assert house.calls == []
