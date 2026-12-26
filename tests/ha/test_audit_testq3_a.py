# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: learned house use, and devices that do not answer or lose their car."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings
from custom_components.hecs.coordinator import HAND_BACK
from custom_components.hecs.inverters import InverterError

from .common import FLAT, TICK, TOU, House, at, part
from .test_audit_cctl_b import STOP, charge_now, mode
from .test_audit_clearn_a import WATTS, each_report, learned_at_11
from .test_audit_ctl_b import PLUG_AWAY, PUMP_OFF, complaints, lost
from .test_audit_ev_b import Wallbox
from .test_cars import SWITCH, begin, choose
from .test_loads import CLIMATE, INDOOR, PUMP, add_pump, pump
from .test_outside import holding, something_else_charges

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


# ------------------------------------------- lead-58: a plug that stays away


async def test_lead_58_a_plug_that_stays_away_is_told(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """The owner reads which plug HECS could not switch, for as long as it is so."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 5.0
    await house.start(parts=[pump()])
    await house.control()
    while not house.hass.states.is_state(PUMP, "on"):
        await house.tick()
    house.calls.clear()
    house.hass.services.async_register("input_boolean", "turn_off", lost)
    house.pv = 0.0
    asked = []
    for index in range(1, 61 * 60 // TICK):
        before = len(house.sent())
        await house.tick()
        if len(house.sent()) > before:
            asked.append(index * TICK // 60)
    # By hand: a pump runs for at least 15 minutes. HECS asks five times, a minute
    # apart, and then every ten minutes.
    assert asked == [15, 16, 17, 18, 19, 29, 39, 49, 59]
    assert house.sent() == [PUMP_OFF] * 9
    # The log tells of the failure once. Health and the notification keep telling.
    assert complaints(caplog) == [PLUG_AWAY]
    assert house.state("sensor", "health") == PLUG_AWAY[1]
    notes = house.hass.data["persistent_notification"]
    assert [n["message"] for n in notes.values()] == [f"- {PLUG_AWAY[1]}"]


# ------------------------------------------- lead-75: the charger without its car


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


async def test_lead_75_the_stop_is_sent_once_while_the_cable_is_out(
    house: House, box: Wallbox
) -> None:
    """A charger HECS switched on goes off at the first update, and that is all."""
    await charge_now(house, box)
    box.plugged = False
    await house.tick()
    assert box.said() == STOP
    assert not box.on
    await house.minutes(30)
    assert box.said() == STOP
    assert mode(house) == "smart"


@pytest.mark.parametrize("asked", [False, True], ids=["watched", "charge_now"])
async def test_lead_75_a_charger_its_owner_switched_on_stays_on(
    house: House, box: Wallbox, asked: bool
) -> None:
    """Only what HECS turned on is turned off, also when Charge now was asked."""
    box.soc = 40
    await begin(house, "2026-06-10T20:00", "smart", plan=TOU)
    await house.call("input_boolean.turn_on", SWITCH)
    await house.minutes(2)
    if asked:
        await choose(house, "now")
        await house.minutes(2)
    house.calls.clear()
    box.plugged = False
    await house.minutes(30)
    assert box.said() == []
    assert box.on


async def test_lead_75_a_car_that_drives_off_leaves_the_charger_on_until_it_is_back(
    house: House, box: Wallbox
) -> None:
    """HECS sends nothing for a car that is away. It stops its own switch on return."""
    await charge_now(house, box)
    # Cable and car are gone in the same half minute, between two updates.
    box.plugged, box.place = False, "not_home"
    await house.minutes(30)
    assert mode(house) == "smart"
    assert box.said() == []
    assert box.on
    box.place = "home"
    await house.tick()
    assert box.said() == STOP
    assert not box.on


# ------------------------------------------- lead-74: a battery not given back


async def test_lead_74_a_battery_that_cannot_be_given_back_is_told(
    house: House, sky: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Health says so at the first try, and a notification comes at the third."""
    await holding(house, sky, {})
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)

    async def broken(*_args: Any) -> None:
        raise InverterError("The inverter is away")

    monkeypatch.setattr(house.hub.inverter, "send", broken)
    notes = house.hass.data["persistent_notification"]
    # By hand: 30 seconds to the first sight of it and ten minutes to be sure are 21
    # updates. That is the first try. The second and third come one and two minutes on.
    await something_else_charges(house, 21)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    told = "The inverter did not take the order: The inverter is away"
    assert told in house.state("sensor", "health")
    await house.minutes(1.5)
    assert HAND_BACK not in notes
    await house.tick()
    assert "could not put the battery back to normal" in notes[HAND_BACK]["message"]
    assert "HECS keeps trying" in notes[HAND_BACK]["message"]
