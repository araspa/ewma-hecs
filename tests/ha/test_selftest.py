# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The battery test: what it sends, when it refuses, and a restart in the middle."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs.guard import (
    CHANGED_NOTE,
    NO_INVERTER,
    NO_TEST,
    UNTESTED,
    fingerprint,
)

from .common import (
    CHARGE_POWER,
    CHARGING,
    FLAT,
    FRONIUS,
    HOLDING,
    MODE,
    NORMAL,
    House,
)


def notes(hass: HomeAssistant) -> dict[str, str]:
    """The notifications on screen in Home Assistant."""
    return {
        key: value["message"]
        for key, value in persistent_notification._async_get_or_create_notifications(
            hass
        ).items()
    }


def modes(house: House) -> list[str]:
    """The modes sent to the inverter, in order."""
    return [
        c[1]["option"]
        for c in house.sent("input_select.select_option")
        if c[1].get("entity_id") in (MODE, [MODE])
    ]


async def press(house: House, key: str) -> None:
    """Press one of the HECS buttons."""
    await house.call("button.press", house.entity("button", key))


async def ready(house: House, options: dict[str, Any] | None = None) -> None:
    """A dark house using a little power, with an inverter HECS can steer."""
    house.load = 1.0
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, **(options or {})})
    await house.tick(2)


async def test_the_test_holds_charges_and_lets_go(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    assert house.state("sensor", "control_test") == "not_run"
    assert house.sent() == []
    await press(house, "test_control")
    assert house.state("sensor", "control_test") == "running"
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "passed"
    # Each step starts from a short rest at normal, to read the battery alone.
    assert modes(house) == [HOLDING, NORMAL, CHARGING, NORMAL]
    assert house.mode == NORMAL
    assert any(
        c[1].get("value") == 1000 and c[1].get("entity_id") in (CHARGE_POWER,)
        for c in house.sent("input_number.set_value")
    )
    attrs = house.attributes("sensor", "control_test")
    assert attrs["summary"] == "Passed: hold and charge worked."
    assert [s["mode"] for s in attrs["steps"]] == ["hold", "charge"]
    assert attrs["finished"]
    # Control is still off, so nothing more is sent.
    count = len(house.sent())
    await house.minutes(30)
    assert len(house.sent()) == count


async def test_the_test_is_refused_without_an_inverter(
    hass: HomeAssistant, house: House
) -> None:
    await house.start({"plan": FLAT})
    with pytest.raises(HomeAssistantError, match=NO_INVERTER):
        await press(house, "test_control")
    with pytest.raises(HomeAssistantError, match=NO_TEST):
        await press(house, "stop_test")
    assert house.sent() == []


async def test_stop_puts_the_battery_back(hass: HomeAssistant, house: House) -> None:
    await ready(house)
    await press(house, "test_control")
    await house.minutes(1)
    assert house.mode == HOLDING
    await press(house, "stop_test")
    await house.minutes(2)
    assert house.mode == NORMAL
    assert house.state("sensor", "control_test") == "unclear"
    assert "stopped" in house.attributes("sensor", "control_test")["steps"][0]["note"]


async def test_watch_only_refuses_the_test(hass: HomeAssistant, house: House) -> None:
    # Watch only never writes to the inverter, and a test would.
    await ready(house, {"watch_only": True})
    await house.minutes(20)
    with pytest.raises(HomeAssistantError, match="watch only"):
        await press(house, "test_control")
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "not_run"
    assert house.sent() == []


async def test_a_restart_mid_test_ends_it_safely(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await press(house, "test_control")
    await house.minutes(1)
    assert house.mode == HOLDING
    assert house.entry is not None
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(3)
    assert house.mode == NORMAL
    assert house.state("sensor", "control_test") == "unclear"
    assert "restart" in house.attributes("sensor", "control_test")["steps"][0]["note"]


async def test_control_on_without_a_passed_test_is_said(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await house.tick()
    # Control is off: nothing to say.
    assert "untested" not in house.hub.data.problems
    await house.control()
    await house.tick()
    assert house.hub.data.problems["untested"] == UNTESTED
    # A reminder, not a fault: the problem sensor stays off.
    assert house.state("binary_sensor", "problem") == "off"
    assert UNTESTED == (
        "The battery control has not been tested. Press Test the battery control."
    )
    # The usual alerts path says it once it has lasted half an hour.
    await house.minutes(31)
    assert UNTESTED in notes(hass)["hecs_health"]
    # It never blocks control: HECS still steers the battery.
    assert house.hub.control
    # Not said while the test runs, and gone once it passes.
    await press(house, "test_control")
    await house.tick()
    assert "untested" not in house.hub.data.problems
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "passed"
    assert "untested" not in house.hub.data.problems
    await house.control(on=False)
    await house.control()
    await house.tick()
    assert "untested" not in house.hub.data.problems


async def test_a_failed_test_keeps_the_alert(hass: HomeAssistant, house: House) -> None:
    await ready(house)
    house.obeys = False
    await press(house, "test_control")
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "failed"
    summary = house.attributes("sensor", "control_test")["summary"]
    assert summary.startswith("Failed: the battery did not ")
    assert modes(house)[-1] == NORMAL
    await house.control()
    await house.tick()
    assert house.hub.data.problems["untested"] == UNTESTED


async def test_the_test_is_not_learned_as_the_battery_charging(house: House) -> None:
    """While the test moves the battery, and five minutes after, the taper learns nothing."""
    await ready(house)
    hub = house.hub
    await press(house, "test_control")
    await house.minutes(1)
    now = dt_util.utcnow().timestamp()
    assert hub.foresight.free(now) is False
    assert hub.foresight.free(now + 299) is False


async def test_a_new_inverter_setup_needs_a_new_test(
    hass: HomeAssistant, house: House
) -> None:
    """A pass proves the settings it ran on, not the ones set up after it."""
    await ready(house)
    await press(house, "test_control")
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "passed"
    await house.control()
    # The same settings after a restart: the pass still counts.
    await hass.config_entries.async_reload(house.entry.entry_id)
    await house.tick(2)
    assert house.hub.control
    assert house.state("sensor", "control_test") == "passed"
    # The battery meter read the other way round now: test again.
    entry = house.entry
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "battery_flip": True}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await house.tick(2)
    assert house.state("sensor", "control_test") == "not_run"
    assert notes(hass)["hecs_untested"] == CHANGED_NOTE


async def test_a_new_setup_with_control_off_asks_nothing(
    hass: HomeAssistant, house: House
) -> None:
    """With control off no test can matter yet: the result resets, quietly."""
    await ready(house)
    await press(house, "test_control")
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "passed"
    assert not house.hub.control
    entry = house.entry
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "battery_flip": True}
    )
    await hass.config_entries.async_reload(entry.entry_id)
    await house.tick(2)
    assert house.state("sensor", "control_test") == "not_run"
    assert "hecs_untested" not in notes(hass)


def test_the_settings_fingerprint_never_breaks() -> None:
    """Odd saved settings still give a fingerprint, and the same one each time."""
    odd = {"inverter_roles": {1: "a", "b": 2}, "host": None}
    first = fingerprint(odd)
    assert first == fingerprint(dict(odd))
    assert len(first) == 16
    assert fingerprint({"host": "x"}) != fingerprint({"host": "y"})
    # Settings the test does not prove leave the fingerprint alone.
    assert fingerprint({"host": "x", "reserve": 20}) == fingerprint({"host": "x"})


def test_a_change_of_direct_inverter_invalidates_the_pass() -> None:
    link = {"driver": "solax", "unit": 1, "host": "inverter.local", "port": 502}
    before = fingerprint({"links": [link]})
    assert before != fingerprint({"links": [{**link, "unit": 2}]})
    assert before == fingerprint({"links": [{**link, "password": "changed"}]})
