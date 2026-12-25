# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A charger switch that showed off for a moment while HECS still owes it a stop."""

from __future__ import annotations

import pytest
from homeassistant.core import Context, ServiceCall
from pytest_homeassistant_custom_component.common import MockUser

from .common import House
from .test_audit_cctl7_a import deaf
from .test_audit_coord_life import OFF
from .test_audit_ev4_a import reload
from .test_cars import POWER, SWITCH, Charger, begin, choose

STOP = (OFF, {"entity_id": SWITCH})
STILL_DRAWS = "Charger still drawing power after stop requests"
CHARGES, IDLE, UNKNOWN = "3500", "0", "unavailable"


async def owes_a_stop(house: House, *, metered: bool = True) -> None:
    """HECS charges the car, the owner picks Off, and the first order does nothing."""
    house.soc, house.pv = 100, 4.0
    charger = Charger(house)
    await charger.add()
    await begin(
        house, "2026-06-10T11:00", "solar", **({} if metered else {"power": None})
    )
    await house.minutes(8)
    car = house.hub.cars["car"]
    assert car.control.ours
    assert charger.on
    deaf(house, SWITCH)
    house.calls.clear()
    await choose(house, "off")
    if not house.sent(OFF):
        await house.tick()
    assert house.sent() == [STOP]
    assert car.stopping
    house.calls.clear()


def meter(house: House, seconds: float, value: str) -> None:
    """So many seconds later, the car's own power meter reports this."""
    house.freezer.tick(seconds)
    house.hass.states.async_set(POWER, value, {"unit_of_measurement": "W"})


def switch(
    house: House, seconds: float, value: str, user: MockUser | None = None
) -> None:
    """So many seconds later, the switch shows this. A user may stand behind it."""
    house.freezer.tick(seconds)
    context = Context(user_id=user.id) if user else None
    house.hass.states.async_set(SWITCH, value, context=context)


@pytest.mark.parametrize(
    ("by_user", "shown", "same_charge"),
    [
        pytest.param(False, CHARGES, True, id="nobody-charging"),
        pytest.param(False, IDLE, False, id="nobody-idle"),
        pytest.param(False, UNKNOWN, False, id="nobody-unknown"),
        pytest.param(False, None, False, id="nobody-no_meter"),
        pytest.param(True, CHARGES, False, id="user-charging"),
        pytest.param(True, IDLE, False, id="user-idle"),
        pytest.param(True, UNKNOWN, False, id="user-unknown"),
        pytest.param(True, None, False, id="user-no_meter"),
    ],
)
async def test_lead_329_the_meter_tells_whether_it_is_still_the_same_charge(
    house: House,
    hass_admin_user: MockUser,
    by_user: bool,
    shown: str | None,
    same_charge: bool,
) -> None:
    """The switch shows off for 18 seconds, and then on again.

    Only a meter that kept showing the charge, with no user behind the start, says that
    it is still the charge that HECS has to end. HECS then asks twice more and says so.
    Any other start is somebody else's, and HECS sends it nothing.
    """
    await owes_a_stop(house, metered=shown is not None)
    switch(house, 2, "off")
    for _ in range(2):
        meter(house, 8, shown or CHARGES)
    switch(house, 2, "on", hass_admin_user if by_user else None)
    await house.minutes(5)
    assert house.sent() == ([STOP, STOP] if same_charge else [])
    assert house.hub.cars["car"].problem == (STILL_DRAWS if same_charge else None)


async def test_lead_329_the_stop_is_still_owed_after_a_reload(house: House) -> None:
    """The same moment of off, and then a changed setting starts HECS anew."""
    await owes_a_stop(house)
    switch(house, 2, "off")
    for _ in range(2):
        meter(house, 8, CHARGES)
    switch(house, 2, "on")
    await reload(house)
    await house.minutes(5)
    assert house.sent()[:1] == [STOP]


async def test_lead_329_two_such_moments_are_still_the_same_charge(
    house: House,
) -> None:
    """The switch is off for 18 seconds, on, away for a moment, and on again."""
    await owes_a_stop(house)
    switch(house, 2, "off")
    for _ in range(2):
        meter(house, 8, CHARGES)
    switch(house, 2, "on")
    switch(house, 2, "unavailable")
    switch(house, 2, "on")
    await house.minutes(5)
    assert house.sent() == [STOP, STOP]


async def test_lead_329_each_order_that_only_showed_is_asked_for_again(
    house: House,
) -> None:
    """The switch shows off at every order, and on again 14 seconds later.

    The charger never carries one out. After the first, HECS asks twice more and then
    says that the car still charges.
    """
    await owes_a_stop(house)

    async def only_shown(_call: ServiceCall) -> None:
        house.hass.states.async_set(SWITCH, "off")

    house.hass.services.async_register("input_boolean", "turn_off", only_shown)
    switch(house, 2, "off")
    for _ in range(10):
        if house.hass.states.is_state(SWITCH, "off"):
            meter(house, 12, CHARGES)
            switch(house, 2, "on")
        await house.tick()
    assert house.sent() == [STOP, STOP]
    assert house.hub.cars["car"].problem == STILL_DRAWS


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(
            [(switch, 2, "off"), (meter, 3, CHARGES), (switch, 2, "on")],
            id="slow_meter",
        ),
        pytest.param(
            [
                (switch, 2, "off"),
                (meter, 12, CHARGES),
                (switch, 2, "on"),
                (meter, 2, IDLE),
                (meter, 5, CHARGES),
            ],
            id="very_slow_meter",
        ),
        pytest.param(
            [
                (meter, 2, IDLE),
                (meter, 5, CHARGES),
                (switch, 2, "off"),
                (meter, 12, CHARGES),
                (switch, 2, "on"),
            ],
            id="slow_switch",
        ),
        pytest.param(
            [
                (switch, 2, "off"),
                (meter, 4, IDLE),
                (meter, 12, CHARGES),
                (switch, 2, "on"),
            ],
            id="started_before_the_switch_shows_it",
        ),
        pytest.param(
            [
                (switch, 2, "off"),
                (meter, 4, UNKNOWN),
                (meter, 12, CHARGES),
                (switch, 2, "on"),
            ],
            id="meter_was_away",
        ),
        pytest.param(
            [
                (switch, 2, "off"),
                (switch, 5, "on"),
                (meter, 12, CHARGES),
                (switch, 2, "unavailable"),
                (switch, 2, "on"),
            ],
            id="away_after_a_new_start",
        ),
    ],
)
async def test_lead_329_control_a_new_charge_is_left_alone(
    house: House, steps: list[tuple[object, float, str]]
) -> None:
    """Somebody stopped this charge and started a new one, with a button on the charger.

    The meter or the switch is slow, or was away, so the meter is no proof.
    """
    await owes_a_stop(house)
    for show, seconds, value in steps:
        assert callable(show)
        show(house, seconds, value)
    await house.minutes(5)
    assert house.sent() == []
    assert house.hub.cars["car"].problem is None


async def test_lead_329_control_a_user_start_stays_theirs_when_the_switch_was_away(
    house: House, hass_admin_user: MockUser
) -> None:
    """A user switched it on, and the switch was away for a moment after that."""
    await owes_a_stop(house)
    switch(house, 2, "off")
    meter(house, 12, CHARGES)
    switch(house, 2, "on", hass_admin_user)
    meter(house, 2, CHARGES)
    switch(house, 2, "unavailable")
    switch(house, 2, "on")
    await house.minutes(5)
    assert house.sent() == []


@pytest.mark.parametrize(
    "ours", [True, False], ids=["same_charge", "control-new_charge"]
)
async def test_lead_334_a_stop_is_still_owed_when_hecs_is_deleted(
    house: House, ours: bool
) -> None:
    """The switch shows off for 18 seconds and then on, and the owner deletes HECS.

    HECS asks once more for the stop of its own charge. A new charge is left alone.
    """
    await owes_a_stop(house)
    switch(house, 2, "off")
    for _ in range(2):
        meter(house, 8, CHARGES if ours else IDLE)
    switch(house, 2, "on")
    meter(house, 50, CHARGES)  # the charger had its time for the first order
    assert await house.hass.config_entries.async_remove(house.entry.entry_id)
    await house.hass.async_block_till_done()
    assert house.sent()[:1] == ([STOP] if ours else [])
