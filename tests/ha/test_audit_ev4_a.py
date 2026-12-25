# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Our charger switch after a reload, a car left charging, and a tank that is slow."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.const import PUSH_HOT_WATER
from custom_components.hecs.devices import Car

from . import test_audit_ev_a as whole_restart
from .common import TOU, House, at
from .test_audit_clife2_b import breakable, leave, message
from .test_audit_clife2_b import told as notes_told
from .test_audit_clife_a import OTHER_TANK, edit
from .test_audit_coord_life import start_again, stop
from .test_audit_ev_b import Wallbox, cheap_night
from .test_cars import CAR, PLUG, SWITCH, begin, choose
from .test_load_boost import TANK, add_tank, setting, sunny, tank, writes
from .test_push import Mobile, chosen
from .test_push_wiring import told

# --------------------------------------------------------------------- lead-242


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


async def reload(house: House) -> None:
    """HECS starts anew, as after any changed setting."""
    assert house.entry
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def car_is_full(house: House, box: Wallbox) -> None:
    """The car ended our charge at its own limit of 77 %. Our switch is still on."""
    await cheap_night(house, box)
    box.full_at = 77
    await house.minutes(30)
    assert box.on
    assert box.kw() == 0
    assert not house.hub.cars["car"].control.ours


async def unplug(house: House, box: Wallbox) -> None:
    """The cable comes out at home."""
    house.calls.clear()
    box.plugged = False
    await house.minutes(3)


@pytest.mark.parametrize("reloads", [0, 1, 2])
async def test_lead_242_our_switch_goes_off_after_a_reload_when_the_car_had_stopped(
    house: House, box: Wallbox, reloads: int
) -> None:
    """HECS turns off the switch it turned on, also when it was reloaded since."""
    await car_is_full(house, box)
    for _ in range(reloads):
        await reload(house)
        await house.minutes(2)
    assert box.on
    await unplug(house, box)
    assert box.said() == [("off", None)]
    assert not box.on


@pytest.mark.parametrize("case", ["person", "control_off", "watch_only"])
async def test_lead_242_a_switch_that_is_not_ours_to_turn_off_stays_on(
    house: House, box: Wallbox, case: str
) -> None:
    """Used by a person during the reload, or HECS may command nothing: no order."""
    await car_is_full(house, box)
    if case == "person":
        await stop(house)
        for state in ("off", "on"):
            house.freezer.tick(20)
            house.hass.states.async_set(SWITCH, state)
        await start_again(house)
    elif case == "control_off":
        await reload(house)
        await house.control(False)
    else:
        assert house.entry
        options = {**house.entry.options, "watch_only": True}
        house.hass.config_entries.async_update_entry(house.entry, options=options)
        await house.hass.async_block_till_done(wait_background_tasks=True)
        assert house.hub.watch_only
    await house.minutes(2)
    await unplug(house, box)
    assert box.said() == []
    assert box.on


async def test_lead_242_after_a_full_restart_the_switch_is_left_alone(
    house: House,
) -> None:
    """A full restart gives every switch a new time, so nobody can tell who used it."""
    charger = whole_restart.Wallbox(house)
    house.soc, charger.soc = 100, 75
    await charger.add()
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
    charger.full_at = 77
    await house.minutes(30)
    assert charger.on
    assert not house.hub.cars["car"].control.ours
    await whole_restart.restart(house, charger)
    await house.minutes(2)
    house.calls.clear()
    charger.plugged = False
    await house.minutes(3)
    assert charger.said() == []
    assert charger.on


@pytest.mark.parametrize("same", [True, False])
async def test_lead_242_a_saved_switch_is_only_ever_that_switch(
    house: House, same: bool
) -> None:
    """Another switch picked since then is not ours, even if it went on just then."""
    other = "input_boolean.other_charger"
    for entity in (SWITCH, other):
        house.hass.states.async_set(entity, "on")
    state = house.hass.states.get(SWITCH)
    assert state
    before = Car(house.hass, "car", CAR)
    before.on_since = state.last_changed
    saved = before.dump()
    after = Car(house.hass, "car", CAR if same else {**CAR, "switch": other})
    after.restore(saved)
    assert after.read().left_on is same


@pytest.mark.parametrize(
    "broken", [None, True, 5, "on", [], {}, {SWITCH: None}, {SWITCH: float("nan")}]
)
async def test_lead_242_a_broken_note_of_the_switch_claims_nothing(
    house: House, broken: Any
) -> None:
    """What cannot be read from the saved state is unknown, so it is not ours."""
    house.hass.states.async_set(SWITCH, "on")
    car = Car(house.hass, "car", CAR)
    car.restore({"switched_on": broken})
    assert not car.read().left_on


# ----------------------------------------------------------- lead-179, lead-180


@pytest.mark.parametrize("late", [False, True], ids=["just_now", "one_update"])
async def test_lead_179_a_car_whose_plug_report_is_missing_is_named(
    house: House, box: Wallbox, late: bool
) -> None:
    """No order is sent to a plug nobody can read, so the owner reads which car it is."""
    await cheap_night(house, box, soc=30)
    if late:
        box.missing = (PLUG,)
        await house.tick()
    house.hass.states.async_set(PLUG, "unavailable")
    await leave(house, "disabled")
    assert box.said() == []
    assert box.on
    assert notes_told(house) == [message("Test car")]


@pytest.mark.parametrize("seconds", [1, 44])
async def test_lead_180_a_car_that_refused_its_stop_just_before_is_named(
    house: House, box: Wallbox, seconds: int
) -> None:
    """A stop refused under 45 seconds ago did not work, so the car is named."""
    await cheap_night(house, box, soc=30)
    breakable(house)
    await choose(house, "off")
    house.freezer.tick(seconds)
    await leave(house, "disabled")
    assert box.said() == [("off", None)]
    assert box.on
    assert notes_told(house) == [message("Test car")]


async def test_lead_180_a_car_that_took_its_stop_is_not_named(
    house: House, box: Wallbox
) -> None:
    """Control: the same evening with a charger that answers gives no such note."""
    await cheap_night(house, box, soc=30)
    await choose(house, "off")
    await house.tick()
    await leave(house, "disabled")
    assert not box.on
    assert notes_told(house) == []


# --------------------------------------------------------------------- lead-166


def show(hass: HomeAssistant, value: float) -> None:
    """The tank reports this set temperature."""
    old = hass.states.get(TANK)
    assert old
    hass.states.async_set(TANK, old.state, {**old.attributes, "temperature": value})


def sleepy(hass: HomeAssistant) -> None:
    """The tank takes a new temperature, but does not show it."""

    async def silent(_call: ServiceCall) -> None:
        """Nothing is seen of it."""

    hass.services.async_register("water_heater", "set_temperature", silent)


@pytest.mark.parametrize("shows", [True, False])
async def test_lead_166_the_message_goes_when_the_tank_stops_heating_on_sun(
    hass: HomeAssistant, house: House, shows: bool
) -> None:
    """The message goes with the sun, also when the raise never showed.

    A raise that shows after that is still put back to the owner's 60 degrees.
    """
    phone = Mobile(hass)
    add_tank(hass, house)
    if not shows:
        sleepy(hass)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(chosen("loads"), [tank()])
    await house.control()
    await house.minutes(5)
    assert len(told(phone, PUSH_HOT_WATER)) == 1
    assert "hecs_hot_water_tank" not in phone.cleared
    house.pv = 0.0
    await house.minutes(25)
    assert hass.states.is_state(TANK, "off")
    assert setting(hass) == 60
    assert phone.cleared.count("hecs_hot_water_tank") == 1
    assert len(told(phone, PUSH_HOT_WATER)) == 1
    if not shows:
        house.calls.clear()
        show(hass, 70)
        await house.tick()
        assert writes(house) == [60]


async def test_lead_166_an_old_tank_that_shows_the_raise_late_is_put_back(
    hass: HomeAssistant, house: House
) -> None:
    """HECS goes on looking at an old tank for ten minutes, as the raise may show."""
    await sunny(hass, house)
    sleepy(hass)
    await house.control()
    await house.minutes(5)
    assert setting(hass) == 60
    await stop(house)
    attrs = {"temperature": 60, "min_temp": 40, "max_temp": 80}
    hass.states.async_set(OTHER_TANK, "off", attrs)
    edit(house, "tank", entity=OTHER_TANK)
    house.pv = 0.0
    await start_again(house)
    await house.minutes(4)
    house.calls.clear()
    show(hass, 70)
    await house.tick()
    assert writes(house) == [60]
