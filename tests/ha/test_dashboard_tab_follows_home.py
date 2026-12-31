# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The HECS tab follows the home, and says only what it knows."""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.hecs.core.daybook import Day

from .common import FLAT, FRONIUS, SOC, House, part
from .test_cars import CAR, LEVEL, TRACKER
from .test_home import request

# ----------------------------------------- a tab that stays open


async def test_a_new_page_comes_with_a_sign_the_open_tab_can_see(
    house: House, hass_ws_client: WebSocketGenerator
) -> None:
    """After a change to Watch only the page is another one, and the states show it.

    The open tab counts the entities that Home Assistant marks as restored. All of
    them get the mark when HECS stops, and lose it again when HECS has started.
    dev/home_check.py checks that the tab then asks for its page.
    """
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    entry = await house.start({"plan": FLAT}, [part("car", "car", "Test car", CAR)])
    client = await hass_ws_client(hass)

    async def layout() -> dict[str, Any]:
        reply = await request(client, type="hecs/home")
        assert reply["success"], reply
        return reply["result"]

    before = await layout()
    ids = set(before["compact"]["entities"].values())
    # Two readings on the page are the owner's own: the battery level and the car's.
    assert {SOC, LEVEL} < ids
    mine = ids - {SOC, LEVEL}

    away: set[str] = set()
    most: set[str] = set()

    @callback
    def seen(event: Event[EventStateChangedData]) -> None:
        nonlocal most
        state = event.data["new_state"]
        if state and state.attributes.get("restored"):
            away.add(state.entity_id)
        else:
            away.discard(event.data["entity_id"])
        most = max(most, set(away), key=len)

    hass.bus.async_listen("state_changed", seen)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "watch_only": True}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert most >= mine
    after = await layout()
    assert not away & set(after["compact"]["entities"].values())
    assert "control" in before["compact"]["entities"]
    assert "control" not in after["compact"]["entities"]
    assert house.sent() == []


# --------------------------------- a tracker that nothing can confirm


@pytest.mark.parametrize("off", [False, True], ids=["status_on", "status_off"])
async def test_no_tracker_without_the_car_status(house: House, off: bool) -> None:
    """Without the car status the card gets no tracker, so it cannot say home.

    Home Assistant does not tell a browser when a tracker last reported. Only the
    HECS car status knows that a "home" is hours old. The card says "Location
    unknown" for a car without a tracker.
    """
    second = {"name": "Second car", "tracker": TRACKER, "soc": "sensor.test_second_soc"}
    cars = {"car": CAR, "other": second}
    await house.start(
        {"plan": FLAT},
        [part("car", key, data["name"], data) for key, data in cars.items()],
    )
    if off:
        er.async_get(house.hass).async_update_entity(
            house.entity("sensor", "car_car_status"),
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        await house.hass.async_block_till_done(wait_background_tasks=True)
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    car, other = card["devices"]
    assert ("status" in car, car.get("tracker")) == (
        (False, None) if off else (True, "device_tracker.parked")
    )
    # The meter stays, for the raw reading. The other car keeps its location.
    assert car["power"] == CAR["power"]
    assert ("status" in other, other["tracker"]) == (True, TRACKER)
    assert house.sent() == []


# --------------------------- the page that the browser check opens

# dev/home_check.py has no Home Assistant. It opens the pages saved in this file.
PAGES = Path(__file__).parents[2] / "dev" / "home_layouts.json"
AIR = {
    "name": "Cooling",
    "kind": "ac",
    "entity": "climate.test_air",
    "power": "sensor.test_cooling",
}
TANK = {"name": "Tank", "kind": "hot_water", "entity": "switch.test_tank", "kw": 4}
DRYER = {"name": "Dryer", "power": "sensor.test_dryer"}
NOTHING = {"has_solar": False, "has_battery": False, "plan": FLAT}
HOMES: dict[str, tuple[dict[str, Any], list[Any]]] = {
    "everything": (
        {
            **FRONIUS,
            "indoor_temp": ["sensor.test_room"],
            # With a day in the book below, the Money reports are on the page.
            "solar_cost": 5000.0,
            "solar_since": "2020-01-01",
        },
        [
            part("car", "car", "Test car", CAR),
            part("car", "other", "Second car", {"name": "Second car"}),
            part("load", "cool", "Cooling", AIR),
            part("load", "tank", "Tank", TANK),
            part("appliance", "dry", "Dryer", DRYER),
        ],
    ),
    "meter_only": (NOTHING, []),
    "watch_only": ({"watch_only": True}, [part("car", "car", "Test car", CAR)]),
}


def plain(value: Any) -> Any:
    """Leave the help texts out, so that a change of words needs no new file."""
    if isinstance(value, list):
        return [plain(item) for item in value]
    if isinstance(value, dict):
        text = value.get("type") == "markdown"
        return {
            k: "Help" if text and k == "content" else plain(v) for k, v in value.items()
        }
    return value


def save(file: Path, name: str, page: dict[str, Any]) -> None:
    """Put one page in the file and keep the others. Sorted, for a small difference."""
    saved = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    saved = {key: saved[key] for key in HOMES if key in saved} | {name: page}
    text = json.dumps(saved, indent=1, sort_keys=True)
    file.write_text(text + "\n", encoding="utf-8")


@pytest.mark.parametrize("name", HOMES)
async def test_the_browser_check_opens_the_page_hecs_makes(
    house: House, hass_ws_client: WebSocketGenerator, name: str
) -> None:
    """The saved page of each example home is what HECS sends to the browser today.

    After a wanted change of the page, save it again and run the browser check:

        HECS_SAVE_PAGES=dev/home_layouts.json pytest tests/ha/test_dashboard_tab_follows_home.py
        python dev/home_check.py
    """
    assert await async_setup_component(house.hass, "websocket_api", {})
    await house.start(*HOMES[name])
    if name == "everything":
        yesterday = dt_util.now().date() - timedelta(days=1)
        # The same day a year before, so that the two years can be compared.
        for day in (yesterday, yesterday.replace(year=yesterday.year - 1)):
            house.hub.daybook.days[day] = Day(86400, 1, 8, 0, 8, 0, 2.4, 0, 0)
        house.hub.forget_bills()
        await house.tick()
    reply = await request(await hass_ws_client(house.hass), type="hecs/home")
    assert reply["success"], reply
    page = plain(reply["result"])
    # The browser check makes the Energy page in the same way.
    assert page.pop("energy") == {**page["compact"], "page": "energy"}
    if where := os.environ.get("HECS_SAVE_PAGES"):
        save(Path(where), name, page)
    saved = json.loads(PAGES.read_text(encoding="utf-8"))
    assert page == saved[name], "The page changed. See above how to save it again."
    assert house.sent() == []


# ------------------- charging power that HECS can vouch for at home


async def test_the_card_gets_the_home_charging_power(house: House) -> None:
    """The card keeps the raw meter and gets the sensor that proves it is at home."""
    house.hass.states.async_set(TRACKER, "home")
    watched = {"name": "Second car", "soc": "sensor.test_second_soc"}
    await house.start(
        {"plan": FLAT},
        [
            part("car", "car", "Test car", {**CAR, "tracker": TRACKER}),
            part("car", "other", "Second car", watched),
        ],
    )
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    car, other = card["devices"]
    assert car["power"] == CAR["power"]
    assert car.get("home_power") == house.entity("sensor", "car_home_charge_power")
    # A car without a meter has no such sensor.
    assert "home_power" not in other
    assert house.sent() == []
