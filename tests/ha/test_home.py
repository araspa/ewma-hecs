# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The shared HECS view and its one-time dashboard placement."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.components.lovelace.dashboard import LovelaceStorage
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.typing import (
    MockHAClientWebSocket,
    WebSocketGenerator,
)

from custom_components.hecs import dashboard, home

from .common import House, part
from .insight_helpers import notes
from .test_cars import CAR
from .test_push import Mobile, chosen, push_of, settle


async def request(client: MockHAClientWebSocket, **message: Any) -> dict[str, Any]:
    await client.send_json_auto_id(message)
    return await client.receive_json()


async def navigate(client: MockHAClientWebSocket, action: str, **options: Any) -> str:
    reply = await request(client, type="hecs/navigation", action=action, **options)
    assert reply["success"], reply
    result = reply["result"]
    if result["state"] != "install":
        assert "classic" not in result
    return result["state"]


async def rejected(
    client: MockHAClientWebSocket,
    caplog: pytest.LogCaptureFixture,
    code: str,
    **options: Any,
) -> None:
    """HA also logs a deliberately rejected websocket request at error level."""
    start = len(caplog.records)
    reply = await request(client, type="hecs/navigation", **options)
    assert not reply["success"]
    assert reply["error"]["code"] == code
    # Consume only this expected HA rejection. Keep all HECS errors for teardown.
    for record in caplog.records[start:]:
        if record.name.startswith("homeassistant.components.websocket_api.") and (
            f"({code})" in record.getMessage()
        ):
            caplog.records.remove(record)


@pytest.mark.parametrize("with_car", [False, True])
async def test_home_uses_the_installed_cards(
    house: House,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
    caplog: pytest.LogCaptureFixture,
    with_car: bool,
) -> None:
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    await house.start(parts=[part("car", "ev", "Test car", CAR)] if with_car else [])
    client = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    reply = await request(client, type="hecs/home")
    assert reply["success"], reply
    cards = reply["result"]
    assert set(cards) == {"power", "compact", "energy", "cars"}
    assert cards["power"] == dashboard.power_flow_card(house.hub)
    assert cards["compact"] == dashboard.visual(house.hub, "control")
    assert cards["energy"] == dashboard.visual(house.hub, "energy")["cards"][0]
    if with_car:
        assert cards["cars"] == dashboard.visual(house.hub, "cars")["cards"][0]
        assert cards["cars"]["cars"] == ["ev"]
    else:
        assert cards["cars"] is None
    assert house.sent() == []
    for action in ("claim", "retry", "overview", "standalone"):
        await rejected(client, caplog, "unauthorized", action=action)
    assert dashboard.APP_PATH not in hass.data
    assert "hecs_navigation" not in notes(hass)
    admin = await hass_ws_client(hass)
    claim = await request(admin, type="hecs/navigation", action="claim")
    assert claim["success"], claim
    assert claim["result"]["state"] == "install"
    assert claim["result"]["classic"] == [
        dashboard.build(house.hub),
        dashboard.build_cars(house.hub),
    ]


@pytest.mark.parametrize(
    ("action", "path", "hidden"),
    [
        ("overview", home.OVERVIEW, 0),
        ("standalone", home.STANDALONE, 2),
    ],
)
async def test_only_one_browser_installs_and_pushes_use_that_location(
    house: House,
    hass_ws_client: WebSocketGenerator,
    action: str,
    path: str,
    hidden: int,
) -> None:
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    phone = Mobile(hass)
    await house.start(chosen("money"))
    first, second = await hass_ws_client(hass), await hass_ws_client(hass)
    push = push_of(house)
    assert push.url not in (home.OVERVIEW, home.STANDALONE)

    claims = await asyncio.gather(navigate(first, "claim"), navigate(second, "claim"))
    assert sorted(claims) == ["busy", "install"]
    owner, other = (first, second) if claims[0] == "install" else (second, first)
    assert await navigate(other, action) == "expired"
    assert await navigate(other, "retry") == "expired"
    assert "hecs_navigation" not in notes(hass)
    assert dashboard.APP_PATH not in hass.data
    assert await navigate(owner, action, hidden=hidden) == "done"
    assert push.url == path
    notification = notes(hass)["hecs_navigation"]
    assert f"[Open HECS]({path})" in notification
    assert ("Show in sidebar" in notification) == bool(hidden)

    # A second browser must not move the tab, even on another install attempt.
    assert await navigate(other, "claim") == "done"
    alternate = "standalone" if action == "overview" else "overview"
    assert await navigate(other, alternate) == "done"
    assert notes(hass)["hecs_navigation"] == notification
    assert push.url == path

    hass.data.pop(dashboard.APP_PATH)
    restored = home.Navigation(hass)
    await restored.restore()
    assert push.url == path
    assert await restored.request(1, "claim") == "done"
    assert push.say("money", "cheap_start", "Cheap power now", "Power is cheap now.")
    await settle(hass)
    payload = phone.got[-1]["data"]
    assert payload["url"] == payload["clickAction"] == path


async def test_retry_and_timeout_release_the_lease(
    house: House, hass_ws_client: WebSocketGenerator, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    await house.start()
    first, second = await hass_ws_client(hass), await hass_ws_client(hass)
    now = 1_000.0
    monkeypatch.setattr(home, "monotonic", lambda: now)
    assert await navigate(first, "overview") == "expired"
    assert await navigate(first, "claim") == "install"
    assert await navigate(first, "retry") == "retry"
    assert await navigate(first, "standalone") == "expired"
    assert await navigate(second, "claim") == "install"
    now += 119
    assert await navigate(first, "claim") == "busy"
    now += 1
    assert await navigate(second, "overview") == "expired"
    assert dashboard.APP_PATH not in hass.data
    assert "hecs_navigation" not in notes(hass)
    assert await navigate(first, "claim") == "install"
    assert await navigate(second, "overview") == "expired"
    assert await navigate(first, "standalone") == "done"
    assert push_of(house).url == home.STANDALONE


async def test_invalid_placement_cannot_change_navigation(
    house: House,
    hass_ws_client: WebSocketGenerator,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    await home.Navigation(hass).store.async_save({"path": "/unverified"})
    await house.start()
    assert dashboard.APP_PATH not in hass.data
    admin = await hass_ws_client(hass)
    assert await navigate(admin, "claim") == "install"
    await home.async_install(hass)
    assert await navigate(admin, "claim") == "busy"
    for action, hidden in (("custom", 0), ("overview", -1), ("standalone", 1001)):
        await rejected(admin, caplog, "invalid_format", action=action, hidden=hidden)
    assert dashboard.APP_PATH not in hass.data
    assert "hecs_navigation" not in notes(hass)
    assert await navigate(admin, "overview") == "done"


async def test_storage_resources_upgrade_in_place_and_leave_other_rows(
    hass: HomeAssistant,
) -> None:
    """Use Home Assistant's collection so schema and response field names matter."""
    resources = ResourceStorageCollection(hass, LovelaceStorage(hass, None))
    hass.data["lovelace"] = SimpleNamespace(
        resource_mode="storage", resources=resources
    )
    for url in (
        "/local/other.js?v=1",
        dashboard.CARD_PATH,
        f"{dashboard.CARD_PATH}?theme=custom",
        f"{dashboard.POWER_FLOW_PATH}?v=1&custom=true",
    ):
        await resources.async_create_item({"res_type": "module", "url": url})
    foreign = {row["id"]: dict(row) for row in resources.async_items()}
    await dashboard.async_resources(hass, "2.1.5")
    installed = {
        row["id"]: row["url"]
        for row in resources.async_items()
        if row["id"] not in foreign
    }
    assert len(installed) == len(dashboard.ASSETS)
    assert set(installed.values()) == {f"{url}?v=2.1.5" for url in dashboard.ASSETS}
    await dashboard.async_resources(hass, "2.1.6")
    await dashboard.async_resources(hass, "2.1.6")
    rows = {row["id"]: row for row in resources.async_items()}
    assert set(rows) == foreign.keys() | installed.keys()
    for key, url in installed.items():
        assert rows[key]["type"] == "module"
        assert rows[key]["url"] == url.replace("2.1.5", "2.1.6")
    assert {key: rows[key] for key in foreign} == foreign
    await dashboard.async_resources(hass, None)
    assert {row["id"]: row for row in resources.async_items()} == foreign


async def test_yaml_dashboard_resources_are_never_managed(hass: HomeAssistant) -> None:
    resources = AsyncMock()
    hass.data["lovelace"] = SimpleNamespace(resource_mode="yaml", resources=resources)
    await dashboard.async_resources(hass, "2.1.6")
    await dashboard.async_resources(hass, None)
    assert resources.mock_calls == []
