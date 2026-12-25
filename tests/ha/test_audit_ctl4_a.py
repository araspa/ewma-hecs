# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS leaves behind when it goes, and one wording for one problem."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    ServiceCall,
)
from homeassistant.helpers.event import async_track_state_change_event

from custom_components.hecs import care
from custom_components.hecs.guard import UNTESTED
from custom_components.hecs.inverters import InverterError

from .common import FLAT, FRONIUS, House
from .insight_helpers import notes
from .test_audit_clife2_b import leave
from .test_audit_coord_life import wrap
from .test_audit_ctl_b import settle
from .test_audit_ev2_a import slow_night
from .test_audit_ev_b import Wallbox
from .test_car_limit import LIMIT, LimitCharger, limit, target, writes
from .test_cars import AMPS, POWER, SWITCH, TRACKER, begin, choose
from .test_load_boost import TANK, setting, sunny
from .test_load_boost import writes as heats

SET, HEAT = "input_number.set_value", "water_heater.set_temperature"


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.fixture
async def car(house: House) -> LimitCharger:
    """A car with a charge limit of its own, at 80 %. The battery is full."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    return charger


# ------------------------------------------------------------------- lead-92


async def test_lead_92_health_tells_one_problem_in_one_way(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inverter that stays away for 40 minutes is one line, also in the note."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()

    async def away(*_args: Any) -> None:
        raise InverterError("The inverter is away")

    monkeypatch.setattr(house.hub.inverter, "send", away)
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    line = "The inverter did not take the order: The inverter is away"
    # Nobody pressed the battery test here. That is a second, separate line.
    both = {line, UNTESTED}
    for _ in range(80):
        await house.tick()
        assert set(house.state("sensor", "health").split("; ")) == both
    told = notes(house.hass)["hecs_health"]
    assert {text.removeprefix("- ") for text in told.splitlines()} == both
    assert house.sent() == []


# ------------------------------------------------------------------- lead-97


def meter_answers(house: House, monkeypatch: pytest.MonkeyPatch) -> None:
    """The charger's meter reports again five seconds after the switch went off.

    A minute later the wait of HECS would be over, so a test cannot hang on it.
    """
    monkeypatch.setattr(care, "STOP_SHOWN_S", 30.0, raising=False)

    async def later(event: Event[EventStateChangedData]) -> None:
        state = event.data["new_state"]
        if state is not None and state.state == "off":
            for seconds in (5, 60):
                for _ in range(200):  # HECS goes on in the meantime, and waits
                    await asyncio.sleep(0)
                house.freezer.tick(seconds)
                house.report()

    async_track_state_change_event(house.hass, SWITCH, later)


@pytest.mark.parametrize("gone", ["disabled", "deleted"])
async def test_lead_97_the_owners_current_is_back_when_hecs_goes(
    house: House, box: Wallbox, monkeypatch: pytest.MonkeyPatch, gone: str
) -> None:
    """HECS slowed the charge to 10 A. The charger gets its 32 A back after the stop."""
    await slow_night(house, box)
    meter_answers(house, monkeypatch)
    await leave(house, gone)
    assert not box.on
    assert box.said() == [("off", None), ("amps", 32.0)]
    assert box.amps == 32
    assert notes(house.hass) == {}


async def test_lead_97_the_owners_current_is_back_when_the_car_is_deleted(
    house: House, box: Wallbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A car that is taken out of HECS leaves its charger as the owner had it."""
    await slow_night(house, box)
    meter_answers(house, monkeypatch)
    assert house.entry
    house.hass.config_entries.async_remove_subentry(house.entry, "car")
    await settle(house.hass)
    assert not box.on
    assert box.said() == [("off", None), ("amps", 32.0)]


@pytest.mark.parametrize("meter", ["still_drawing", "silent"])
async def test_lead_97_the_current_never_goes_up_before_the_stop_is_seen(
    house: House, box: Wallbox, monkeypatch: pytest.MonkeyPatch, meter: str
) -> None:
    """A car that may still draw power is not given 32 A in place of 10 A."""
    # No wait at all, because the clock of a test stands still.
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0, raising=False)
    await slow_night(house, box)
    if meter == "still_drawing":
        box.stuck_on = True
        meter_answers(house, monkeypatch)
    await leave(house, "disabled")
    state = house.hass.states.get(POWER)
    assert state
    assert state.state == "2300"  # 10 A at 230 V
    assert box.said() == [("off", None)]
    assert box.amps == 10


async def test_lead_97_a_current_that_stays_low_is_told(
    house: House, box: Wallbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the meter never shows the stop, the owner reads which value to set."""
    # No wait at all, because the clock of a test stands still.
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0, raising=False)
    await slow_night(house, box)
    await leave(house, "disabled")
    assert box.said() == [("off", None)]
    assert owed(house) == [not_put_back("the charger current of Test car (32 A)")]


async def test_lead_97_a_deleted_car_that_stays_slow_is_told(
    house: House, box: Wallbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The note about a deleted car also asks to look at the charging current."""
    # No wait at all, because the clock of a test stands still.
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0, raising=False)
    await slow_night(house, box)
    assert house.entry
    house.hass.config_entries.async_remove_subentry(house.entry, "car")
    await settle(house.hass)
    # Home Assistant does not wait for a task whose own time limit just ended.
    await settle(house.hass)
    assert house.entry.state is ConfigEntryState.LOADED
    assert box.said() == [("off", None)]
    assert notes(house.hass).get("hecs_left_on") == (
        "You deleted or changed Test car in HECS, but HECS could not undo what it had "
        "started there. Please check that it is off, and that its temperature or "
        "charging current is set as you want it."
    )


async def test_lead_97_a_current_the_owner_changed_stays(
    house: House, box: Wallbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Somebody who set the charger to 20 A keeps 20 A when HECS goes."""
    await slow_night(house, box)
    meter_answers(house, monkeypatch)
    house.hass.states.async_set(AMPS, "20", {"min": 5, "max": 32, "step": 1})
    await leave(house, "disabled")
    assert box.said() == [("off", None)]
    assert box.amps == 20


# ------------------------------------------------------------------ lead-113


def owed(house: House) -> list[str]:
    """Every note about a setting that HECS could not put back."""
    return [text for text in notes(house.hass).values() if "put back" in text]


def not_put_back(what: str) -> str:
    """The whole text the owner reads."""
    return f"HECS stopped, but could not put back {what}. Please check it yourself."


async def refuse(_call: ServiceCall) -> None:
    """A device that is there, but takes no new setting."""
    raise ConnectionError("No answer")


@pytest.mark.parametrize("gone", ["disabled", "deleted"])
@pytest.mark.parametrize(
    ("tank", "sent", "left"),
    [("answers", [60], 60), ("refuses", [60], 70), ("unavailable", [], None)],
)
async def test_lead_113_a_tank_that_stays_hot_is_told(
    hass: HomeAssistant,
    house: House,
    gone: str,
    tank: str,
    sent: list[float],
    left: float | None,
) -> None:
    """HECS heated a tank to 70 instead of 60 degrees, and cannot put it back."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert setting(hass) == 70
    house.calls.clear()
    if tank == "refuses":
        wrap(house, HEAT, refuse)
    elif tank == "unavailable":
        hass.states.async_set(TANK, "unavailable")
    await leave(house, gone)
    assert heats(house) == sent
    if left is not None:
        assert setting(hass) == left
    what = "the set temperature of Test tank (60°C)"
    assert owed(house) == ([] if tank == "answers" else [not_put_back(what)])


@pytest.mark.parametrize(
    ("trouble", "sent"),
    [("none", [80.0]), ("refuses", [80.0]), ("unavailable", []), ("away", [])],
)
async def test_lead_113_a_car_limit_that_stays_raised_is_told(
    hass: HomeAssistant,
    house: House,
    car: LimitCharger,
    trouble: str,
    sent: list[float],
) -> None:
    """HECS raised a car's limit from 80 to 95 %, and cannot put it back."""
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, tracker=TRACKER)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert limit(house) == 95
    house.calls.clear()
    if trouble == "refuses":
        wrap(house, SET, refuse)
    elif trouble == "unavailable":
        hass.states.async_set(LIMIT, "unavailable")
    elif trouble == "away":
        hass.states.async_set(TRACKER, "not_home")
    await leave(house, "disabled")
    assert writes(house) == sent
    what = "the charge limit of Test car (80%)"
    assert owed(house) == ([] if trouble == "none" else [not_put_back(what)])


async def test_lead_113_the_note_goes_once_it_was_put_back(
    hass: HomeAssistant, house: House
) -> None:
    """The tank is away when HECS is disabled, and back when HECS is deleted."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    old = hass.states.get(TANK)
    assert old
    house.calls.clear()
    hass.states.async_set(TANK, "unavailable")
    await leave(house, "disabled")
    assert len(owed(house)) == 1
    hass.states.async_set(TANK, old.state, old.attributes)
    house.freezer.tick(600)
    await leave(house, "deleted")
    assert heats(house) == [60]
    assert setting(hass) == 60
    assert owed(house) == []


async def test_lead_113_the_note_goes_when_hecs_is_back(
    hass: HomeAssistant, house: House
) -> None:
    """HECS that is enabled again looks after the tank itself, so the note goes."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    old = hass.states.get(TANK)
    assert old
    hass.states.async_set(TANK, "unavailable")
    await leave(house, "disabled")
    assert len(owed(house)) == 1
    hass.states.async_set(TANK, old.state, old.attributes)
    house.freezer.tick(120)
    house.report()
    assert house.entry
    await hass.config_entries.async_set_disabled_by(house.entry.entry_id, None)
    await settle(hass)
    assert owed(house) == []


async def test_lead_113_a_temperature_the_owner_chose_is_no_news(
    hass: HomeAssistant, house: House
) -> None:
    """Somebody who set the tank to 55 while it was raised is told nothing."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    await house.call(HEAT, TANK, temperature=55)
    house.calls.clear()
    await leave(house, "disabled")
    assert heats(house) == []
    assert setting(hass) == 55
    assert owed(house) == []
