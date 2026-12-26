# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery test that is cancelled because the meters went away."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .common import FLAT, FRONIUS, GRID, HOLDING, NORMAL, House
from .test_trial import control, notes, press


async def test_lead_104_a_cancelled_battery_test_is_not_shown_as_running(
    hass: HomeAssistant, house: House
) -> None:
    """While the meters are away the sensor says that the test could not be judged.

    A trial that waited for the test does not start, and the owner reads that.
    """
    house.load = 1.0
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.tick(2)
    await press(house, "try_control")
    await house.minutes(1)
    assert house.mode == HOLDING
    assert house.state("sensor", "control_test") == "running"
    real = house.report

    def lost(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(GRID, "unavailable")

    house.report = lost  # type: ignore[method-assign]
    house.calls.clear()
    await house.minutes(3)
    assert [(name, data["option"]) for name, data in house.sent()] == [
        ("input_select.select_option", NORMAL)
    ]
    assert house.mode == NORMAL
    summary = house.attributes("sensor", "control_test")["summary"]
    assert summary == "The test was stopped."
    assert house.state("sensor", "control_test") == "unclear"
    assert notes(hass)["hecs_trial"] == (
        "The battery test did not pass, so the trial did not start. "
        "The test was stopped."
    )
    # The meters come back: nothing more is sent, and the test does not go on.
    house.report = real  # type: ignore[method-assign]
    house.calls.clear()
    await house.minutes(5)
    assert house.state("sensor", "control_test") == "unclear"
    assert house.sent() == []
    assert not house.hub.guard.selftest.active
    assert control(house) == "off"


async def test_lead_104_a_restart_with_the_meters_away_still_lets_go(
    hass: HomeAssistant, house: House
) -> None:
    """A test cut short by a restart ends, and the battery goes back, also blind."""
    house.load = 1.0
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.tick(2)
    await press(house, "test_control")
    await house.minutes(1)
    assert house.mode == HOLDING
    real = house.report

    def lost(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(GRID, "unavailable")

    house.report = lost  # type: ignore[method-assign]
    house.report()
    assert house.entry is not None
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(15)
    assert house.mode == NORMAL
    assert house.state("sensor", "control_test") == "unclear"
