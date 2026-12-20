# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The day-long trial of control."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs.guard import (
    CONTROL_ON,
    NO_INVERTER_TRIAL,
    NO_TRIAL,
    TRIAL_RUNNING,
    WATCH_ONLY,
)

from .common import FLAT, FRONIUS, House


def notes(hass: HomeAssistant) -> dict[str, str]:
    """The notifications on screen in Home Assistant."""
    return {
        key: value["message"]
        for key, value in persistent_notification._async_get_or_create_notifications(
            hass
        ).items()
    }


async def press(house: House, key: str) -> None:
    """Press one of the HECS buttons."""
    await house.call("button.press", house.entity("button", key))


async def ready(house: House, options: dict[str, object] | None = None) -> None:
    """A dark house using a little power, with an inverter HECS can steer."""
    house.load = 1.0
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT, **(options or {})})
    await house.tick(2)


def control(house: House) -> str:
    """The Control switch."""
    return house.state("switch", "control")


async def test_trial_tests_first_then_runs_a_day(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    assert house.state("sensor", "trial_ends") == "unknown"
    await press(house, "try_control")
    assert house.state("sensor", "control_test") == "running"
    assert control(house) == "off"
    await house.minutes(15)
    assert house.state("sensor", "control_test") == "passed"
    assert control(house) == "on"
    ends = dt_util.parse_datetime(house.state("sensor", "trial_ends"))
    assert ends is not None
    assert timedelta(hours=23.5) < ends - dt_util.utcnow() <= timedelta(hours=24)
    # A restart keeps the trial and its end.
    assert house.entry is not None
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert control(house) == "on"
    assert house.state("sensor", "trial_ends") == ends.isoformat()
    await house.jump(ends - timedelta(minutes=1))
    assert control(house) == "on"
    await house.minutes(2)
    assert control(house) == "off"
    assert house.state("sensor", "trial_ends") == "unknown"
    text = notes(hass)["hecs_trial"]
    assert text.startswith("The trial of control is over and Control is off again.")
    assert "Turn Control on to keep it." in text
    assert "The battery did not follow 0 times." in text


async def test_a_trial_after_a_passed_test_starts_at_once(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await press(house, "test_control")
    await house.minutes(15)
    await press(house, "try_control")
    assert control(house) == "on"
    with pytest.raises(HomeAssistantError, match=CONTROL_ON):
        await press(house, "try_control")
    await press(house, "end_trial")
    assert control(house) == "off"
    assert "over" in notes(hass)["hecs_trial"]


async def test_turning_control_off_ends_the_trial_quietly(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await press(house, "test_control")
    await house.minutes(15)
    await press(house, "try_control")
    await house.control(on=False)
    await house.tick()
    assert house.state("sensor", "trial_ends") == "unknown"
    assert "hecs_trial" not in notes(hass)
    with pytest.raises(HomeAssistantError, match=NO_TRIAL):
        await press(house, "end_trial")


async def test_turning_control_on_keeps_it_on(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await press(house, "test_control")
    await house.minutes(15)
    await press(house, "try_control")
    await house.control(on=True)
    await house.jump(dt_util.now() + timedelta(hours=25))
    assert control(house) == "on"
    assert "hecs_trial" not in notes(hass)


async def test_trial_refusals(hass: HomeAssistant, house: House) -> None:
    await house.start({"plan": FLAT})
    with pytest.raises(HomeAssistantError, match=NO_INVERTER_TRIAL):
        await press(house, "try_control")
    with pytest.raises(HomeAssistantError, match=NO_TRIAL):
        await press(house, "end_trial")


async def test_watch_only_refuses_a_trial(hass: HomeAssistant, house: House) -> None:
    await ready(house, {"watch_only": True})
    with pytest.raises(HomeAssistantError, match="watch only"):
        await press(house, "try_control")
    assert WATCH_ONLY.startswith("HECS is set to watch only.")
    assert house.sent() == []


async def test_a_second_trial_is_refused_while_one_waits(
    hass: HomeAssistant, house: House
) -> None:
    await ready(house)
    await press(house, "try_control")
    with pytest.raises(HomeAssistantError, match=TRIAL_RUNNING):
        await press(house, "try_control")
    await press(house, "end_trial")
    await house.minutes(15)
    assert control(house) == "off"
