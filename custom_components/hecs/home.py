# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""Serve the shared tab without storing equipment or readings in its YAML."""

from __future__ import annotations

import asyncio
from time import monotonic
from typing import Any

import voluptuous as vol
from homeassistant.components import persistent_notification, websocket_api
from homeassistant.components.websocket_api.connection import ActiveConnection
from homeassistant.components.websocket_api.decorators import (
    async_response,
    require_admin,
    websocket_command,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util.hass_dict import HassKey

from . import support
from .const import DOMAIN
from .dashboard import APP_PATH, build, build_cars, power_flow_card, visual
from .services import _hub

OVERVIEW = "/lovelace/hecs-cards"
STANDALONE = "/hecs-home/hecs-cards"
NAV: HassKey[Navigation] = HassKey("hecs_navigation")


class Navigation:
    """One admin browser at a time. A closed tab must not hold the lease."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store[dict[str, str]](hass, 1, "hecs.navigation")
        self.lock = asyncio.Lock()
        self.until = 0.0
        self.owner: int | None = None

    async def restore(self) -> None:
        """Respect later edits and removals, including deliberate opt-outs."""
        record = await self.store.async_load()
        if record and record.get("path") in (OVERVIEW, STANDALONE):
            self.hass.data[APP_PATH] = record["path"]

    async def request(self, browser: int, action: str, hidden: int = 0) -> str:
        """Acknowledge a verified location only after the browser reads it back."""
        async with self.lock:
            previous = self.hass.data.get(APP_PATH)
            if previous:
                return "done"
            if action == "claim":
                if monotonic() < self.until:
                    return "busy"
                self.until = monotonic() + 120
                self.owner = browser
                return "install"
            if browser != self.owner or monotonic() >= self.until:
                return "expired"
            self.owner = None
            self.until = 0.0
            if action == "retry":
                return "retry"
            path = OVERVIEW if action == "overview" else STANDALONE
            await self.store.async_save({"path": path})
            self.hass.data[APP_PATH] = path
            where = (
                "Overview, then the HECS tab"
                if path == OVERVIEW
                else "HECS in the sidebar"
            )
            message = (
                f"[Open HECS]({path}) from {where}. See power now, the energy plan "
                "and your configured devices in one place."
            )
            if hidden:
                message += (
                    " Previous HECS dashboards are still in Settings > Dashboards. "
                    "Turn on Show in sidebar there to bring a shortcut back."
                )
            persistent_notification.async_create(
                self.hass,
                message,
                title="Where to find HECS",
                notification_id="hecs_navigation",
            )
            return "done"


@websocket_command({"type": "hecs/home"})
@callback
def _home(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Use the same definitions as the dashboard actions. HA supplies permitted states."""
    try:
        hub = _hub(hass)
    except ServiceValidationError as err:
        # An open tab asks again until HECS is back. Raising here would make Home
        # Assistant log every one of those requests as an error.
        connection.send_error(msg["id"], "not_running", str(err))
        return
    connection.send_result(
        msg["id"],
        {
            "power": power_flow_card(hub),
            "compact": visual(hub, "control"),
            "energy": visual(hub, "energy")["cards"][0],
            "cars": visual(hub, "cars")["cards"][0] if hub.cars else None,
        },
    )


@websocket_command({"type": "hecs/support"})
@require_admin
@async_response
async def _support(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Only an administrator can request the local file, including in Watch only."""
    version = (await async_get_integration(hass, DOMAIN)).version
    try:
        hub = _hub(hass)
    except ServiceValidationError:
        connection.send_error(msg["id"], "not_running", "HECS is not ready")
        return
    connection.send_result(msg["id"], support.report(hub, str(version)))


_NAVIGATION_SCHEMA: dict[Any, Any] = {
    vol.Required("type"): "hecs/navigation",
    vol.Required("action"): vol.In(("claim", "retry", "overview", "standalone")),
    vol.Optional("hidden", default=0): vol.All(int, vol.Range(min=0, max=1000)),
}


@websocket_command(_NAVIGATION_SCHEMA)
@require_admin
@async_response
async def _navigation(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Only an authenticated administrator may change navigation."""
    hub = _hub(hass)
    state = await hass.data[NAV].request(id(connection), msg["action"], msg["hidden"])
    result: dict[str, Any] = {"state": state}
    if state == "install":
        result["classic"] = [build(hub), build_cars(hub)]
    connection.send_result(msg["id"], result)


async def async_install(hass: HomeAssistant) -> None:
    """Serve a new installation and remember completed migrations over restarts."""
    if NAV in hass.data or "websocket_api" not in hass.config.components:
        return
    navigation = Navigation(hass)
    await navigation.restore()
    hass.data[NAV] = navigation
    websocket_api.async_register_command(hass, _home)
    websocket_api.async_register_command(hass, _navigation)
    websocket_api.async_register_command(hass, _support)
