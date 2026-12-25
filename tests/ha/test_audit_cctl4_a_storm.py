# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How long a storm source that fell silent keeps the storm watch on."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .common import FLAT, House
from .test_audit_cctl4_a_clock import saved_guard
from .test_audit_coord_life import start_again, stop
from .test_storm_watch import STORM, WARNINGS


async def storm_seen(hass: HomeAssistant, house: House) -> None:
    """A house whose warning source tells of a storm now."""
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.tick()
    assert house.state("binary_sensor", "storm_watch") == "on"


@pytest.mark.parametrize(
    "restart", [True, pytest.param(False, id="control-no-restart")]
)
async def test_lead_133_a_restart_gives_a_silent_source_no_new_half_day(
    hass: HomeAssistant, house: House, restart: bool
) -> None:
    """A source that fell silent keeps a storm for 12 hours, also over a restart."""
    await storm_seen(hass, house)
    hass.states.async_set(WARNINGS, "unavailable", {})
    await house.tick()
    await house.jump(dt_util.now() + timedelta(hours=11))
    assert house.state("binary_sensor", "storm_watch") == "on"
    if restart:
        await stop(house)
        await start_again(house)
        await house.tick()
        assert house.state("binary_sensor", "storm_watch") == "on"
    # 13 hours and 5 minutes of silence: the half day and the last hour are over.
    await house.jump(dt_util.now() + timedelta(hours=2, minutes=5))
    assert house.state("binary_sensor", "storm_watch") == "off"


async def test_lead_133_a_source_that_ended_its_storm_does_not_get_it_back(
    hass: HomeAssistant, house: House
) -> None:
    """The source said it is over, and is away after the restart. An hour is enough."""
    await storm_seen(hass, house)
    hass.states.async_set(WARNINGS, "0", {})
    await house.tick()
    await stop(house)
    hass.states.async_set(WARNINGS, "unavailable", {})
    await start_again(house)
    assert house.state("binary_sensor", "storm_watch") == "on"
    await house.jump(dt_util.now() + timedelta(minutes=61))
    assert house.state("binary_sensor", "storm_watch") == "off"


@pytest.mark.parametrize("kept", [None, [1], ["soon", STORM], [float("nan"), STORM]])
async def test_lead_133_an_unreadable_time_keeps_the_storm_of_a_silent_source(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any], kept: Any
) -> None:
    """Saved by an older version, or damaged: the source is trusted for 12 hours."""
    await storm_seen(hass, house)
    await stop(house)
    saved = saved_guard(house, hass_storage)["storm"]
    saved.pop("signs", None)
    if kept:
        saved["signs"] = {WARNINGS: kept}
    hass.states.async_set(WARNINGS, "unavailable", {})
    await start_again(house)
    await house.jump(dt_util.now() + timedelta(hours=11))
    assert house.state("binary_sensor", "storm_watch") == "on"
