# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise the actual admin download boundary with fictional readings."""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.hecs import support
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import FRONIUS, GRID, House, part
from .test_cars import CAR
from .test_home import request

if TYPE_CHECKING:
    from custom_components.hecs.links import Links


async def test_only_admin_gets_minimal_report(
    house: House,
    hass_ws_client: WebSocketGenerator,
    hass_read_only_access_token: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass = house.hass
    assert await async_setup_component(hass, "websocket_api", {})
    await house.start(
        {"watch_only": True}, parts=[part("car", "ev", "Example identifier", CAR)]
    )
    guest = await hass_ws_client(hass, access_token=hass_read_only_access_token)
    start = len(caplog.records)
    denied = await request(guest, type="hecs/support")
    assert not denied["success"]
    assert denied["error"]["code"] == "unauthorized"
    for record in caplog.records[start:]:
        if (
            record.name.startswith("homeassistant.components.websocket_api.")
            and "(unauthorized)" in record.getMessage()
        ):
            caplog.records.remove(record)

    hub = house.hub
    hass.states.async_set(
        GRID,
        "unknown",
        {"unit_of_measurement": "Secret label", "friendly_name": "Secret label"},
    )
    hub.data.why = "Private warning at home, contact person@example.org"
    hub.data.problems["Secret code"] = "Secret label"
    hub.ai["note"] = "Secret model output"
    hub._planned_blind = True
    log = hass.data[support.LOG]
    log.capture(hub)
    admin = await hass_ws_client(hass)
    result = await request(admin, type="hecs/support")
    assert result["success"], result
    doc = result["result"]
    assert doc["schema"] == "hecs-support/1"
    assert doc["integration_version"] not in ("None", "")
    assert doc["status"]["watch_only"] is True
    assert not doc["status"]["control"]
    assert doc["status"]["problems"] == ["other"]
    assert doc["plan"]
    assert all(slot["soc_pct"] is None for slot in doc["plan"])
    assert len(doc["hours"]) == 24
    assert doc["cars"][0]["volts"] == 230
    assert doc["log"]["decisions"]
    grid = next(row for row in doc["sources"] if row["role"] == "grid_power")
    assert grid["status"] == "unknown"
    assert grid["unit"] == "other"
    text = json.dumps(doc, allow_nan=False).lower()
    for forbidden in (
        "secret",
        "example",
        "person@",
        "sensor.",
        "device_tracker",
        "private warning",
        "test car",
        hub.config_entry.entry_id,
    ):
        assert forbidden.lower() not in text
    assert house.sent() == []


def test_never_format_log_records_and_limit_memory() -> None:
    class Private:
        def __str__(self) -> str:
            raise AssertionError("private arguments were formatted")

    journal = support.SupportLog()
    for line in range(114):
        rec = logging.LogRecord(
            "custom_components.hecs.secret",
            logging.WARNING,
            "/private/path",
            line + 1,
            "sensitive %s",
            (Private(),),
            None,
        )
        journal.handle(rec)
    rec.name = "custom_components.unrelated"
    journal.handle(rec)
    data = journal.snapshot()
    assert len(data["warnings"]) == 100
    assert data["warnings_omitted"] == 14
    assert data["warnings"][0]["line"] == 15
    assert data["warnings"][0]["module"] == "integration"
    text = json.dumps(data)
    for word in ("sensitive", "private", "secret", "unrelated"):
        assert word not in text


async def test_rollover_and_unsubscribe(house: House) -> None:
    hass = house.hass
    entry = await house.start()
    first = hass.data[support.LOG]
    logger = logging.getLogger("custom_components.hecs")
    assert first in logger.handlers
    logging.getLogger("custom_components.hecs.coordinator").warning(
        "Fake report for %s", "private"
    )
    doc = await async_get_config_entry_diagnostics(hass, entry)
    assert doc["hecs_log"]["warnings"][-1]["module"] == "coordinator"
    assert "private" not in json.dumps(doc["hecs_log"])
    for i in range(65):
        house.hub.data.action = "charge" if i % 2 else "hold"
        first.capture(house.hub)
    assert len(first.snapshot()["decisions"]) == 60
    assert first.snapshot()["decisions_omitted"] > 0
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert first not in logger.handlers
    second = hass.data[support.LOG]
    assert second is not first
    assert second in logger.handlers
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert second not in logger.handlers
    assert support.LOG not in hass.data


async def test_hours_keep_gaps_zero_and_bad_numbers_distinct(house: House) -> None:
    await house.start()
    hub = house.hub
    now = int(dt_util.utcnow().timestamp()) // 3600 * 3600
    hub.ledger.rows.clear()
    hub.ledger.rows[now - 7200] = HourRow(now - 7200, pv=1.0, seconds=1200)
    hub.ledger.rows[now - 3600] = HourRow(
        now - 3600, load=float("nan"), pv=0.0, seconds=3600
    )
    doc = support.report(hub, "test")
    last = doc["hours"]
    assert last[-3]["status"] == "missing"
    assert last[-2]["status"] == "partial"
    assert "pv_kwh" not in last[-2]
    assert last[-1]["pv_kwh"] == 0
    assert last[-1]["load_kwh"] is None
    json.dumps(doc, allow_nan=False)


async def test_the_battery_test_can_be_posted(house: House) -> None:
    await house.start(FRONIUS)
    hub = house.hub
    doc = support.report(hub, "9.9.9")
    assert doc["battery_test"] == {
        "integration_version": "9.9.9",
        "connection": "fronius_modbus",
        "drivers": [],
        "makers": [],
        "result": "not_run",
        "steps": [],
    }
    hub.guard.selftest.load(
        {
            "results": [
                {"mode": "charge", "result": "passed", "note": "Secret note"},
                {"mode": "hold", "result": "failed", "note": "Secret note"},
            ]
        }
    )
    hub.guard.tested_for = hub.guard.settings_print()
    hub.inverter.preset = hub.inverter.preset and replace(
        hub.inverter.preset, key="direct"
    )
    hub.inverter.links = cast(
        "Links",
        SimpleNamespace(
            saved=[
                {
                    "driver": "sunspec",
                    "model": "Fronius Secret 10.0",
                    "serial": "Secret serial",
                    "host": "203.0.113.9",
                    "modes": ["hold"],
                },
                {"driver": "Secret driver", "model": "Secret", "modes": ["hold"]},
            ]
        ),
    )
    found = support.battery_test(hub, "9.9.9")
    assert found == {
        "integration_version": "9.9.9",
        "connection": "direct",
        "drivers": ["sunspec"],
        "makers": ["Fronius"],
        "result": "failed",
        "steps": [
            {"mode": "charge", "result": "passed"},
            {"mode": "hold", "result": "failed"},
        ],
    }


async def test_a_test_of_other_settings_is_not_reported(house: House) -> None:
    """A failed test stays after the inverter changes. It proves nothing about it."""
    await house.start(FRONIUS)
    hub = house.hub
    await hub.guard.async_test()
    assert support.battery_test(hub, "1")["result"] == "running"
    await hub.guard.async_stop_test()
    await house.tick()
    found = support.battery_test(hub, "1")
    assert found["result"] == "unclear"
    assert found["steps"]
    for other in ("the settings of another inverter", None):
        hub.guard.tested_for = other
        found = support.battery_test(hub, "1")
        assert found["result"] == "unknown", other
        assert found["steps"] == []
