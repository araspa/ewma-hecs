# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still owes a charger: a deadline, a stop, a note to its owner."""

from __future__ import annotations

import pytest
from homeassistant.core import Context
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.hecs.coordinator import HecsCoordinator

from .common import House, at
from .insight_helpers import notes
from .test_audit_clife2_b import breakable, charging_car
from .test_audit_coord_life import OFF, ON
from .test_audit_ctl_b import change, delete
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, LEVEL, PLUG, POWER, SWITCH, Charger, choose
from .test_morning_transfer import setup_hub

EVERYTHING = (PLUG, POWER, AMPS)
LEFT_ON = "hecs_left_on"


def left(name: str) -> str:
    """The whole text the owner reads about something HECS left behind."""
    return (
        f"You deleted or changed {name} in HECS, but HECS could not undo what it had "
        "started there. Please check that it is off, and that its temperature or "
        "charging current is set as you want it."
    )


@pytest.fixture
async def night(house: House, monkeypatch: pytest.MonkeyPatch) -> Wallbox:
    """A parked car at 04:53, and a day whose sun is sure to fill the battery."""
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85
    charger = Wallbox(house)
    await charger.add()

    def forecast(_hub: HecsCoordinator) -> dict[int, float]:
        start = int(dt_util.now().timestamp()) // 1800 * 1800
        return {
            ts: 2.5
            if 6 <= dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour < 17
            else 0.0
            for ts in range(start, start + 48 * 3600, 1800)
        }

    monkeypatch.setattr(HecsCoordinator, "solar_slots", forecast)
    monkeypatch.setattr(HecsCoordinator, "expected_load", lambda _hub, _when: 0.5)
    return charger


# ------------------------------------------------------------------ lead-277


@pytest.mark.parametrize("late", [(), (POWER,), (LEVEL,), (AMPS,)])
async def test_lead_277_a_late_reading_does_not_lose_the_deadline(
    house: House, night: Wallbox, late: tuple[str, ...]
) -> None:
    """A top-up from the battery still ends at 05:00 when a reading comes back late.

    The charger is away for one update at 04:58:30. At 04:59:00 its plug is back and
    one other reading is not. The control case has every reading back at once.
    """
    await setup_hub(house)
    await house.minutes(3)
    assert night.on
    assert house.hub._morning_active == "car"
    house.calls.clear()
    night.missing = EVERYTHING
    await house.tick()
    night.missing = late
    await house.tick()
    night.missing = ()
    await house.minutes(1)
    assert dt_util.now().hour == 5
    assert not night.on
    assert night.said() == [("off", None)]
    assert house.hub._morning_active is None


async def test_lead_277_control_a_pulled_cable_ends_the_top_up(
    house: House, night: Wallbox
) -> None:
    """A plug that is known to be out is no short break: the top-up is over."""
    await setup_hub(house)
    await house.minutes(3)
    house.calls.clear()
    night.missing = (POWER,)
    night.plugged = False
    await house.tick()
    night.missing = ()
    await house.tick()
    assert house.hub._morning_active is None
    assert night.said()[0] == ("off", None)
    assert not night.on


# ------------------------------------------------------------------ lead-272


async def refused_stop(house: House) -> tuple[Charger, list[bool]]:
    """HECS charges the car, the owner picks Off, and the charger does not answer."""
    charger = await charging_car(house)
    down = breakable(house)
    await choose(house, "off")
    await house.tick()
    assert charger.said() == [("off", None)]
    assert charger.on
    house.calls.clear()
    return charger, down


async def leave_charger(house: House, how: str) -> None:
    """The owner deletes the car, or gives it another charger."""
    if how == "deleted":
        await delete(house, "car")
    else:
        await change(house, "car", switch="switch.another_charger")


@pytest.mark.parametrize("how", ["deleted", "another_switch"])
async def test_lead_272_a_stop_still_owed_is_asked_for_before_hecs_lets_go(
    house: House, how: str
) -> None:
    """The charger answers again as the car is deleted, so HECS stops its charge."""
    charger, down = await refused_stop(house)
    down.clear()
    await leave_charger(house, how)
    await house.minutes(5)
    assert charger.said() == [("off", None)]
    assert not charger.on
    assert LEFT_ON not in notes(house.hass)


@pytest.mark.parametrize("how", ["deleted", "another_switch"])
async def test_lead_272_a_charge_that_cannot_be_stopped_is_told(
    house: House, how: str
) -> None:
    """The charger still does not answer: one last try, and the owner reads it."""
    charger, _ = await refused_stop(house)
    await leave_charger(house, how)
    await house.minutes(5)
    assert charger.said() == [("off", None)]
    assert charger.on
    assert notes(house.hass)[LEFT_ON] == left("Test car")


async def test_lead_272_control_a_new_charge_of_a_person_goes_on(
    house: House, hass_admin_user: MockUser
) -> None:
    """Somebody switched the charger off and on again: that charge is theirs."""
    charger, down = await refused_stop(house)
    down.clear()
    house.freezer.tick(5)
    person = Context(user_id=hass_admin_user.id)
    for name in (OFF, ON):
        domain, service = name.split(".")
        await house.hass.services.async_call(
            domain, service, {"entity_id": SWITCH}, blocking=True, context=person
        )
    house.calls.clear()
    await delete(house, "car")
    await house.minutes(5)
    assert charger.said() == []
    assert charger.on
    assert LEFT_ON not in notes(house.hass)


async def test_lead_272_control_a_stopped_charge_is_left(house: House) -> None:
    """The charger took the stop, so there is nothing left to send or to tell."""
    charger = await charging_car(house)
    await choose(house, "off")
    await house.minutes(2)
    assert not charger.on
    house.calls.clear()
    await delete(house, "car")
    await house.minutes(5)
    assert charger.said() == []
    assert LEFT_ON not in notes(house.hass)
