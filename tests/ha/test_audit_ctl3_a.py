# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An old battery level in the battery test, odd errors, and the export limit."""

from __future__ import annotations

from typing import Any

import aiohttp
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component

from .common import CHARGING, FLAT, GRID, HOLDING, NORMAL, SELLING, TOU, House
from .test_audit_cbatt_a import modes, tell_level, watch
from .test_audit_ctl_d import OTHER, pick, two_limits, writes
from .test_car_timer import END, START, TIMER
from .test_cars import Charger, begin, choose
from .test_curtail import LIMIT, limits, prices, sunny
from .test_storm_watch import WEATHER, Forecast
from .test_trial import press

# ------------------------------------------------- the battery test, an old level


@pytest.mark.parametrize(
    ("reports", "sale"),
    [(False, []), (True, [SELLING, NORMAL])],
    ids=["old", "fresh"],
)
async def test_lead_64_the_battery_test_does_not_sell_on_an_old_level(
    house: House, sky: Any, reports: bool, sale: list[str]
) -> None:
    """The battery test never asks for a sale when the level is over six hours old."""
    sky.peak = 0
    await watch(house, "2026-06-10T18:00:10")
    # The sensor says 80% and then nothing. 7 hours at 0.7 kW is 4.9 of the 10 kWh:
    # the true level is 80 - 49 = 31%, and the owner's lowest level is 30%.
    house.load = 0.7
    await house.tick(14, seconds=1800)
    assert house.soc == pytest.approx(31, abs=1)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    if reports:
        tell_level(house)
        await house.tick(2)
    assert house.sent() == []
    await press(house, "test_control")
    await house.minutes(10)
    assert modes(house) == [HOLDING, NORMAL, CHARGING, NORMAL, *sale]
    assert house.state("sensor", "control_test") != "running"
    # Health and the reason say why.
    old = house.hub.data.problems.get("stale_soc")
    why = house.state("sensor", "why")
    if reports:
        assert old is None
        assert "does not sell from the battery" not in why
    else:
        assert old == "The battery level has not reported for 7 hours."
        assert "does not sell from the battery" in why


async def test_lead_64_a_level_that_gets_old_ends_the_sale_of_the_test(
    house: House, sky: Any
) -> None:
    """The sale of a running battery test ends when the level gets six hours old."""
    sky.peak = 0
    await watch(house, "2026-06-10T18:00:10")
    house.load = 0.5
    # 11 x 1800 + 4 x 300 + 9 x 30 = 21270 s: six hours old 330 s from now.
    await house.tick(11, seconds=1800)
    await house.tick(4, seconds=300)
    await house.tick(9)
    await house.call("switch.turn_on", house.entity("switch", "battery_export"))
    assert house.sent() == []
    # A battery that does not follow makes each step last its full two minutes: hold
    # from 30 to 150 s, charge from 180 to 300 s, sell from 330 to 450 s.
    house.obeys = False
    await press(house, "test_control")
    await house.tick(12)  # 360 s
    before = [HOLDING, NORMAL, CHARGING, NORMAL, SELLING]
    assert modes(house) == before
    await house.tick(2)  # 420 s: old on two updates in a row
    assert modes(house) == [*before, NORMAL]
    await house.minutes(5)
    assert modes(house) == [*before, NORMAL]


# ------------------------------------------------------------ errors of any kind


@pytest.fixture
async def car(house: House) -> Charger:
    """A car with only a timer, both ends at 22:00. The battery is full."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    clock = {"has_time": True, "has_date": False, "initial": "22:00"}
    assert await async_setup_component(
        house.hass,
        "input_datetime",
        {"input_datetime": {"test_timer_start": clock, "test_timer_end": clock}},
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    return charger


@pytest.mark.parametrize(
    "error",
    [
        HomeAssistantError("No"),
        TimeoutError(),
        ConnectionError("The car is away"),
        aiohttp.ClientError("lost"),
        RuntimeError("odd"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_life_06_a_half_written_timer_is_put_back_after_any_error(
    house: House, car: Charger, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """Whatever the car's timer raises, a start without its end is taken back."""
    car.soc = 70
    asked: list[tuple[str, str]] = []

    async def write(call: ServiceCall) -> None:
        ids = call.data["entity_id"]
        entity_id = ids if isinstance(ids, str) else ids[0]
        asked.append((entity_id, str(call.data["time"])))
        if entity_id == END:
            raise error
        old = house.hass.states.get(entity_id)
        assert old is not None
        house.hass.states.async_set(entity_id, asked[-1][1], old.attributes)

    house.hass.services.async_register("input_datetime", "set_datetime", write)
    await begin(house, "2026-06-10T18:00", plan=TOU, **TIMER)
    await choose(house, "smart")
    await house.minutes(1)
    # The new start went through, the new end did not. The old end at 22:00 with the
    # new start would be a much longer charge, so the start goes back to 22:00.
    assert [entity_id for entity_id, _ in asked] == [START, END, START]
    assert asked[2] == (START, "22:00:00")
    assert house.hass.states.is_state(START, "22:00:00")
    assert not house.hub.cars["car"].timer.hands_off
    told = [r for r in caplog.records if "the timer of Test car" in r.getMessage()]
    assert len(told) == 1
    if isinstance(error, RuntimeError):
        # Nobody foresaw this one, so the log says where it came from.
        assert told[0].levelname == "ERROR"
        assert told[0].exc_info is not None
        caplog.clear()
    else:
        assert told[0].levelname == "WARNING"


@pytest.mark.parametrize(
    "error",
    [
        HomeAssistantError("No"),
        ConnectionError("The weather service is away"),
        aiohttp.ClientError("lost"),
        RuntimeError("odd"),
    ],
    ids=lambda error: type(error).__name__,
)
async def test_life_06_a_lost_wind_forecast_does_not_stop_hecs(
    house: House, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """Whatever the weather service raises, HECS keeps running and can start again."""
    forecast = Forecast(house.hass)
    await house.start({"plan": FLAT, "gust_weather": WEATHER})
    await house.minutes(2)
    assert house.state("binary_sensor", "storm_watch") == "on"
    asked = 0

    async def lost(_call: ServiceCall) -> None:
        nonlocal asked
        asked += 1
        raise error

    house.hass.services.async_register(
        "weather", "get_forecasts", lost, supports_response=SupportsResponse.ONLY
    )
    seen = set()
    for _ in range(70):  # it is asked every half hour
        await house.tick()
        seen.add(house.state("sensor", "house_power"))
    assert asked == 1
    assert seen == {"0.5"}
    # No answer is not the end of the storm.
    assert house.state("binary_sensor", "storm_watch") == "on"
    assert forecast.asked == 1
    assert house.entry is not None
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.entry.state is ConfigEntryState.LOADED
    assert asked == 2
    assert house.sent() == []
    if isinstance(error, RuntimeError):
        faults = [r for r in caplog.records if r.levelname == "ERROR"]
        assert {r.getMessage() for r in faults} == {
            "Reading the wind forecast went wrong"
        }
        caplog.clear()


# ---------------------------------------------------------------- export limit


@pytest.mark.parametrize("away", [True, False])
async def test_lead_71_a_lost_grid_meter_is_not_a_failed_export_limit(
    hass: HomeAssistant, house: House, away: bool
) -> None:
    """A grid meter without a reading does not end the check of the export limit."""
    await sunny(hass, house)
    if not away:
        house.extra = None  # an inverter that does not obey, and a meter that shows it
    await house.control()
    for _ in range(10):
        if limits(house):
            break
        await house.tick()
    assert limits(house) == [0.0]
    house.silent = away
    if away:
        hass.states.async_set(GRID, "unavailable")
    await house.minutes(4)
    note = house.attributes("binary_sensor", "selling_stopped")["note"]
    if not away:
        assert limits(house) == [0.0, 5000.0]
        assert note.startswith("The export limit did not stop the selling")
        return
    assert limits(house) == [0.0]
    assert note == "Checking on the meter that selling has stopped"
    assert "curtail" not in house.hub.data.problems
    # The meter is back, and shows that nothing is sold.
    house.silent = False
    await house.minutes(2)
    assert limits(house) == [0.0]
    note = house.attributes("binary_sensor", "selling_stopped")["note"]
    assert note == "Not selling while the price is below zero"
    prices(house, "0.05")
    await house.minutes(3)
    assert limits(house) == [0.0, 5000.0]


async def test_lead_70_the_message_names_the_limit_that_waits_for_its_value(
    hass: HomeAssistant, house: House
) -> None:
    """After another limit is picked, the message names the one that is still owed."""
    await two_limits(hass, house, other=8000)
    hass.states.async_set(LIMIT, "0", {"friendly_name": "Grid limit A"})
    hass.states.async_set(OTHER, "8000", {"friendly_name": "Grid limit B"})

    async def lost(_call: ServiceCall) -> None:
        raise HomeAssistantError("The inverter is away")

    hass.services.async_register("input_number", "set_value", lost)
    await pick(house, OTHER)
    await house.minutes(8)
    # One write when HECS stopped, five quick tries, and then every quarter of an hour.
    # All of them to the first limit: the second one is never touched.
    assert writes(house) == [(LIMIT, 0.0), *[(LIMIT, 5000.0)] * 6]
    message = (
        "The export limit (Grid limit A) could not be put back to 5000 yet. "
        "HECS keeps trying. You can also set it by hand."
    )
    assert house.hub.data.problems["curtail"] == message
    note = house.attributes("binary_sensor", "selling_stopped")["note"]
    assert note == message
