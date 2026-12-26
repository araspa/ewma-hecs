# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Charge now for a length of time or an amount of energy, end to end."""

# ruff: noqa: F811

from __future__ import annotations

from typing import Any

import pytest
import voluptuous as vol
from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr

from custom_components.hecs import assist
from custom_components.hecs.const import DOMAIN

from .common import FLAT, GRID, House, at, part
from .test_cars import (  # noqa: F401
    AMPS,
    CAR,
    POWER,
    SWITCH,
    Charger,
    begin,
    car,
    choose,
)

NIGHT = "2026-06-10T19:40"


def pick_entity(house: House) -> str:
    return house.entity("select", "car_charge_for")


async def pick(house: House, option: str) -> None:
    """Pick from "Charge now for", as a person would."""
    await house.call("select.select_option", pick_entity(house), option=option)


async def action(house: House, **data: Any) -> None:
    """Call hecs.charge_car for the car."""
    assert house.entry
    device = dr.async_get(house.hass).async_get_device_by_identifier(
        (DOMAIN, f"{house.entry.entry_id}_car"), house.entry.entry_id
    )
    assert device
    await house.call("hecs.charge_car", device_id=device.id, **data)


def chosen(house: House) -> str:
    return house.state("select", "car_charge_for")


def mode(house: House) -> str:
    return house.state("select", "car_car_mode")


def status(house: House) -> str:
    return house.state("sensor", "car_car_status")


async def test_two_hours_is_clock_time(house: House, car: Charger) -> None:
    car.soc = 20
    await begin(house, NIGHT, "off")
    assert chosen(house) == "off"
    await pick(house, "2h")
    await house.minutes(2)
    assert car.on
    assert chosen(house) == "2h"
    assert mode(house) == "now"
    assert status(house) == "Charging now because you asked, until 21:40"
    await house.tick(117, seconds=60)
    assert car.on
    await house.tick(3, seconds=60)
    assert not car.on
    assert chosen(house) == "off"
    assert mode(house) == "off"
    assert "until" not in status(house)


async def test_a_pause_for_the_breaker_does_not_move_the_end(
    house: House, car: Charger
) -> None:
    car.soc = 20
    house.battery = 0.0
    await begin(house, NIGHT, "off", options={"import_limit": 6, "has_battery": False})
    await pick(house, "1h")
    await house.minutes(2)
    assert car.on
    house.load = 5.5
    await house.minutes(20)
    assert not car.on
    assert status(house).endswith(", until 20:40")
    house.load = 0.5
    await house.tick(40, seconds=60)
    assert not car.on
    assert mode(house) == "off"


async def test_solar_mode_stops_at_once_without_sun(house: House, car: Charger) -> None:
    """The five minute wait for a cloud is not for a charge that has ended."""
    car.soc = 20
    await begin(house, NIGHT)
    await pick(house, "1h")
    await house.tick(61, seconds=60)
    assert mode(house) == "solar"
    assert not car.on


async def test_the_sun_carries_on_after_the_end(house: House, car: Charger) -> None:
    car.soc = 20
    house.pv = 9.0
    await begin(house, "2026-06-10T11:00")
    await pick(house, "1h")
    await house.minutes(2)
    house.calls.clear()
    await house.tick(65, seconds=60)
    assert mode(house) == "solar"
    assert car.on
    assert ("off", None) not in car.said()


async def test_energy_is_counted_from_the_power_reading(
    house: House, car: Charger
) -> None:
    car.soc = 10
    await begin(house, NIGHT, "off")
    await pick(house, "10kwh")
    await house.minutes(2)
    assert car.on
    assert status(house).endswith("kWh to go")
    before = house.hub.cars["car"].ask
    assert before
    assert 0 < before.added_kwh < 1
    # 7.36 kW: about 81 minutes for 10 kWh
    await house.tick(70, seconds=60)
    assert car.on
    await house.tick(15, seconds=60)
    assert not car.on
    assert chosen(house) == "off"
    assert mode(house) == "off"


async def test_an_unknown_power_adds_nothing(house: House, car: Charger) -> None:
    car.soc = 10
    await begin(house, NIGHT, "off")
    await pick(house, "10kwh")
    await house.minutes(3)
    ask = house.hub.cars["car"].ask
    assert ask
    counted = ask.added_kwh
    house.silent = True
    house.hass.states.async_set(POWER, "unavailable")
    await house.minutes(5)
    assert ask.added_kwh == counted


async def test_no_power_reading_means_no_kwh(house: House, car: Charger) -> None:
    await begin(house, NIGHT, "off", power="")
    options = house.attributes("select", "car_charge_for")["options"]
    assert options == ["off", "1h", "2h", "3h", "4h", "6h"]
    with pytest.raises(HomeAssistantError, match="cannot measure"):
        await action(house, kwh=10)
    await house.minutes(2)
    assert not car.on
    assert mode(house) == "off"


async def test_hours_or_kwh_not_both(house: House, car: Charger) -> None:
    await begin(house, NIGHT, "off")
    with pytest.raises(ServiceValidationError, match="not both"):
        await action(house, hours=1, kwh=10)
    for bad in ({"hours": 0}, {"hours": 25}, {"kwh": 0}, {"kwh": "nan"}):
        with pytest.raises(vol.Invalid):
            await action(house, **bad)
    assert mode(house) == "off"


async def test_an_amount_outside_the_list(house: House, car: Charger) -> None:
    car.soc = 20
    await begin(house, NIGHT, "off")
    await action(house, hours=1.5)
    await house.tick()
    assert chosen(house) == "other"
    assert status(house).endswith(", until 21:10")
    await pick(house, "other")  # nothing to do
    assert status(house).endswith(", until 21:10")


async def test_off_ends_it(house: House, car: Charger) -> None:
    car.soc = 20
    await begin(house, NIGHT)
    await pick(house, "2h")
    await house.minutes(3)
    assert car.on
    await pick(house, "off")
    await house.tick()
    assert not car.on
    assert mode(house) == "solar"
    assert chosen(house) == "off"


@pytest.mark.parametrize("way", ["back_to_auto", "mode", "button", "unplug"])
async def test_other_ways_it_ends(house: House, car: Charger, way: str) -> None:
    car.soc = 20
    await begin(house, NIGHT)
    await pick(house, "2h")
    await house.minutes(3)
    if way == "back_to_auto":
        await house.call("hecs.back_to_auto")
    elif way == "mode":
        await choose(house, "off")
    elif way == "button":
        await house.call("button.press", house.entity("button", "car_charge_now"))
    else:
        car.plugged = False
    await house.minutes(1)
    assert chosen(house) == "off"
    assert house.hub.cars["car"].ask is None
    assert mode(house) == (
        "now" if way == "button" else "off" if way == "mode" else "solar"
    )
    assert "until" not in status(house)


async def test_the_target_ends_it(house: House, car: Charger) -> None:
    car.soc = 78
    await begin(house, NIGHT, "off")
    await pick(house, "4h")
    await house.tick(40, seconds=60)
    assert 80 <= car.soc < 81
    assert not car.on
    assert mode(house) == "off"
    assert chosen(house) == "off"


async def test_the_cars_own_limit_ends_it(house: House, car: Charger) -> None:
    car.soc, car.full_at = 50, 50.5
    await begin(house, NIGHT, "off")
    await pick(house, "20kwh")
    await house.tick(25, seconds=60)
    assert mode(house) == "off"
    assert chosen(house) == "off"
    assert not car.on


async def test_watch_only_refuses(house: House, car: Charger) -> None:
    house.freezer.move_to(at(NIGHT))
    await house.start(
        {"plan": FLAT, "watch_only": True}, [part("car", "car", "Test car", CAR)]
    )
    house.calls.clear()
    with pytest.raises(HomeAssistantError, match="control first"):
        await pick(house, "1h")
    with pytest.raises(HomeAssistantError, match="control first"):
        await action(house, kwh=10)
    await pick(house, "off")
    await house.minutes(3)
    assert car.said() == []
    assert house.hub.cars["car"].ask is None


async def test_the_same_refusals_as_charge_now(house: House, car: Charger) -> None:
    car.plugged = False
    await begin(house, NIGHT, "off")
    with pytest.raises(HomeAssistantError, match="not plugged in"):
        await pick(house, "1h")
    assert house.hub.cars["car"].ask is None


async def test_assist_says_what_was_asked(house: House, car: Charger) -> None:
    car.soc = 20
    await begin(house, NIGHT, "off")
    assert "asked_to_charge" not in assist.cars(house.hub)["cars"][0]
    await pick(house, "2h")
    assert assist.cars(house.hub)["cars"][0]["asked_to_charge"] == "until 21:40"


async def test_it_survives_a_restart(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    car.soc = 20
    await begin(house, NIGHT, "off")
    await pick(house, "2h")
    await house.minutes(5)
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    assert car.on
    assert chosen(house) == "2h"
    assert status(house).endswith(", until 21:40")
    await house.tick(120, seconds=60)
    assert not car.on
    assert mode(house) == "off"


async def test_the_energy_so_far_survives_a_restart(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    car.soc = 10
    await begin(house, NIGHT, "off")
    await pick(house, "20kwh")
    await house.minutes(10)
    ask = house.hub.cars["car"].ask
    assert ask
    counted = ask.added_kwh
    assert counted > 1
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    back = house.hub.cars["car"].ask
    assert back
    assert back.added_kwh == pytest.approx(counted, abs=0.2)


async def test_an_end_that_passed_while_off_stops_the_car(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    car.soc = 20
    await begin(house, NIGHT)
    await pick(house, "1h")
    await house.tick(50, seconds=60)
    assert car.on
    assert house.entry
    await hass.config_entries.async_unload(house.entry.entry_id)
    house.freezer.tick(20 * 60)
    house.report()
    await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(1)
    assert not car.on
    assert mode(house) == "solar"
    assert chosen(house) == "off"


async def test_without_an_ask_nothing_is_new(house: House, car: Charger) -> None:
    """Charge now as it was: no end, no extra words, nothing extra saved."""
    car.soc = 20
    await begin(house, NIGHT)
    await action(house)
    await house.minutes(3)
    assert status(house) == "Charging now because you asked"
    vehicle = house.hub.cars["car"]
    assert "ask" not in vehicle.dump()
    assert chosen(house) == "off"
    await house.tick(130, seconds=60)
    assert mode(house) == "now"
    assert car.on


async def test_a_clock_change_does_not_alter_the_length(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    """Sydney skips from 02:00 to 03:00. Two hours are still two hours."""
    await hass.config.async_update(time_zone="Australia/Sydney")
    car.soc = 10
    await begin(house, "2026-10-04T01:30", "off")
    await pick(house, "2h")
    await house.minutes(2)
    assert status(house).endswith(", until 04:30")
    await house.tick(115, seconds=60)
    assert car.on
    await house.tick(5, seconds=60)
    assert not car.on


async def test_leaving_home_ends_it(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    car.soc = 20
    hass.states.async_set("device_tracker.test_car", "home")
    await begin(house, NIGHT, "off", tracker="device_tracker.test_car")
    await pick(house, "2h")
    await house.minutes(3)
    hass.states.async_set("device_tracker.test_car", "not_home")
    await house.minutes(2)
    assert chosen(house) == "off"
    assert mode(house) == "off"


async def test_control_off_ends_it(house: House, car: Charger) -> None:
    car.soc = 20
    await begin(house, NIGHT)
    await pick(house, "2h")
    await house.minutes(3)
    assert car.on
    await house.control(False)
    await house.minutes(2)
    assert not car.on
    assert chosen(house) == "off"
    assert mode(house) == "solar"


async def test_the_end_still_stops_the_car_while_the_meters_are_gone(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    """Without meters HECS waits five minutes to let go. An end does not wait."""
    car.soc = 20
    await begin(house, NIGHT, "off")
    await pick(house, "1h")
    await house.tick(59, seconds=60)
    report = house.report

    def no_grid(seconds: float = 0.0) -> None:
        report(seconds)
        hass.states.async_set(GRID, "unavailable")

    house.report = no_grid
    await house.tick(2, seconds=60)
    assert chosen(house) == "off"
    assert not car.on


async def test_an_amount_ends_when_its_power_sensor_is_taken_away(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    """Nothing could ever count it again, so it would charge on to the target."""
    car.soc = 20
    await begin(house, NIGHT, "off")
    await pick(house, "10kwh")
    await house.minutes(3)
    assert car.on
    assert house.entry
    part_ = house.entry.subentries["car"]
    data = {k: v for k, v in part_.data.items() if k != "power"}
    hass.config_entries.async_update_subentry(house.entry, part_, data=data)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(3)
    assert chosen(house) == "off"
    assert mode(house) == "off"
    assert not car.on


async def test_an_end_passed_in_a_long_stop_is_said_out_loud(
    hass: HomeAssistant, house: House, car: Charger
) -> None:
    """After half an hour off the charge may be somebody else's: say so."""
    car.soc = 20
    await begin(house, NIGHT, "off")
    await pick(house, "1h")
    await house.tick(20, seconds=60)
    assert car.on
    assert house.entry
    await hass.config_entries.async_unload(house.entry.entry_id)
    house.freezer.tick(2 * 3600)
    # A full restart makes every state anew.
    for entity_id in (SWITCH, AMPS):
        state = hass.states.get(entity_id)
        assert state
        hass.states.async_remove(entity_id)
        hass.states.async_set(entity_id, state.state, state.attributes)
    house.report()
    await hass.config_entries.async_setup(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    assert car.on  # not proven to be ours, so not touched
    notes = persistent_notification._async_get_or_create_notifications(hass)
    assert "did not stop" in notes["hecs_charge_past_end_car"]["message"]
