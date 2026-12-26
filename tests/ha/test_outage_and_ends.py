# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A charge with an end meets a grid outage, and a daily limit meets a replay."""

# ruff: noqa: F811

from __future__ import annotations

import json
from pathlib import Path

import pytest
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from .common import House, part
from .test_allowance import FREE
from .test_cars import CAR, Charger
from .test_grid_off import begin, car, grid  # noqa: F401
from .test_loads import add_pump, pump
from .test_replay import _download, _run
from .test_timed_charge import chosen, mode, pick


async def test_an_amount_waits_out_an_outage(house: House, car: Charger) -> None:
    """Waiting for the grid is not a full car, and nothing is counted meanwhile."""
    car.soc = 20
    await begin(house, [part("car", "car", "Test car", CAR)])
    await pick(house, "10kwh")
    await house.minutes(6)
    assert car.on
    added = house.hub.cars["car"].ask.added_kwh
    assert added > 0
    house.hub.cars["car"].control.outside_stops = 2  # the charger lost power too
    await grid(house, "off")
    await house.minutes(20)
    assert not car.on
    assert chosen(house) == "10kwh"
    assert mode(house) == "now"
    assert house.hub.cars["car"].ask.added_kwh == pytest.approx(added, abs=0.15)
    house.hub.cars["car"].control.outside_stops = 0
    await grid(house, "on")
    await house.minutes(8)
    assert car.on
    assert house.hub.cars["car"].ask.added_kwh > added


async def test_a_time_that_ends_in_an_outage_is_over(
    house: House, car: Charger
) -> None:
    """The car stays off when the grid is back, in the mode it had before."""
    car.soc = 20
    await begin(house, [part("car", "car", "Test car", CAR)])
    before = mode(house)
    await pick(house, "1h")
    await house.minutes(6)
    assert car.on
    await grid(house, "off")
    await house.minutes(60)
    assert not car.on
    assert chosen(house) == "off"
    assert mode(house) == before != "now"
    await grid(house, "on")
    await house.minutes(10)
    assert not car.on


@pytest.mark.parametrize("battery", [True, False])
async def test_a_plan_with_a_daily_limit_replays_without_its_name(
    house: House, hass_ws_client: WebSocketGenerator, tmp_path: Path, battery: bool
) -> None:
    """The report names no price period and no real day, and still plans the same."""
    await add_pump(house)
    charger = Charger(house)
    await charger.add()
    house.extra = charger.kw
    house.load, house.pv = 1.0, 0.0
    assert await async_setup_component(house.hass, "websocket_api", {})
    plan = {**FREE, "windows": [{**FREE["windows"][0], "name": "Secret hours"}]}
    options = {"plan": plan} | ({} if battery else {"has_battery": False})
    await house.start(
        options,
        parts=[
            part("car", "car", "Test car", CAR),
            pump(name="Pump", daily_minutes=120),
        ],
    )
    for key in ("car_car_mode", "pump_load_mode"):
        await house.call(
            "select.select_option", house.entity("select", key), option="smart"
        )
    await house.control()
    await house.tick(3)
    assert any(slot.tier for slot in house.hub.slots)
    doc = await _download(house, hass_ws_client)
    replay = doc["planner_replay"]
    tiers = [s["tier"] for s in replay["inputs"]["slots"] if s["tier"]]
    assert tiers[0]["key"] == "limit 1"
    assert tiers[0]["limit"] == 2.0
    text = json.dumps(replay)
    assert "Secret" not in text
    assert "2026" not in text
    assert _run(tmp_path, doc) == 0
