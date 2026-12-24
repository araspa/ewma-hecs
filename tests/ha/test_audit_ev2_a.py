# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A charger or load that fails half-way, or in a way nobody foresaw."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.core.ev import CarCommand

from .common import CHARGING, FLAT, FRONIUS, TOU, House, at, part
from .test_audit_ev_b import Wallbox, cheap_night
from .test_cars import AMPS, CAR, SWITCH, begin, choose
from .test_loads import PUMP, Air, add_pump, air, device, pump, sunny

ON, OFF = "input_boolean.turn_on", "input_boolean.turn_off"
LOGGER = "custom_components.hecs.devices"

# The first one is the control: HECS has always handled it.
ERRORS = [HomeAssistantError("No"), ConnectionError("lost"), RuntimeError("broken")]
each_error = pytest.mark.parametrize("error", ERRORS, ids=lambda e: type(e).__name__)


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


def broken(
    house: House, name: str, entity: str, error: BaseException, *, act: bool = False
) -> None:
    """From now on this action fails for one entity. With act it works all the same."""
    domain, _, service = name.partition(".")

    async def handler(call: ServiceCall) -> None:
        ids = call.data["entity_id"]
        ids = [ids] if isinstance(ids, str) else ids
        for item in ids:
            if (item != entity or act) and service.startswith("turn_"):
                house.hass.states.async_set(item, service.removeprefix("turn_"))
        if entity in ids:
            raise error

    house.hass.services.async_register(domain, service, handler)


async def slow_night(house: House, box: Wallbox) -> None:
    """HECS charges at 10 A. The owner had the charger at 32 A.

    Of the 6 kW the house may buy, 3.5 kW is in use. The 2.5 kW left is 10.9 A at
    230 V, rounded down to 10 A.
    """
    house.load, house.battery, box.soc = 3.5, 0.0, 30
    limits = {"import_limit": 6, "has_battery": False}
    await begin(house, "2026-06-10T20:00", "now", options=limits)
    await house.minutes(3)
    assert box.said() == [("amps", 10.0), ("on", None)]
    house.calls.clear()


# --------------------------------------------------- life-05, life-06 and lead-39


@each_error
async def test_life_05_a_broken_charger_does_not_keep_the_pump_on(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """Disabling HECS stops all it started, also when one stop fails."""
    house.hass.states.async_set(PUMP, "off")
    broken(house, ON, "input_boolean.none", error)  # both can be switched on
    house.freezer.move_to(at("2026-06-10T00:30"))
    await house.start({"plan": TOU}, [part("car", "car", "Test car", CAR), pump()])
    await house.control()
    await choose(house, "cheap")
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=300)
    await house.minutes(3)
    assert box.on
    assert house.hass.states.is_state(PUMP, "on")
    broken(house, OFF, SWITCH, error)
    house.calls.clear()
    assert house.entry
    await house.hass.config_entries.async_set_disabled_by(
        house.entry.entry_id, ConfigEntryDisabler.USER
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    caplog.clear()
    assert house.sent() == [(OFF, {"entity_id": SWITCH}), (OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    assert house.entry.state is ConfigEntryState.NOT_LOADED


@each_error
async def test_life_06_a_broken_load_does_not_stop_the_rest(
    house: House, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """A load that cannot be switched shows it, and the battery keeps its order."""
    await add_pump(house)
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT}, [pump()])
    await house.control()
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.minutes(5)
    assert house.mode == CHARGING
    broken(house, ON, PUMP, error)
    house.calls.clear()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(6)
    caplog.clear()
    assert house.hub.last_update_success
    assert house.mode == CHARGING
    assert house.state("sensor", "house_power") != "unavailable"
    assert house.hub.data.problems["load_pump"] == (
        f"Test pump: Could not switch it: {error}"
    )


@each_error
async def test_lead_39_a_current_that_cannot_be_lowered_ends_the_charge(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """A charge that must slow down but cannot is stopped, whatever the error was."""
    await cheap_night(house, box, soc=30)  # at 32 A
    broken(house, "input_number.set_value", AMPS, error)
    car = house.hub.cars["car"]
    car.command = CarCommand(True, 10, "Less room")
    await house.hub._send(car, car.apply(house.freezer().timestamp(), None))
    caplog.clear()
    assert box.said() == [("amps", 10.0), ("off", None)]
    assert not box.on
    assert car.problem == f"Could not reach the charger: {error}"


@pytest.mark.parametrize("error", ERRORS[1:], ids=lambda e: type(e).__name__)
async def test_life_06_a_start_that_worked_in_spite_of_an_error_is_ours(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """A car that did start still stops at its target.

    From 78 % to 80 % is 1.33 kWh with a tenth lost, 11 minutes at 7.36 kW.
    """
    box.soc = 78
    house.freezer.move_to(at("2026-06-10T00:30"))
    await house.start({"plan": TOU}, [part("car", "car", "Test car", CAR)])
    await house.control()
    broken(house, ON, SWITCH, error, act=True)
    await choose(house, "cheap")
    await house.tick()
    caplog.clear()
    assert box.on
    await house.minutes(20)
    assert box.soc == pytest.approx(80, abs=0.3)
    assert not box.on


@each_error
async def test_life_06_a_start_that_never_worked_is_given_up(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """A failed start is never taken for a charge, and it is tried three times."""
    house.freezer.move_to(at("2026-06-10T00:30"))
    await house.start({"plan": TOU}, [part("car", "car", "Test car", CAR)])
    await house.control()
    broken(house, ON, SWITCH, error)
    await choose(house, "cheap")
    await house.minutes(15)
    caplog.clear()
    assert [what for what, _ in box.said()].count("on") == 3
    car = house.hub.cars["car"]
    assert not car.control.ours
    assert car.problem == "The car did not start charging when asked"
    house.calls.clear()
    await house.call("input_boolean.toggle", SWITCH)  # the owner's own charge now
    assert box.on
    await choose(house, "solar")  # no sun, so HECS would stop a charge of its own
    await house.minutes(10)
    assert box.on
    assert ("off", None) not in box.said()


@each_error
async def test_life_06_an_unplugged_car_with_a_broken_switch(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """A switch that cannot be turned off after the cable came out is shown."""
    await cheap_night(house, box, soc=30)
    broken(house, OFF, SWITCH, error)
    box.plugged = False
    await house.tick()
    caplog.clear()
    assert house.hub.last_update_success
    assert box.said() == [("off", None)]
    problem = house.hub.cars["car"].problem
    assert problem == f"Could not reach the charger: {error}"


@each_error
async def test_life_06_a_current_that_cannot_be_put_back_is_told(
    house: House, box: Wallbox, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """When the owner's own current cannot be put back, the car and the log say so."""
    await slow_night(house, box)
    broken(house, "input_number.set_value", AMPS, error)
    await choose(house, "off")
    await house.tick(3)  # one try so far, the next is 90 seconds after it
    lines = [r.getMessage() for r in caplog.records if r.name == LOGGER]
    caplog.clear()
    assert house.hub.last_update_success
    assert box.said() == [("off", None), ("amps", 32.0)]
    problem = f"Could not reset the charger current: {error}"
    assert house.hub.cars["car"].problem == problem
    assert lines == [f"Test car: {problem}"]


@pytest.mark.parametrize(
    ("error", "problem", "traces"),
    [
        (HomeAssistantError(), "no answer", 0),
        (OSError(), "no answer", 0),
        (RuntimeError(), "RuntimeError", 1),
    ],
    ids=["refused", "lost", "unforeseen"],
)
async def test_life_06_an_unforeseen_error_is_logged_in_full_once(
    house: House,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    problem: str,
    traces: int,
) -> None:
    """Every failed command is in the log, and a possible mistake in full, once."""
    await add_pump(house)
    await house.start(parts=[pump()])
    broken(house, ON, PUMP, error)
    load = house.hub.loads["pump"]
    load.command = type(load.command)(True, "Testing")
    caplog.clear()
    for _ in range(3):
        await house.hub._send(load, load.apply(None))
    ours = [r for r in caplog.records if r.name == LOGGER]
    caplog.clear()
    assert load.problem == f"Could not switch it: {problem}"
    assert len(ours) == 3
    assert all(r.levelno >= logging.WARNING for r in ours)
    assert sum(r.exc_info is not None for r in ours) == traces


async def test_life_06_a_cancelled_command_stays_cancelled(house: House) -> None:
    """Home Assistant can still end an update that is under way."""
    await add_pump(house)
    await house.start(parts=[pump()])
    broken(house, ON, PUMP, asyncio.CancelledError())
    load = house.hub.loads["pump"]
    load.command = type(load.command)(True, "Testing")
    with pytest.raises(asyncio.CancelledError):
        await load.apply(None)
    assert load.problem is None


# ----------------------------------------------------------------------- lead-48


def refuse(house: House, unit: Air, service: str, error: Exception) -> None:
    """From now on the air conditioner hears this action and answers with an error."""

    async def handler(call: ServiceCall) -> None:
        data = {k: v for k, v in call.data.items() if k != "entity_id"}
        unit.calls.append((call.service, data))
        raise error

    house.hass.services.async_register("climate", service, handler)


async def warm_room(house: House, sky: Any) -> Air:
    """An air conditioner in a room of 29 degrees, with no weather forecast."""
    unit = await sunny(house, sky)
    house.pv, sky.status = 0.0, 500
    unit.current = 29.0
    unit.show()
    await house.start(parts=[air()])
    await house.control()
    return unit


COOL = ("set_hvac_mode", {"hvac_mode": "cool"})
COOL_TO = ("set_temperature", {"temperature": 22.0})
STOP = ("set_hvac_mode", {"hvac_mode": "off"})


@pytest.mark.parametrize("error", [None, *ERRORS, TimeoutError()], ids=repr)
async def test_lead_48_a_start_without_its_temperature_still_ends(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture, error: Exception | None
) -> None:
    """HECS turns off the air conditioner it turned on, also after half a start."""
    unit = await warm_room(house, sky)
    if error:
        refuse(house, unit, "set_temperature", error)
    await house.call("hecs.run_load", device_id=device(house, "air"), minutes=20)
    await house.minutes(5)
    caplog.clear()
    assert unit.calls == [COOL, COOL_TO]
    status = house.state("sensor", "air_load_status")
    problem = house.hub.data.problems.get("load_air")
    await house.minutes(17)
    assert unit.calls == [COOL, COOL_TO, STOP]
    assert status == "Running because you asked"
    if error:
        why = str(error) or "no answer"
        assert problem == f"Test air: Could not set its temperature: {why}"
    else:
        assert problem is None


async def test_lead_48_disabling_hecs_ends_half_a_start(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """Disabling HECS stops the air conditioner that it could only half start."""
    unit = await warm_room(house, sky)
    refuse(house, unit, "set_temperature", HomeAssistantError("No"))
    await house.call("hecs.run_load", device_id=device(house, "air"), minutes=60)
    await house.minutes(2)
    caplog.clear()
    unit.calls.clear()
    assert house.entry
    await house.hass.config_entries.async_set_disabled_by(
        house.entry.entry_id, ConfigEntryDisabler.USER
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert unit.calls == [STOP]


async def test_lead_48_a_mode_that_was_refused_claims_nothing(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """When the start itself was refused, a person's own start is left alone."""
    unit = await warm_room(house, sky)
    refuse(house, unit, "set_hvac_mode", HomeAssistantError("No"))
    await house.call("hecs.run_load", device_id=device(house, "air"), minutes=1)
    await house.minutes(2)
    caplog.clear()
    assert COOL_TO not in unit.calls
    assert not house.hub.loads["air"].control.ours
    unit.calls.clear()
    unit.mode = "cool"  # by hand, on the unit itself
    unit.show()
    await house.minutes(15)
    assert unit.calls == []


UNSURE = [TimeoutError(), ConnectionError("lost"), RuntimeError("broken")]


async def run_pump(house: House, minutes: int) -> None:
    """Run now on a pump, with no sun and nothing else that wants it on."""
    house.freezer.move_to(at("2026-06-10T20:00"))
    await house.start(parts=[pump()])
    await house.control()
    house.calls.clear()
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=minutes)


@pytest.mark.parametrize("error", UNSURE, ids=lambda e: type(e).__name__)
async def test_lead_48_a_pump_that_started_in_spite_of_an_error_is_ours(
    house: House, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """HECS turns off what it turned on, also when the start gave no clear answer."""
    await add_pump(house)
    broken(house, ON, PUMP, error, act=True)
    await run_pump(house, 20)
    await house.minutes(10)
    caplog.clear()
    assert house.hass.states.is_state(PUMP, "on")
    problems = dict(house.hub.data.problems)
    await house.minutes(12)
    assert house.sent() == [(ON, {"entity_id": PUMP}), (OFF, {"entity_id": PUMP})]
    assert house.hass.states.is_state(PUMP, "off")
    assert "load_pump" not in problems  # it was running, so nothing was wrong


@pytest.mark.parametrize("error", [ERRORS[0], *UNSURE], ids=lambda e: type(e).__name__)
async def test_lead_48_a_pump_that_never_started_is_not_claimed(
    house: House, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """After a start that came to nothing, a person's own start is left alone."""
    await add_pump(house)
    broken(house, ON, PUMP, error)
    await run_pump(house, 1)
    await house.minutes(5)
    caplog.clear()
    assert not house.hub.loads["pump"].control.ours
    house.calls.clear()
    await house.call("input_boolean.toggle", PUMP)
    await house.minutes(20)
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


# ----------------------------------------------------------------------- lead-49


class Setting:
    """The current setting of a charger that can refuse, or show a value late."""

    def __init__(self, house: House) -> None:
        """Take over the action that sets it."""
        self.house = house
        self.refusals = 0
        self.late: float | None = None
        self.show_late = False
        house.hass.services.async_register("input_number", "set_value", self._set)

    async def _set(self, call: ServiceCall) -> None:
        if self.refusals:
            self.refusals -= 1
            raise HomeAssistantError("Busy")
        if self.show_late:
            self.late = call.data["value"]
        else:
            self.put(call.data["value"])

    def put(self, amps: float) -> None:
        """Show this setting."""
        limits = {"min": 5, "max": 32, "step": 1}
        self.house.hass.states.async_set(AMPS, str(float(amps)), limits)


@pytest.mark.parametrize("refusals", [0, 1])
async def test_lead_49_a_failed_put_back_is_tried_again(
    house: House, box: Wallbox, refusals: int
) -> None:
    """The charger gets the owner's 32 A back, also when the first write fails."""
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = refusals
    await choose(house, "off")
    await house.minutes(12)
    assert box.amps == 32
    assert box.said() == [("off", None)] + [("amps", 32.0)] * (refusals + 1)
    assert house.hub.cars["car"].problem is None


async def test_lead_49_the_owner_is_told_until_it_works(
    house: House, box: Wallbox
) -> None:
    """Three tries 90 seconds apart, then one every ten minutes, and a message.

    Tries at 0, 1.5 and 3 minutes, then at 13 and 23: five in the first 25 minutes.
    """
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 5
    await choose(house, "off")
    await house.minutes(25)
    problem = "Test car: Could not reset the charger current: Busy"
    assert house.hub.data.problems["car_car"] == problem
    assert box.said() == [("off", None)] + [("amps", 32.0)] * 5
    assert box.amps == 10
    await house.minutes(10)
    assert box.amps == 32
    assert box.said() == [("off", None)] + [("amps", 32.0)] * 6
    assert "car_car" not in house.hub.data.problems


async def test_lead_49_a_new_charge_keeps_the_owners_own_current(
    house: House, box: Wallbox
) -> None:
    """The 10 A that HECS set is never taken for the owner's own setting."""
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 1
    await choose(house, "off")
    await house.tick(3)  # one try so far, the next is 90 seconds after it
    assert box.said() == [("off", None), ("amps", 32.0)]
    await choose(house, "now")
    await house.minutes(3)
    assert box.on
    await choose(house, "off")
    await house.minutes(3)
    assert not box.on
    assert box.amps == 32


async def test_lead_49_a_value_shown_late_is_not_sent_again(
    house: House, box: Wallbox
) -> None:
    """A charger that shows its new current a little later has done what was asked."""
    await slow_night(house, box)
    setting = Setting(house)
    setting.show_late = True
    await choose(house, "off")
    await house.tick(3)  # one try so far, the next is 90 seconds after it
    assert setting.late == 32
    setting.put(32)
    await house.minutes(5)
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert house.hub.cars["car"].problem is None


async def test_lead_49_a_persons_own_current_is_left_alone(
    house: House, box: Wallbox
) -> None:
    """Somebody who sets 20 A after a failed write keeps 20 A."""
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 1
    await choose(house, "off")
    await house.tick(3)  # one try so far, the next is 90 seconds after it
    setting.put(20)
    await house.minutes(12)
    assert box.amps == 20
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert house.hub.cars["car"].problem is None


async def test_lead_49_an_unknown_current_is_not_a_changed_one(
    house: House, box: Wallbox
) -> None:
    """A setting that cannot be read for a moment is waited for, not given up."""
    await slow_night(house, box)
    await choose(house, "off")
    box.missing = (AMPS,)
    await house.minutes(2)
    box.missing = ()
    await house.minutes(3)
    assert box.amps == 32
    assert box.said() == [("off", None), ("amps", 32.0)]


async def test_lead_49_nothing_is_sent_after_the_cable_came_out(
    house: House, box: Wallbox
) -> None:
    """A charger without the car is not told anything more."""
    await slow_night(house, box)
    setting = Setting(house)
    setting.refusals = 5
    await choose(house, "off")
    await house.tick(3)  # one try so far, the next is 90 seconds after it
    box.plugged = False
    await house.minutes(5)
    assert box.said() == [("off", None), ("amps", 32.0)]
