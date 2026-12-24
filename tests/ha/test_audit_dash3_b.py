# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The HECS tab follows the home, and says only what it knows."""

from __future__ import annotations

from typing import Any

from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from .common import FLAT, SOC, House, part
from .test_cars import CAR, LEVEL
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
