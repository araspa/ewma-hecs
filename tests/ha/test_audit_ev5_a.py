# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still owes a charger: a deadline, a stop, a note to its owner."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import Context
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.hecs.coordinator import HecsCoordinator

from .common import House, at
from .insight_helpers import notes
from .test_audit_clife2_b import breakable, charging_car
from .test_audit_coord_life import OFF, ON, start_again, stop
from .test_audit_ctl_b import change, delete
from .test_audit_ev4_a import reload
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


def sure_sun(monkeypatch: pytest.MonkeyPatch) -> None:
    """A day whose sun is sure to fill the battery."""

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


@pytest.fixture
async def night(house: House, monkeypatch: pytest.MonkeyPatch) -> Wallbox:
    """A parked car at 04:53. The coming day fills the home battery."""
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85
    charger = Wallbox(house)
    await charger.add()
    sure_sun(monkeypatch)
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


# ------------------------------------------------------------------ lead-273


async def test_lead_273_a_refused_stop_is_asked_for_again_after_a_reload(
    house: House,
) -> None:
    """A changed setting starts HECS anew while the charger still owes the stop.

    The mode is Off, so nothing else would ever end this charge of HECS.
    """
    charger, down = await refused_stop(house)
    down.clear()
    await reload(house)
    await house.minutes(5)
    assert not charger.on
    assert charger.said()[0] == ("off", None)
    assert [name for name, _ in charger.said()].count("off") == 1


async def test_lead_273_it_asks_no_more_often_than_without_a_reload(
    house: House,
) -> None:
    """The charger never answers. HECS asks twice more, and then says so."""
    charger, _ = await refused_stop(house)
    await reload(house)
    await house.minutes(10)
    assert charger.said() == [("off", None)] * 2
    assert charger.on
    assert house.hub.cars["car"].problem


@pytest.mark.parametrize("case", ["person", "restart", "late", "old_data", "bad_data"])
async def test_lead_273_control_another_charge_is_left_alone(
    house: House, hass_storage: dict[str, Any], case: str
) -> None:
    """HECS stops nothing that it can not tell to be its own charge.

    A person used the switch, or every time of change is new after a full restart,
    or HECS was away for over an hour, or an older HECS saved nothing about this stop.
    """
    charger, down = await refused_stop(house)
    down.clear()
    await stop(house)
    assert house.entry
    saved = hass_storage[f"hecs.{house.entry.entry_id}"]["data"]["cars"]["car"]
    if case == "person":
        house.freezer.tick(20)
        await house.call(OFF, SWITCH)
        house.freezer.tick(20)
        await house.call(ON, SWITCH)
    elif case == "restart":
        house.freezer.tick(20)
        house.hass.states.async_set(SWITCH, "unavailable")
        house.hass.states.async_set(SWITCH, "on")
    elif case == "old_data":
        saved.pop("stopping", None)
        saved.pop("stop_session", None)
    elif case == "bad_data":
        saved["stopping"] = "many"
    house.calls.clear()
    await start_again(house, "2026-06-10T12:30" if case == "late" else None)
    await house.minutes(5)
    assert charger.said() == []
    assert charger.on


async def test_lead_273_control_watch_only_sends_nothing(house: House) -> None:
    """The owner turns on Watch only while the stop is still owed: no more orders."""
    charger, down = await refused_stop(house)
    down.clear()
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.watch_only
    await house.minutes(5)
    assert charger.said() == []
    assert charger.on
