# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whose run it is after a stop, a dropout, a restart or a passing limit."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.hecs.devices import Car

from . import test_audit_ev_a as whole_restart
from .common import TOU, House
from .insight_helpers import notes
from .test_audit_clife_a import edit, enable
from .test_audit_coord_life import start_again, stop
from .test_audit_ctl3_b import STOPPED, delete, running
from .test_audit_ctl4_a import meter_answers
from .test_audit_ctl_b import OTHER
from .test_audit_ev2_b import TIGHT, Slow, problem
from .test_audit_ev_b import PLACE, Wallbox, cheap_night
from .test_cars import AMPS, LEVEL, PLUG, POWER, SWITCH, begin, choose
from .test_loads import PUMP


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.fixture
async def lasting(house: House) -> whole_restart.Wallbox:
    """A charger that carries on by itself while Home Assistant is not there."""
    charger = whole_restart.Wallbox(house)
    house.soc, charger.soc = 100, 30
    await charger.add()
    return charger


@pytest.fixture
async def slow(house: House) -> Slow:
    """A charger that may set itself lower than it is told."""
    charger = Slow(house)
    house.soc, charger.soc = 100, 30
    await charger.add()
    charger.listen()
    return charger


# --------------------------------------------------------------------- lead-132


def let_go(house: House, change: str) -> None:
    """The owner gives the pump another plug, or deletes it."""
    if change == "deleted":
        delete(house)
    else:
        edit(house, "pump", entity=OTHER)


async def off_and_on(house: House, user: MockUser | None) -> None:
    """The old plug goes off, and a minute later on again."""
    for action in ("turn_off", "turn_on"):
        house.freezer.tick(60)
        await house.hass.services.async_call(
            "input_boolean",
            action,
            {"entity_id": PUMP},
            blocking=True,
            context=Context(user_id=user.id if user else None),
        )


@pytest.mark.parametrize("change", ["another_plug", "deleted"])
async def test_lead_132_an_old_switch_that_a_person_turned_on_is_left(
    hass: HomeAssistant, house: House, hass_admin_user: MockUser, change: str
) -> None:
    """HECS does not turn off an old switch that a person turned on after its stop."""
    await running(house)
    await stop(house)
    let_go(house, change)
    await off_and_on(house, hass_admin_user)
    house.calls.clear()
    await start_again(house)
    await house.minutes(25)
    assert house.sent() == []
    assert hass.states.is_state(PUMP, "on")


async def test_lead_132_a_start_after_our_own_stop_is_left(
    hass: HomeAssistant, house: House
) -> None:
    """Disabled, HECS turned the switch off itself, so a later start is not its own.

    A button on the plug itself has no user, as here.
    """
    await running(house)
    await enable(house, False)
    assert house.sent() == [STOPPED]
    let_go(house, "another_plug")
    house.freezer.tick(60)
    hass.states.async_set(PUMP, "on")
    house.calls.clear()
    house.report()
    await enable(house, True)
    await house.minutes(25)
    assert house.sent() == []
    assert hass.states.is_state(PUMP, "on")


@pytest.mark.parametrize("change", ["another_plug", "deleted"])
async def test_lead_132_a_switch_that_only_dropped_out_is_still_ours(
    hass: HomeAssistant, house: House, change: str
) -> None:
    """Control: a new time of change without a person is no start by a person."""
    await running(house)
    await stop(house)
    let_go(house, change)
    for state in ("unavailable", "on"):
        house.freezer.tick(60)
        hass.states.async_set(PUMP, state)
    await start_again(house)
    await house.minutes(25)
    assert house.sent() == [STOPPED]
    assert hass.states.is_state(PUMP, "off")


# --------------------------------------------------------------------- lead-134


@pytest.mark.parametrize(
    "later",
    [
        (),  # control: all of it comes back at once
        (POWER,),
        (AMPS,),
        (LEVEL,),
        (PLACE,),
        (POWER, AMPS, LEVEL, PLACE),
    ],
)
async def test_lead_134_readings_that_come_back_one_by_one_do_not_lose_our_charge(
    house: House, box: Wallbox, later: tuple[str, ...]
) -> None:
    """A charge HECS started ends at the target when a reading follows its plug late.

    From 75 % to 80 % is 3 kWh, or 3.33 kWh with a tenth lost: 27 minutes at
    7.36 kW. Left alone for an hour the car would reach 86 %.
    """
    await cheap_night(house, box)
    box.missing = (PLUG, POWER, AMPS, LEVEL, PLACE)
    await house.tick()
    box.missing = later
    await house.tick()
    assert box.said() == []  # nothing is sent while the charge is not known again
    box.missing = ()
    await house.minutes(60)
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert box.soc == pytest.approx(80, abs=0.3)


async def test_lead_134_a_power_reading_that_stays_away_ends_our_charge(
    house: House, box: Wallbox
) -> None:
    """Plug and current show our charge again, but nobody measures it: it is stopped."""
    await cheap_night(house, box, soc=30)
    box.missing = (PLUG, POWER, AMPS)
    await house.tick()
    box.missing = (POWER,)
    await house.minutes(3)
    assert box.said() == [("off", None)]
    assert not box.on


@pytest.mark.parametrize("case", ["another_current", "too_long"])
async def test_lead_134_a_late_current_never_claims_another_charge(
    house: House, box: Wallbox, case: str
) -> None:
    """With another current, or none within two minutes, the charge is left alone."""
    await cheap_night(house, box, soc=30)
    box.missing = (PLUG, POWER, AMPS)
    await house.tick()
    box.missing = (AMPS,)
    await house.tick()
    if case == "too_long":
        await house.minutes(3)
    else:
        box.last_amps = 20.0
    box.missing = ()
    await house.tick(2)
    assert not house.hub.cars["car"].control.ours
    await choose(house, "solar")  # with no sun, HECS would stop a charge of its own
    await house.minutes(10)
    assert box.said() == []
    assert box.on


# --------------------------------------------------------------------- lead-135


async def always_on(house: House, box: Any) -> None:
    """The owner's switch is always on, and HECS only sets the current and starts."""
    box.obeys = False
    await house.call("input_boolean.turn_on", SWITCH)
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
    await house.tick()
    box.obeys = True
    await house.minutes(2)
    assert house.hub.cars["car"].control.ours


@pytest.mark.parametrize("late", [0, 4])
async def test_lead_135_our_switch_goes_off_after_a_restart_too(
    house: House, lasting: whole_restart.Wallbox, late: int
) -> None:
    """HECS turns off the switch it turned on, also when it restarted in between."""
    await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
    await house.minutes(3)
    assert lasting.on
    await whole_restart.restart(house, lasting, late=late)
    await house.minutes(2)
    assert house.hub.cars["car"].control.ours
    house.calls.clear()
    lasting.plugged = False
    await house.minutes(3)
    assert lasting.said() == [("off", None)]
    assert not lasting.on


@pytest.mark.parametrize("why", ["always_on", "older_state"])
async def test_lead_135_a_switch_not_known_as_ours_stays_on_after_a_restart(
    house: House,
    lasting: whole_restart.Wallbox,
    monkeypatch: pytest.MonkeyPatch,
    why: str,
) -> None:
    """A switch of the owner, or one saved by an older version, is left on."""
    if why == "always_on":
        await always_on(house, lasting)
    else:
        await begin(house, "2026-06-10T00:30", "cheap", plan=TOU)
        await house.minutes(3)
        dump = Car.dump

        def older(car: Car) -> dict[str, Any]:
            return {key: x for key, x in dump(car).items() if key != "left_on"}

        monkeypatch.setattr(Car, "dump", older)
    await whole_restart.restart(house, lasting)
    await house.minutes(2)
    assert house.hub.cars["car"].control.ours
    house.calls.clear()
    lasting.plugged = False
    await house.minutes(3)
    assert lasting.said() == []
    assert lasting.on


async def no_switch_report(house: House, box: Wallbox) -> None:
    """The switch cannot be read for one update. The car charges on all the while."""
    box.guest_kw = 7.36  # the pretend meter needs this while the switch is unknown
    house.hass.states.async_set(SWITCH, "unavailable")
    await house.tick()
    house.hass.states.async_set(SWITCH, "on")
    box.guest_kw = 0.0
    await house.minutes(1)
    assert house.hub.cars["car"].control.ours
    assert box.said() == []


@pytest.mark.parametrize("ours", [True, False])
async def test_lead_135_a_missing_switch_report_changes_no_owner(
    house: House, box: Wallbox, ours: bool
) -> None:
    """After a short dropout our switch still goes off, and the owner's stays on."""
    if ours:
        await cheap_night(house, box, soc=30)
    else:
        box.soc = 30
        await always_on(house, box)
        house.calls.clear()
    await no_switch_report(house, box)
    box.plugged = False
    await house.minutes(3)
    assert box.said() == ([("off", None)] if ours else [])
    assert box.on is not ours


async def test_lead_135_a_switch_that_a_person_used_is_not_ours_again(
    house: House, box: Wallbox
) -> None:
    """Off after the dropout and then on by hand: that start is not one of HECS."""
    await cheap_night(house, box, soc=30)
    house.hass.states.async_set(SWITCH, "unavailable")
    await house.tick()
    house.hass.states.async_set(SWITCH, "off")
    await house.tick()
    house.hass.states.async_set(SWITCH, "on")
    await house.tick()
    house.calls.clear()
    box.plugged = False
    await house.minutes(3)
    assert box.said() == []
    assert box.on


# --------------------------------------------------------------------- lead-136


async def test_lead_136_the_owners_current_comes_back_after_a_passing_limit(
    house: House, slow: Slow
) -> None:
    """The owner had 32 A. The charger keeps to 16 A for a while, then no longer.

    With 1 kW in use there is room for 21 A, and the charger takes 16 A. With 3.5 kW
    in use HECS sets 10 A. The limit is gone before the charge ends.
    """
    slow.most = 16.0
    house.load, house.battery = 1.0, 0.0
    await begin(house, "2026-06-10T20:00", "now", options=TIGHT)
    await house.minutes(10)
    assert slow.real == 16
    house.load = 3.5
    await house.tick(2)
    assert slow.real == 10
    slow.most = 99.0
    house.calls.clear()
    await choose(house, "off")
    await house.minutes(12)
    assert slow.said() == [("off", None), ("amps", 32.0)]
    assert slow.real == 32


@pytest.mark.parametrize("most", [16.0, 99.0])
async def test_lead_136_the_owners_current_comes_back_when_hecs_is_disabled(
    house: House, slow: Slow, monkeypatch: pytest.MonkeyPatch, most: float
) -> None:
    """Disabled at the charger's own 16 A, HECS asks once for the owner's 32 A."""
    slow.most = 16.0
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(10)
    assert slow.real == 16
    slow.most = most
    house.calls.clear()
    meter_answers(house, monkeypatch)
    await enable(house, False)
    assert slow.said() == [("off", None), ("amps", 32.0)]
    assert slow.real == min(most, 32)
    assert notes(house.hass) == {}


@pytest.mark.parametrize("own", [16.0, 32.0])
async def test_lead_136_no_problem_is_left_when_the_charge_is_over(
    house: House, slow: Slow, own: float
) -> None:
    """A limit of the charger is told while the car charges, and not after that."""
    slow.listen(own)
    slow.most = 16.0
    await begin(house, "2026-06-10T20:00", "now")
    await house.minutes(10)
    assert problem(house) == "The charger does not go above 16 A"
    await choose(house, "off")
    await house.minutes(10)
    assert not slow.on
    assert problem(house) is None
    assert "car_car" not in house.hub.data.problems
