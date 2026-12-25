# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS stops, leaves alone or tells when it goes, or finds on its return."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError

from custom_components.hecs import care

from .common import FLAT, House, at, part
from .insight_helpers import notes
from .test_audit_clife2_b import breakable, charging_car, leave, told
from .test_audit_clife_a import edit, enable
from .test_audit_coord_life import OFF, ON, crash, start_again, stop
from .test_audit_ctl3_b import left_behind
from .test_cars import CAR, PLUG, SWITCH, TRACKER, Charger, begin, choose
from .test_loads import PUMP

GO, HALT = "test_charger.go", "test_charger.halt"


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """A stop that is about to be seen is not waited for: the clock stands still."""
    monkeypatch.setattr(care, "STOP_SHOWN_S", 0.0, raising=False)


# ------------------------------------------------------------------ lead-112


async def actions_only(hass: HomeAssistant, house: House) -> list[bool]:
    """A charger with a start and a stop action, no switch, and HECS charging there.

    While the list it gives back holds something, the charger refuses to stop.
    """
    down: list[bool] = []

    async def listen(call: ServiceCall) -> None:
        if call.service == "halt" and down:
            raise HomeAssistantError("The charger is away")
        hass.states.async_set(PLUG, "charging" if call.service == "go" else "connected")

    hass.services.async_register("test_charger", "go", listen)
    hass.services.async_register("test_charger", "halt", listen)
    house.freezer.move_to(at("2026-06-10T20:00"))
    hass.states.async_set(PLUG, "connected")
    hass.states.async_set(TRACKER, "home")
    data: dict[str, Any] = {
        "name": "Test car",
        "tracker": TRACKER,
        "plugged": PLUG,
        "start_actions": [{"action": GO}],
        "stop_actions": [{"action": HALT}],
        "max_amps": 16,
    }
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", data)])
    await house.control()
    await choose(house, "now")
    await house.minutes(2)
    assert house.sent(GO, HALT) == [(GO, {})]
    house.calls.clear()
    return down


def ten_minutes_later(hass: HomeAssistant, house: House) -> None:
    """Time passes, and the car and its charger report the same as before."""
    house.freezer.tick(600)
    for entity in (PLUG, TRACKER):
        state = hass.states.get(entity)
        assert state is not None
        hass.states.async_set(entity, state.state)


async def test_lead_112_a_charge_by_hand_after_the_stop_goes_on(
    hass: HomeAssistant, house: House
) -> None:
    """HECS stops its charge when disabled. One started by hand later is not its own."""
    await actions_only(hass, house)
    await leave(house, "disabled")
    assert house.sent(GO, HALT) == [(HALT, {})]
    ten_minutes_later(hass, house)
    await house.call(GO)  # the owner, in the app of the charger
    ten_minutes_later(hass, house)
    await leave(house, "deleted")
    assert house.sent(GO, HALT) == [(HALT, {}), (GO, {})]
    assert hass.states.is_state(PLUG, "charging")
    assert told(house) == []


async def test_lead_112_control_a_stop_that_failed_is_sent_at_the_delete(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """The charger was away when HECS was disabled, so its charge still has to stop."""
    down = await actions_only(hass, house)
    down.append(True)
    await leave(house, "disabled")
    assert hass.states.is_state(PLUG, "charging")
    assert "The charger is away" in caplog.text
    caplog.clear()
    down.clear()
    ten_minutes_later(hass, house)
    await leave(house, "deleted")
    assert house.sent(GO, HALT) == [(HALT, {}), (HALT, {})]
    assert hass.states.is_state(PLUG, "connected")
    assert told(house) == []


# ------------------------------------------------------------------ lead-106

LEFT_CHARGING = "hecs_left_charging"
STARTED = (ON, {"entity_id": SWITCH})
STOPPED = (OFF, {"entity_id": SWITCH})


def shows(house: House, entity: str, value: str) -> None:
    """From now on this entity says this, whatever the charger does."""
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        house.hass.states.async_set(entity, value)

    house.report = report  # type: ignore[method-assign]


def drop_car(house: House) -> None:
    """The owner deletes the car while HECS does not run."""
    assert house.entry
    assert house.hass.config_entries.async_remove_subentry(house.entry, "car")


def add_load(house: House) -> None:
    """The old charger switch now belongs to a new load."""
    assert house.entry
    data = {"name": "Test fan", "kind": "other", "entity": SWITCH, "kw": 1.0}
    house.hass.config_entries.async_add_subentry(
        house.entry,
        ConfigSubentry(
            data=MappingProxyType(data),
            subentry_id="fan",
            subentry_type="load",
            title="Test fan",
            unique_id=None,
        ),
    )


@pytest.mark.parametrize("change", ["deleted", "another_charger"])
async def test_lead_106_a_charge_at_the_old_charger_is_stopped_once(
    house: House, change: str
) -> None:
    """The car is deleted, or gets another charger, while HECS does not run."""
    charger = await charging_car(house)
    await stop(house)
    if change == "deleted":
        drop_car(house)
    else:
        edit(house, "car", switch="input_boolean.other_charger")
    await start_again(house)
    await house.minutes(2)
    assert house.sent() == [STOPPED]
    assert not charger.on
    # From here on it is a switch like any other in the house.
    await house.call(ON, SWITCH)
    await house.minutes(10)
    assert house.sent() == [STOPPED, STARTED]
    assert LEFT_CHARGING not in notes(house.hass)


async def test_lead_106_control_the_same_car_goes_on_charging(house: House) -> None:
    """Nothing was changed, so HECS takes its own charge back and does not stop it."""
    charger = await charging_car(house)
    await stop(house)
    await start_again(house)
    await house.minutes(3)
    assert house.sent(ON, OFF) == []
    assert charger.on
    assert house.hub.cars["car"].control.ours
    assert LEFT_CHARGING not in notes(house.hass)


@pytest.mark.parametrize(
    "why", ["by_hand", "again_by_hand", "new_load", "away", "off_already"]
)
async def test_lead_106_a_charge_that_is_not_ours_to_stop_is_left(
    house: House, why: str
) -> None:
    """Nothing is sent, and nothing told, when no charge of HECS was left behind."""
    if why == "by_hand":
        charger = Charger(house)
        house.soc = 100
        await charger.add()
        await begin(house, "2026-06-10T11:00", "off")
        await house.call(ON, SWITCH)
        await house.minutes(3)
        house.calls.clear()
    else:
        await charging_car(house)
    await stop(house)
    drop_car(house)
    house.freezer.tick(60)
    if why == "again_by_hand":  # off, and on again
        house.hass.states.async_set(SWITCH, "off")
        house.hass.states.async_set(SWITCH, "on")
    elif why == "new_load":
        add_load(house)
    elif why == "away":
        shows(house, CAR["tracker"], "not_home")
    elif why == "off_already":
        house.hass.states.async_set(SWITCH, "off")
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == []
    assert LEFT_CHARGING not in notes(house.hass)


@pytest.mark.parametrize("why", ["watch_only", "no_plug_report", "refused"])
async def test_lead_106_a_charge_that_was_not_stopped_is_told(
    house: House, why: str
) -> None:
    """Watching only, not sure whose charge it is, or refused: the owner is told."""
    charger = await charging_car(house)
    await stop(house)
    drop_car(house)
    if why == "watch_only":
        assert house.entry
        house.hass.config_entries.async_update_entry(
            house.entry, options={**house.entry.options, "watch_only": True}
        )
    elif why == "no_plug_report":
        shows(house, PLUG, "unavailable")
    else:
        breakable(house)
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == ([STOPPED] if why == "refused" else [])
    assert charger.on
    assert notes(house.hass)[LEFT_CHARGING] == (
        f"You deleted or changed the car at {SWITCH} in HECS while HECS was charging "
        "it. HECS did not stop that charge. Please check that it is off."
    )


# ------------------------------------------------------------------- lead-85


async def test_lead_85_a_crash_does_not_forget_the_old_switch(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The power fails while HECS still waits for the plug of a load it left on."""
    await left_behind(house)
    await enable(house, True)
    await house.minutes(2)
    await house.hub.async_save()  # as it does every 15 minutes
    await crash(house, hass_storage)
    await start_again(house)
    await house.minutes(2)
    assert house.sent() == []
    house.hass.states.async_set(PUMP, "on")
    await house.minutes(3)
    assert house.sent() == [(OFF, {"entity_id": PUMP})]
