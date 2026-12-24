# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cars: a plug report that goes missing, a cable pulled out, standby power."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs.core.ev import CarCommand
from custom_components.hecs.devices import Car

from .common import TOU, House, at, part
from .test_cars import AMPS, CAR, LEVEL, PLUG, POWER, SWITCH, Charger, begin, choose

PLACE = CAR["tracker"]


class Wallbox(Charger):
    """A charger whose switch stays on without a car, and whose reports can fail."""

    place = "home"
    missing: tuple[str, ...] = ()
    standby_w = 0
    guest_kw = 0.0  # another car on the same charger
    last_amps = 32.0

    @property
    def amps(self) -> float:
        """What the charger is set to, also while nobody can read it."""
        state = self.house.hass.states.get(AMPS)
        if state and state.state != "unavailable":
            self.last_amps = float(state.state)
        return self.last_amps

    def _report(self, seconds: float = 0.0) -> None:
        super()._report(seconds)
        put = self.house.hass.states.async_set
        put(PLACE, self.place)
        watts = max(self.kw(), self.guest_kw) * 1000 or self.standby_w
        put(POWER, str(round(watts)), {"unit_of_measurement": "W"})
        put(AMPS, str(self.amps), {"min": 5, "max": 32, "step": 1})
        for entity in self.missing:
            put(entity, "unavailable")


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


async def cheap_night(house: House, box: Wallbox, soc: float = 75) -> None:
    """HECS charges the car at 32 A on cheap power, target 80 %."""
    box.soc = soc
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
    await house.minutes(3)
    assert box.said() == [("amps", 32.0), ("on", None)]
    house.calls.clear()


# ------------------------------------------------------------------------- ev-02


@pytest.mark.parametrize(
    "missing",
    [
        (),  # control: nothing goes missing
        (PLUG,),
        (PLUG, POWER, AMPS),  # the charger drops off the network
        (PLUG, POWER, PLACE, LEVEL),  # the car's own integration does
    ],
)
async def test_ev_02_a_missing_plug_report_does_not_lose_our_charge(
    house: House, box: Wallbox, missing: tuple[str, ...]
) -> None:
    """A charge HECS started ends at the target, also after a short gap.

    From 75 % to 80 % is 3 kWh, or 3.33 kWh with a tenth lost: 27 minutes at
    7.36 kW. Left alone for an hour the car would reach 86 %.
    """
    await cheap_night(house, box)
    box.missing = missing
    await house.tick()
    assert box.said() == []  # nothing is sent while the plug is unknown
    box.missing = ()
    await house.minutes(60)
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert box.soc == pytest.approx(80, abs=0.3)


@pytest.mark.parametrize("case", ["too_long", "current", "unplugged"])
async def test_ev_02_a_gap_never_claims_another_charge(
    house: House, box: Wallbox, case: str
) -> None:
    """After a longer gap, or with other settings, the charge is left alone."""
    await cheap_night(house, box, soc=60)
    box.missing = (PLUG,)
    if case == "current":
        house.hass.states.async_set(AMPS, "20", {"min": 5, "max": 32, "step": 1})
    if case == "unplugged":
        box.plugged = False  # the meter still shows that no power flows
    await house.minutes(3 if case == "too_long" else 1)
    box.missing, box.plugged = (), True
    house.hass.states.async_set(SWITCH, "on")
    await house.tick()
    assert not house.hub.cars["car"].control.ours
    await choose(house, "solar")  # with no sun, HECS would stop a charge of its own
    await house.minutes(10)
    assert box.said() == []
    assert box.on


async def test_ev_02_a_stop_is_repeated_after_a_plug_gap(
    house: House, box: Wallbox
) -> None:
    """A stop the charger did not carry out is asked for again after the gap."""
    refuse = True

    async def turn_off(call: ServiceCall) -> None:
        if refuse:
            raise HomeAssistantError("No answer")
        house.hass.states.async_set(SWITCH, "off")

    await cheap_night(house, box)
    house.hass.services.async_register("input_boolean", "turn_off", turn_off)
    await choose(house, "off")
    await house.tick()
    assert box.said() == [("off", None)]
    refuse = False
    box.missing = (PLUG,)
    await house.tick()
    assert box.said() == [("off", None)]
    box.missing = ()
    await house.minutes(2)
    assert box.said() == [("off", None), ("off", None), ("amps", 32.0)]
    assert not box.on


async def test_ev_02_a_stop_due_as_the_plug_goes_missing_is_sent_later(
    house: House, box: Wallbox
) -> None:
    """A stop that could not be sent for want of a plug report is not forgotten."""
    await cheap_night(house, box)
    vehicle = house.hub.cars["car"]
    vehicle.mode, vehicle.control.ours = "off", False
    vehicle.command = CarCommand(False, 0, "Charged to 80%")
    house.hass.states.async_set(PLUG, "unavailable")
    await vehicle.apply(house.freezer().timestamp(), None)
    assert box.said() == []
    await house.minutes(2)
    assert box.said() == [("off", None), ("amps", 32.0)]


@pytest.mark.parametrize("missing", [PLUG, PLACE])
async def test_ev_02_a_gap_does_not_end_charge_now(
    house: House, box: Wallbox, missing: str
) -> None:
    """Charge now is the owner's own ask, and one missing report does not cancel it."""
    await begin(house, "2026-06-10T20:00")
    await house.call("button.press", house.entity("button", "car_charge_now"))
    await house.minutes(2)
    assert box.on
    box.missing = (missing,)
    await house.tick()
    box.missing = ()
    await house.minutes(10)
    assert house.state("select", "car_car_mode") == "now"
    assert box.on


# ------------------------------------------------------------------------- ev-03


async def test_ev_03_the_switch_goes_off_when_the_cable_comes_out(
    house: House, box: Wallbox
) -> None:
    """HECS turns off the switch it turned on once the car is unplugged at home."""
    await cheap_night(house, box, soc=30)
    box.plugged = False
    await house.minutes(3)
    assert box.said() == [("off", None)]
    box.place = "not_home"
    await house.minutes(3)
    await house.jump(at("2026-06-10T17:00"))  # the dear hours
    box.place = "home"
    await house.minutes(2)
    box.plugged = True
    await house.minutes(5)
    assert box.soc < 40  # it did not charge at the dear price
    assert box.said() == [("off", None)]


async def test_ev_03_a_car_that_left_at_once_is_dealt_with_on_return(
    house: House, box: Wallbox
) -> None:
    """Nothing is sent while the car is away; the switch goes off when it is back."""
    await cheap_night(house, box, soc=30)
    box.plugged, box.place = False, "not_home"
    await house.minutes(5)
    assert box.said() == []
    box.place = "home"
    await house.minutes(2)
    assert box.said() == [("off", None)]


@pytest.mark.parametrize(
    "case", ["person", "again", "already_on", "control_off", "guest"]
)
async def test_ev_03_only_our_own_switch_is_turned_off(
    house: House, box: Wallbox, case: str
) -> None:
    """A switch a person turned on, another car's charge, and Control off: no stop."""
    if case == "already_on":
        box.obeys = False
        await house.call("input_boolean.turn_on", SWITCH)  # always on here
        await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
        await house.tick()
        box.obeys = True
        await house.minutes(2)
    elif case == "person":
        await begin(house, "2026-06-10T12:00", "cheap", plan=TOU)
        await house.call("input_boolean.turn_on", SWITCH)
        await house.minutes(2)
    elif case == "again":  # within a minute of our start
        await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
        await house.minutes(1)
        assert box.on
        await house.call("input_boolean.turn_off", SWITCH)
        await house.call("input_boolean.turn_on", SWITCH)
    else:
        await cheap_night(house, box, soc=30)
    house.calls.clear()
    if case == "control_off":
        box.plugged, box.place = False, "not_home"
        await house.minutes(1)
        await house.control(False)
        house.calls.clear()
        box.place = "home"
    if case == "guest":
        box.guest_kw = 7.0
    box.plugged = False
    await house.minutes(5)
    assert box.said() == []
    assert box.on


async def test_ev_03_a_switch_that_does_not_obey_is_asked_three_times(
    house: House, box: Wallbox
) -> None:
    """A refused stop is asked for again, and then the charger is left alone."""

    async def refuse(call: ServiceCall) -> None:
        raise HomeAssistantError("No answer")

    await cheap_night(house, box, soc=30)
    house.hass.services.async_register("input_boolean", "turn_off", refuse)
    box.plugged = False
    await house.minutes(10)
    assert box.said() == [("off", None)] * 3


# ------------------------------------------------------------------------- ev-08


@pytest.mark.parametrize("standby_w", [0, 4, 290])
async def test_ev_08_standby_power_does_not_keep_the_low_current(
    house: House, box: Wallbox, standby_w: int
) -> None:
    """After the car stopped, the owner's 32 A comes back, with standby power too."""
    box.standby_w = standby_w
    house.pv, house.load = 4.0, 0.5
    await begin(house, "2026-06-10T11:00")
    await house.minutes(6)
    assert box.on
    assert box.amps == 15  # 3.5 kW at 230 V
    house.pv = 0.3
    await house.minutes(10)
    assert not box.on
    assert box.amps == 32


async def test_ev_08_a_slow_charge_is_not_a_stop(house: House, box: Wallbox) -> None:
    """While the car still draws charging power, the current is left as it is."""
    await begin(house, "2026-06-10T12:00", "now", options={"import_limit": 4})
    await house.minutes(2)
    before = box.amps
    assert before < 32
    box.standby_w = 400
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(10)
    assert not box.on
    assert box.amps == before


# ------------------------------------------------------------------------- ev-11


@pytest.mark.parametrize(
    ("word", "cable"),
    [
        ("Preparing", True),
        ("Finishing", True),
        ("SuspendedEV", True),  # control
        ("awaiting_start", True),
        ("Ready to charge", True),
        ("completed", True),
        ("Paused", True),
        ("Not connected", False),
        ("Not plugged in", False),
        ("EV Disconnected", False),
        ("Disconnected", False),  # control
        ("Faulted", None),  # controls: these say nothing about the cable
        ("Reserved", None),
        ("unavailable", None),
    ],
)
async def test_ev_11_the_chargers_status_text_works_as_plug_sensor(
    hass: HomeAssistant, word: str, cable: bool | None
) -> None:
    """The status text says whether the cable is in, or that HECS cannot tell."""
    hass.states.async_set(PLACE, "home")
    hass.states.async_set(PLUG, word)
    hass.states.async_set(POWER, "0", {"unit_of_measurement": "W"})
    hass.states.async_set(LEVEL, "50", {"unit_of_measurement": "%"})
    car = Car(hass, "car", CAR)
    state = car.read(1000.0)
    assert state.plugged is cable
    assert car.can_start is (cable is True)


# ------------------------------------------------------------------------- ev-12


async def two_cars(house: House, box: Wallbox, error: Exception, act: bool) -> None:
    """Charge now for two cars. The first one's charger answers with this error."""
    put = house.hass.states.async_set

    def report(seconds: float = 0.0) -> None:
        box._report(seconds)
        put("device_tracker.other", "home")
        put("binary_sensor.other_plug", "on")

    house.report = report

    async def turn_on(call: ServiceCall) -> None:
        entity = call.data["entity_id"]
        entity = entity if isinstance(entity, str) else entity[0]
        if entity != SWITCH or act:
            put(entity, "on")
        if entity == SWITCH:
            raise error

    house.freezer.move_to(at("2026-06-10T20:00"))
    put("input_boolean.other", "off")
    other = {
        "name": "Other",
        "tracker": "device_tracker.other",
        "plugged": "binary_sensor.other_plug",
        "switch": "input_boolean.other",
        "max_amps": 16,
    }
    house.hass.services.async_register("input_boolean", "turn_on", turn_on)
    await house.start(
        {"plan": TOU},
        [part("car", "car", "Test car", CAR), part("car", "other", "Other", other)],
    )
    await house.control()
    for car in ("car", "other"):
        house.hub.cars[car].charge_now()
    house.calls.clear()


ERRORS = [HomeAssistantError("No"), TimeoutError(), aiohttp.ClientError("lost")]


@pytest.mark.parametrize("error", ERRORS, ids=lambda e: type(e).__name__)
async def test_ev_12_one_silent_charger_does_not_stop_the_rest(
    house: House, box: Wallbox, error: Exception
) -> None:
    """The failure is shown for that car, and the other car starts at once."""
    await two_cars(house, box, error, act=False)
    await house.tick()
    assert house.hub.last_update_success
    assert house.hass.states.is_state("input_boolean.other", "on")
    problem = house.hub.cars["car"].problem or ""
    assert problem.startswith("Could not reach the charger: ")
    assert not problem.endswith(": ")
    assert house.hub.cars["other"].problem is None


@pytest.mark.parametrize("error", ERRORS[1:], ids=lambda e: type(e).__name__)
async def test_ev_12_a_start_without_an_answer_is_still_ours(
    house: House, box: Wallbox, error: Exception
) -> None:
    """A start that was carried out without an answer still ends at the target.

    From 78 % to 80 % is 1.33 kWh with a tenth lost, 11 minutes at 7.36 kW.
    """
    box.soc = 78
    await two_cars(house, box, error, act=True)
    await house.tick()
    assert house.hub.last_update_success
    assert box.on
    await house.minutes(40)
    assert box.soc == pytest.approx(80, abs=0.3)
    assert not box.on


async def test_ev_12_a_silent_load_does_not_stop_the_update(house: House) -> None:
    """A load whose switch does not answer shows it, and HECS goes on."""

    async def turn_on(call: ServiceCall) -> None:
        raise TimeoutError

    house.freezer.move_to(at("2026-06-10T11:00"))
    house.hass.states.async_set("input_boolean.test_pump", "off")
    house.hass.services.async_register("input_boolean", "turn_on", turn_on)
    data: dict[str, Any] = {
        "name": "Pump",
        "kind": "other",
        "entity": "input_boolean.test_pump",
        "kw": 1.0,
    }
    await house.start({"plan": TOU}, [part("load", "pump", "Pump", data)])
    await house.control()
    pump = house.hub.loads["pump"]
    pump.command = type(pump.command)(True, "Testing")
    await pump.apply(None)
    assert pump.problem == "Could not switch it: no answer"
