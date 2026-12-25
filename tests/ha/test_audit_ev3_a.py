# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whose run it is after a stop, a dropout, a restart or a passing limit."""

from __future__ import annotations

import pytest
from homeassistant.core import Context, HomeAssistant
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_clife_a import edit, enable
from .test_audit_coord_life import start_again, stop
from .test_audit_ctl3_b import STOPPED, delete, running
from .test_audit_ctl_b import OTHER
from .test_audit_ev_b import PLACE, Wallbox, cheap_night
from .test_cars import AMPS, LEVEL, PLUG, POWER, choose
from .test_loads import PUMP


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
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
