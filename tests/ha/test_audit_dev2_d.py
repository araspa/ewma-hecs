# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Where the simulated house listens, as Home Assistant itself reads it."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.http.config import (
    async_get_and_load_store,
    async_load_config,
)
from homeassistant.core import HomeAssistant

from .common import House

ROOT = Path(__file__).resolve().parents[2]


def _demo() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dev_demo", ROOT / "dev" / "demo.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _boot(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    folder: Path,
    port: int,
    **options: Any,
) -> Any:
    """What Home Assistant would listen on, had the demo started it in `folder`."""
    with patch.object(asyncio, "create_subprocess_exec", AsyncMock()):
        await _demo().start(folder, port, **options)
    written = folder / ".storage" / "http"
    if written.exists():
        hass_storage["http"] = json.loads(written.read_text())
    return await async_load_config(hass, {})


async def test_sim_13_the_demo_listens_on_this_computer_only(
    hass: HomeAssistant, hass_storage: dict[str, Any], tmp_path: Path
) -> None:
    """The demo with its published login is open to this computer and no other."""
    conf = await _boot(hass, hass_storage, tmp_path, 8199)
    assert conf.get("server_host") == ["127.0.0.1"]
    assert conf["server_port"] == 8199
    # Not on trial: Home Assistant undoes a trial after five minutes by itself.
    store = await async_get_and_load_store(hass)
    assert store.pending is None
    assert store.revert_deadline is None


async def test_sim_13_the_network_option_opens_the_demo(
    hass: HomeAssistant, hass_storage: dict[str, Any], tmp_path: Path
) -> None:
    """Asked for by name, the demo listens on every interface again."""
    conf = await _boot(hass, hass_storage, tmp_path, 8199, network=True)
    assert "server_host" not in conf  # Home Assistant's own default: all of them
    assert conf["server_port"] == 8199


async def test_sim_13_a_used_folder_takes_the_port_and_address_of_this_start(
    hass: HomeAssistant, hass_storage: dict[str, Any], tmp_path: Path
) -> None:
    """What an earlier start left behind does not decide where this one listens."""
    stored = tmp_path / ".storage" / "http"
    stored.parent.mkdir()
    earlier = {
        "server_port": 8199,
        "cors_origins": [],
        "login_attempts_threshold": -1,
        "ip_ban_enabled": True,
        "ssl_profile": "modern",
        "use_x_frame_options": True,
        "created_at": "2026-01-01T00:00:00+00:00",
        "error": None,
        "error_message": None,
    }
    stored.write_text(
        json.dumps(
            {
                "version": 2,
                "minor_version": 2,
                "key": "http",
                "data": {
                    "stable": earlier,
                    "pending": None,
                    "yaml_migration_done": True,
                },
            }
        )
    )
    conf = await _boot(hass, hass_storage, tmp_path, 8200)
    assert conf["server_port"] == 8200
    assert conf.get("server_host") == ["127.0.0.1"]


async def test_lead_13_a_real_hecs_shows_its_plan_where_the_demo_looks(
    hass: HomeAssistant, house: House
) -> None:
    """The demo reads the plan and the learned days from the states HECS writes."""
    demo = _demo()

    def states() -> list[dict[str, Any]]:
        return [
            {"entity_id": s.entity_id, "attributes": dict(s.attributes)}
            for s in hass.states.async_all()
        ]

    assert not demo.ready(states(), learned=False)  # no HECS yet
    await house.start()
    assert demo.ready(states(), learned=False)
    assert not demo.ready(states(), learned=True)  # a new house has learned nothing
    learned = [s for s in states() if "days_learned" in s["attributes"]]
    assert learned
    assert all(s["entity_id"].startswith("sensor.") for s in learned)
