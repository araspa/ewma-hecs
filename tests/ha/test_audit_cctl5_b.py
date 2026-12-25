# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A charge that HECS started on a charger that is saved for two devices."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigSubentry

from .common import House
from .insight_helpers import notes
from .test_audit_cctl3_b import saved
from .test_audit_cctl4_a import LEFT_ON, amps, slowed_car, takes_a_second
from .test_audit_clife3_b import LEFT_CHARGING, STOPPED
from .test_audit_coord_life import ON, start_again, stop
from .test_audit_ev_b import Wallbox, cheap_night
from .test_cars import PLUG, SWITCH

# ------------------------------------------------------------------ lead-195

SHARED_CHARGING = "hecs_shared_charging"
SHARED_NOTE = (
    "HECS was charging Test car, but another car or load in HECS uses the same switch "
    "or sensors. So HECS does not control this charger any more, and it could not undo "
    "what it had started there. Please check that it is off, and that its charging "
    "current is set as you want it."
)


def other_car(**data: Any) -> ConfigSubentry:
    """A second car, as an older version of HECS could save it."""
    names = {"tracker": "device_tracker.other", "switch": "switch.other"}
    return ConfigSubentry(
        data={"name": "Other car", "car_kwh": 60, **names, **data},
        subentry_id="other",
        subentry_type="car",
        title="Other car",
        unique_id=None,
    )


CLASHES = {
    "load_on_its_switch": saved(SWITCH),
    "car_on_its_switch": other_car(switch=SWITCH),
    "car_on_its_plug_sensor": other_car(plugged=PLUG),
}


def add(house: House, other: ConfigSubentry) -> None:
    """HECS finds this device in its settings at the next start."""
    assert house.entry
    house.hass.config_entries.async_add_subentry(house.entry, other)


def told(house: House) -> dict[str, str]:
    """The notes about something that HECS left on."""
    ids = (SHARED_CHARGING, LEFT_CHARGING, LEFT_ON)
    return {k: v for k, v in notes(house.hass).items() if k in ids}


@pytest.mark.parametrize("clash", CLASHES)
async def test_lead_195_a_charge_on_a_charger_used_twice_is_stopped_once(
    house: House, clash: str
) -> None:
    """HECS ends the charge it started when it no longer controls that charger.

    HECS lowered the charger from 32 A to 21 A. So it owes one stop, and then 32 A.
    After that the charger is left alone.
    """
    charger = await slowed_car(house)
    await stop(house)
    add(house, CLASHES[clash])
    takes_a_second(house)
    await start_again(house)
    await house.minutes(5)
    assert house.sent() == [STOPPED, amps(32.0)]
    assert not charger.on
    assert told(house) == {}
    assert "car_car" in house.hub.data.problems  # Health says why it does not charge


async def test_lead_195_a_clash_found_at_a_reload_ends_the_charge_too(
    house: House,
) -> None:
    """The same while HECS runs, and a later reload sends nothing more."""
    charger = await slowed_car(house)
    takes_a_second(house)
    add(house, CLASHES["load_on_its_switch"])
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(3)
    assert house.sent() == [STOPPED, amps(32.0)]
    await house.call(ON, SWITCH)  # the owner charges by hand
    house.calls.clear()
    await stop(house)
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == []
    assert charger.on


async def test_lead_195_control_another_car_with_its_own_charger_changes_nothing(
    house: House,
) -> None:
    """Without a clash the cheap charge of HECS goes on after the start."""
    box = Wallbox(house)
    house.soc = 100
    await box.add()
    await cheap_night(house, box, soc=30)
    await stop(house)
    add(house, other_car())
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == []
    assert box.on


async def test_lead_195_control_a_charge_by_hand_is_left_on(house: House) -> None:
    """The owner switches the charger off and on while HECS is off: it is theirs."""
    charger = await slowed_car(house)
    await stop(house)
    add(house, CLASHES["load_on_its_switch"])
    for service in (STOPPED[0], ON):
        house.freezer.tick(30)
        await house.call(service, SWITCH)
        house.report()
    house.calls.clear()
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == []
    assert charger.on
    assert told(house) == {}


async def test_lead_195_watch_only_sends_nothing_and_tells_once(house: House) -> None:
    """In Watch only HECS commands nothing. The owner reads that the charge goes on."""
    charger = await slowed_car(house)
    await stop(house)
    add(house, CLASHES["load_on_its_switch"])
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await start_again(house)
    await house.minutes(3)
    assert house.written() == []
    assert charger.on
    assert told(house) == {SHARED_CHARGING: SHARED_NOTE}
    persistent_notification.async_dismiss(house.hass, SHARED_CHARGING)
    await stop(house)
    await start_again(house)
    assert told(house) == {}


async def test_lead_195_a_charger_that_cannot_be_read_is_told(house: House) -> None:
    """HECS cannot tell whose charge it is, so it sends nothing and says so."""
    charger = await slowed_car(house)
    await stop(house)
    add(house, CLASHES["load_on_its_switch"])
    usual = house.report

    def silent(seconds: float = 0.0) -> None:
        usual(seconds)
        house.hass.states.async_set(PLUG, "unavailable")

    house.report = silent  # type: ignore[method-assign]
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == []
    assert charger.on
    assert told(house) == {SHARED_CHARGING: SHARED_NOTE}
