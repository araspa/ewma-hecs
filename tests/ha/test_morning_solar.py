# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The optional overnight battery top-up is a separate choice for each car."""

import pytest
import yaml

from .common import House, part
from .test_cars import CAR
from .test_views import VAN, _cards


async def test_morning_solar_per_car(house: House) -> None:
    cars = [part("car", "car", "Test car", CAR), part("car", "van", "Test van", VAN)]
    await house.start({"watch_only": True}, cars)
    first = house.entity("switch", "car_morning_solar")
    assert house.state("switch", "car_morning_solar") == "off"
    assert house.state("switch", "van_morning_solar") == "off"
    view = yaml.safe_load((await house.call("hecs.get_dashboard", view="cars"))["yaml"])
    tiles = {c["entity"]: c for c in _cards(view) if c.get("type") == "tile"}
    assert tiles[first]["grid_options"]["columns"] == "full"
    assert tiles[first]["icon_tap_action"] == {"action": "none"}
    assert house.entity("switch", "van_morning_solar") in tiles
    assert first in (await house.call("hecs.get_control_card"))["yaml"]
    await house.call("switch.turn_on", first)
    await house.tick()
    assert house.hub.morning_solar == {"car"}
    assert house.entry
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.tick()
    assert house.state("switch", "car_morning_solar") == "on"
    assert house.state("switch", "van_morning_solar") == "off"
    await house.call("switch.turn_off", first)
    assert not house.hub.morning_solar
    assert not house.hub.control
    assert not house.sent()


@pytest.mark.parametrize("missing", ["battery", "tracker", "switch", "vehicle"])
async def test_morning_solar_requires_equipment(house: House, missing: str) -> None:
    car = {key: value for key, value in CAR.items() if key != missing}
    if missing == "vehicle":
        car["tracker"] = "person.driver"
    await house.start(
        {"has_battery": missing != "battery"}, [part("car", "car", "Test car", car)]
    )
    with pytest.raises(AssertionError, match="no switch"):
        house.entity("switch", "car_morning_solar")
    view = await house.call("hecs.get_dashboard", view="cars")
    assert "Top up before morning solar" not in view["yaml"]


@pytest.mark.parametrize("missing", [None, "tracker", "plugged", "soc"])
async def test_monitor_only_preview(house: House, missing: str | None) -> None:
    car = {k: v for k, v in CAR.items() if k not in ("switch", "current", missing)}
    await house.start({"watch_only": True}, [part("car", "car", "Test car", car)])
    if missing:
        with pytest.raises(AssertionError, match="no switch"):
            house.entity("switch", "car_morning_solar")
        return
    switch = house.entity("switch", "car_morning_solar")
    view = (await house.call("hecs.get_dashboard", view="cars"))["yaml"]
    assert switch in view
    assert "Preview whether" in view
    assert not house.hub.cars["car"].controllable
    await house.call("switch.turn_on", switch)
    await house.tick()
    assert house.hub.morning_solar == {"car"}
    assert not house.hub.control
    assert not house.sent()


async def test_preview_does_not_authorise_charging(house: House) -> None:
    await house.start({"watch_only": True}, [part("car", "car", "Test car", CAR)])
    await house.call("switch.turn_on", house.entity("switch", "car_morning_solar"))
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": False}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert not house.hub.watch_only
    assert house.state("switch", "car_morning_solar") == "off"
    assert not house.hub.morning_solar
    assert not house.sent()
