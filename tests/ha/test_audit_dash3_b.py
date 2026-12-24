# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The HECS tab follows the home, and says only what it knows."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from .common import FLAT, SOC, House, part
from .test_cars import CAR, LEVEL, TRACKER
from .test_home import request

# ----------------------------------------- cardshome-10: a tab that stays open


async def test_cardshome_10_a_new_page_comes_with_a_sign_the_open_tab_can_see(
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


# --------------------------------- cards-07: a tracker that nothing can confirm


@pytest.mark.parametrize("off", [False, True], ids=["status_on", "status_off"])
async def test_cards_07_no_tracker_without_the_car_status(
    house: House, off: bool
) -> None:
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
