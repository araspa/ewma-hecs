# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The simulated house's first run, against Home Assistant's own first-run steps."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant.components.onboarding import async_is_onboarded
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

ROOT = Path(__file__).resolve().parents[2]


def _demo() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dev_demo", ROOT / "dev" / "demo.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_lead_24_the_first_run_sets_up_no_outside_service(
    hass: HomeAssistant,
    hass_client_no_auth: Any,
    hass_storage: dict[str, Any],
    local_auth: object,
    tmp_path: Path,
) -> None:
    """Making the demo house ready adds no integration that calls an outside service."""
    demo = _demo()
    demo.prepare(tmp_path, "canberra")
    seeded = tmp_path / ".storage" / "onboarding"
    if seeded.exists():  # what Home Assistant would read at its first start
        hass_storage["onboarding"] = json.loads(seeded.read_text())
    assert await async_setup_component(hass, "onboarding", {})
    await hass.async_block_till_done()

    with patch.object(
        hass.config_entries.flow, "async_init", new_callable=AsyncMock
    ) as flows:
        api = demo.Api(await hass_client_no_auth(), 0)
        api.base = ""  # the test client knows where Home Assistant is
        await api.login()
        await hass.async_block_till_done()

    assert sorted(call.args[0] for call in flows.call_args_list) == []
    # The control: the first run is still complete, with the demo user.
    assert async_is_onboarded(hass)
    owners = [u.name for u in await hass.auth.async_get_users() if u.is_owner]
    assert owners == ["Demo"]


def test_lead_24_a_later_start_keeps_what_home_assistant_wrote(tmp_path: Path) -> None:
    """A demo folder that has been used keeps its first-run record."""
    demo = _demo()
    written = tmp_path / ".storage" / "onboarding"
    written.parent.mkdir()
    written.write_text("{}")
    demo.prepare(tmp_path, "canberra")
    assert written.read_text() == "{}"
