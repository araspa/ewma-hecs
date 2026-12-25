# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Amber's demand window sensor stops answering: that is not a no.

Every value here is made up. The network charges a month long for the highest use in
its demand window, so one grid charge at the wrong time costs a lot.
"""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.hecs.coordinator import DEMAND_WINDOW
from custom_components.hecs.price_feed import amber_demand_window

from .common import CHARGING, FRONIUS, MODE, NORMAL, House, at, hours
from .test_prices import DEMAND, LIVE, PRICE, SHAPES, amber

MINE = "sensor.my_own_prices"


async def night_charge(
    hass: HomeAssistant, house: House, sky: Any, price: str = PRICE
) -> None:
    """A home that wants to fill its battery now: power is cheap to 02:00 only."""
    sky.peak = 150
    house.soc = 40
    start = at("2026-06-10T00:00")
    rows = [
        (start + hours(h), start + hours(h + 1), 0.08 if h < 2 else 0.60)
        for h in range(40)
    ]
    hass.states.async_set(price, "0.08", SHAPES["amber"](rows))
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": {**LIVE, "live_import": price}})
    await house.control()


def modes(house: House) -> list[str]:
    """Every order for the inverter's mode, in order."""
    return [
        data["option"]
        for _, data in house.written()
        if data.get("entity_id") in (MODE, [MODE])
    ]


async def quiet_home(hass: HomeAssistant, house: House) -> None:
    """A home with one price, so the battery has no reason to charge or to wait."""
    amber(hass)
    hass.states.async_set(PRICE, "0.30")
    await house.start({"plan": LIVE})


# -------------------------------------------------- what the battery is told


@pytest.mark.parametrize("gone", ["unavailable", "unknown", None])
async def test_lead_123_no_grid_charge_when_the_sensor_goes_away(
    hass: HomeAssistant, house: House, sky: Any, gone: str | None
) -> None:
    """A demand window that was on is still on when its sensor stops answering."""
    amber(hass)
    hass.states.async_set(DEMAND, "on")
    await night_charge(hass, house, sky)
    await house.minutes(2)
    assert house.written() == []  # the control: on means no charge
    if gone is None:
        hass.states.async_remove(DEMAND)
    else:
        hass.states.async_set(DEMAND, gone)
    # 6 x 145 s = 870 s, which is 14 and a half minutes.
    await house.tick(6, 145)
    assert house.written() == []
    assert house.mode == NORMAL
    assert house.state("sensor", "why") == DEMAND_WINDOW
    assert amber_demand_window(hass, PRICE) is True
    # At 15 minutes nobody can tell any more. That is not a no.
    await house.tick()
    assert amber_demand_window(hass, PRICE) is None


async def test_lead_123_a_window_that_was_off_does_not_stop_a_charge(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """The last answer was no, so for 15 minutes the charge goes on as before."""
    amber(hass)
    hass.states.async_set(DEMAND, "off")
    await night_charge(hass, house, sky)
    await house.minutes(2)
    assert modes(house) == [CHARGING]
    hass.states.async_set(DEMAND, "unavailable")
    await house.tick(6, 145)
    assert modes(house) == [CHARGING]
    assert amber_demand_window(hass, PRICE) is False
    await house.tick()
    assert amber_demand_window(hass, PRICE) is None


@pytest.mark.parametrize("home", ["unknown", "disabled", "no sensor", "other company"])
async def test_lead_123_other_homes_charge_as_before(
    hass: HomeAssistant, house: House, sky: Any, home: str
) -> None:
    """A plan without a demand window, or no Amber price, stops nothing."""
    amber(hass)
    price = PRICE
    if home == "no sensor":
        er.async_get(hass).async_remove(DEMAND)
    elif home == "disabled":
        er.async_get(hass).async_update_entity(
            DEMAND, disabled_by=er.RegistryEntryDisabler.USER
        )
    elif home == "other company":
        price = MINE
        hass.states.async_set(DEMAND, "on")
    else:
        hass.states.async_set(DEMAND, home)
    await night_charge(hass, house, sky, price)
    await house.minutes(2)
    assert modes(house) == [CHARGING]
    assert amber_demand_window(hass, price) is False
    if home == "other company":
        hass.states.async_set(DEMAND, "unavailable")
    await house.tick(4, 300)  # 20 minutes
    assert modes(house) == [CHARGING]
    assert house.mode == CHARGING
    assert amber_demand_window(hass, price) is False


# ------------------------------------------------- how the answer is remembered


async def test_lead_123_every_update_reads_the_sensor(
    hass: HomeAssistant, house: House
) -> None:
    """The answer is kept also when the battery had nothing to ask at that time."""
    await quiet_home(hass, house)
    assert house.state("sensor", "battery_action") == "self_use"
    hass.states.async_set(DEMAND, "on")
    await house.tick()
    hass.states.async_set(DEMAND, "unavailable")
    assert amber_demand_window(hass, PRICE) is True


async def test_lead_123_a_new_answer_counts_at_once(
    hass: HomeAssistant, house: House
) -> None:
    """The sensor is back: its answer is used, and the 15 minutes start again."""
    await quiet_home(hass, house)
    hass.states.async_set(DEMAND, "on")
    await house.tick()
    hass.states.async_set(DEMAND, "unavailable")
    await house.tick(4, 300)
    assert amber_demand_window(hass, PRICE) is None
    hass.states.async_set(DEMAND, "off")
    assert amber_demand_window(hass, PRICE) is False
    await house.tick()
    hass.states.async_set(DEMAND, "unknown")
    await house.tick(2, 300)
    assert amber_demand_window(hass, PRICE) is False
    hass.states.async_set(DEMAND, "on")
    assert amber_demand_window(hass, PRICE) is True


async def test_lead_123_a_reload_does_not_forget_the_window(
    hass: HomeAssistant, house: House
) -> None:
    """Saving a setting reloads HECS. A window that was on is not over by that."""
    await quiet_home(hass, house)
    hass.states.async_set(DEMAND, "on")
    await house.tick()
    hass.states.async_set(DEMAND, "unavailable")
    await house.tick(2, 300)
    assert house.entry is not None
    assert await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert amber_demand_window(hass, PRICE) is True
    await house.tick(1, 300)
    assert amber_demand_window(hass, PRICE) is None


async def test_lead_123_a_sensor_the_owner_turned_off_is_no_sensor(
    hass: HomeAssistant, house: House
) -> None:
    """An owner who disables the sensor has no demand window, now and later."""
    await quiet_home(hass, house)
    hass.states.async_set(DEMAND, "on")
    await house.tick()
    hass.states.async_remove(DEMAND)
    registry = er.async_get(hass)
    registry.async_update_entity(DEMAND, disabled_by=er.RegistryEntryDisabler.USER)
    assert amber_demand_window(hass, PRICE) is False
    await house.tick(4, 300)
    assert amber_demand_window(hass, PRICE) is False
    # Turned on again, it starts without an old answer.
    registry.async_update_entity(DEMAND, disabled_by=None)
    assert amber_demand_window(hass, PRICE) is False
