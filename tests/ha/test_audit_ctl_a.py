# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS writes, and does not write, when things change under its hands."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN

from .common import FLAT, House
from .test_curtail import LIMIT, limits, sunny
from .test_storm_watch import STORM, WARNINGS, WEATHER, Forecast

# ---------------------------------------------------------------- export limit


async def test_control_10_control_off_leaves_a_hand_change_alone(
    hass: HomeAssistant, house: House
) -> None:
    """A limit the owner changed is never written again when Control goes off."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    # HECS saved 5000 and set 0. The owner sets 3000, then turns Control off.
    await house.call("input_number.set_value", LIMIT, value=3000)
    await house.control(on=False)
    await house.minutes(10)
    assert limits(house) == [0.0, 3000.0]
    state = hass.states.get(LIMIT)
    assert state is not None
    assert float(state.state) == 3000


async def test_planner_02_stopping_leaves_a_hand_change_alone(
    hass: HomeAssistant, house: House
) -> None:
    """A limit the owner changed is never written when HECS stops or starts again."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    await house.call("input_number.set_value", LIMIT, value=3000)
    assert house.entry is not None
    assert await hass.config_entries.async_unload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert limits(house) == [0.0, 3000.0]
    assert await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry.state is ConfigEntryState.LOADED
    await house.minutes(5)
    assert limits(house) == [0.0, 3000.0]


async def test_lead_10_a_lost_inverter_does_not_break_the_stop(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """Whatever the export limit raises, HECS still closes its links and saves."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(4)
    assert limits(house) == [0.0]
    links = house.hub.links
    closed: list[bool] = []
    close = links.async_close

    async def noted() -> None:
        closed.append(True)
        await close()

    links.async_close = noted  # type: ignore[method-assign]

    async def lost(_call: ServiceCall) -> None:
        raise ConnectionError("The inverter is away")

    hass.services.async_register("input_number", "set_value", lost)
    assert house.entry is not None
    await hass.config_entries.async_unload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert closed == [True]
    assert house.entry.state is ConfigEntryState.NOT_LOADED
    # The owner's 5000 is still owed, and written down for the next start.
    saved = hass_storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    assert saved["guard"]["curtail"]["pending"] == 5000.0


# ----------------------------------------------------------------- storm watch


async def test_planner_06_a_silent_warning_source_does_not_end_the_watch(
    hass: HomeAssistant, house: House
) -> None:
    """A warning source that cannot be read is not a sign that the storm is over."""
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.minutes(30)
    assert house.state("binary_sensor", "storm_watch") == "on"
    # The storm takes the internet down, and the source with it.
    hass.states.async_set(WARNINGS, "unavailable", {})
    await house.minutes(100)
    assert house.state("binary_sensor", "storm_watch") == "on"
    attrs = house.attributes("binary_sensor", "storm_watch")
    assert (attrs["source"], attrs["reason"]) == ("warning", STORM)
    # It answers again, with no warning. Now the usual hour runs.
    hass.states.async_set(WARNINGS, "0", {})
    await house.minutes(50)
    assert house.state("binary_sensor", "storm_watch") == "on"
    await house.minutes(15)
    assert house.state("binary_sensor", "storm_watch") == "off"


async def test_planner_06_a_failed_forecast_does_not_end_the_watch(
    hass: HomeAssistant, house: House
) -> None:
    """A forecast that cannot be read does not take back the storm it promised."""
    forecast = Forecast(hass)
    await house.start({"plan": FLAT, "gust_weather": WEATHER})
    await house.minutes(5)
    assert house.state("binary_sensor", "storm_watch") == "on"
    forecast.broken = True
    await house.minutes(120)
    assert house.state("binary_sensor", "storm_watch") == "on"
    # It answers again, with only light wind: asked within the half hour, then an hour.
    forecast.broken, forecast.gust = False, 20.0
    await house.minutes(95)
    assert house.state("binary_sensor", "storm_watch") == "off"


async def test_planner_06_a_source_that_stays_silent_is_not_believed_for_ever(
    hass: HomeAssistant, house: House
) -> None:
    """After half a day without a reading the old warning no longer counts."""
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.tick()
    hass.states.async_set(WARNINGS, "unavailable", {})
    await house.tick()
    await house.jump(dt_util.now() + timedelta(hours=11))
    assert house.state("binary_sensor", "storm_watch") == "on"
    await house.jump(dt_util.now() + timedelta(hours=2, minutes=5))
    assert house.state("binary_sensor", "storm_watch") == "off"


async def test_planner_06_a_restart_without_the_source_keeps_the_watch(
    hass: HomeAssistant, house: House
) -> None:
    """A restart while the source is away does not forget the storm either."""
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    await house.start({"plan": FLAT, "warning_entities": [WARNINGS]})
    await house.tick()
    hass.states.async_set(WARNINGS, "unavailable", {})
    assert house.entry is not None
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(100)
    assert house.state("binary_sensor", "storm_watch") == "on"
    assert house.attributes("binary_sensor", "storm_watch")["reason"] == STORM
