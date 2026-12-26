# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A demand charge: the highest half hour in a daily window sets the month's cost."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.foresight import PAUSED

from .common import FLAT, GRID, TOU, House, at, part
from .test_cars import CAR, Charger
from .test_config_flow import to_plan

PUMP = "input_boolean.test_pump"
# A morning window keeps the test short; real plans are usually 4 pm to 9 pm.
DEMAND: dict[str, Any] = {
    "demand_rate": 0.5,
    "demand_start": "10:00",
    "demand_end": "14:00",
    "demand_days": "all",
    "demand_keep_under": 2.0,
}


def with_demand(plan: dict[str, Any] = FLAT, **changes: Any) -> dict[str, Any]:
    """Options with a demand charge in the plan."""
    return {"plan": {**plan, **DEMAND, **changes}}


async def add_pump(house: House) -> Any:
    """A 1 kW pool pump that runs on spare sun."""
    assert await async_setup_component(
        house.hass, "input_boolean", {"input_boolean": {"test_pump": {}}}
    )
    house.extra = lambda: 1.0 if house.hass.states.is_state(PUMP, "on") else 0.0
    return part(
        "load",
        "pump",
        "Test pump",
        {"name": "Test pump", "kind": "pool", "entity": PUMP, "kw": 1.0},
    )


async def test_the_peak_is_measured(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T09:58"))
    house.battery, house.load = 0.0, 3.0
    await house.start(with_demand())
    await house.minutes(34)
    assert float(house.state("sensor", "demand_peak")) == pytest.approx(3.0, abs=0.1)
    attrs = house.attributes("sensor", "demand_peak")
    assert attrs["window"] == "10:00 to 14:00"
    assert attrs["limit_kw"] == pytest.approx(3.0, abs=0.1)
    assert attrs["last_month_kw"] is None
    # Three kW for every day of June at 0.5 a kW a day.
    assert float(house.state("sensor", "demand_cost")) == pytest.approx(45, abs=2)
    assert house.attributes("sensor", "demand_cost")["days_in_month"] == 30
    assert house.attributes("sensor", "demand_cost")["rate"] == 0.5
    assert house.sent() == []


async def test_a_pump_waits_for_the_half_hour(house: House) -> None:
    pump = await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.battery, house.pv, house.load = 0.0, 3.0, 0.5
    await house.start(with_demand(), [pump])
    await house.control()
    await house.minutes(6)
    assert house.hass.states.is_state(PUMP, "on")
    house.load = 6.0  # the oven and the kettle
    await house.minutes(1.5)
    assert house.hass.states.is_state(PUMP, "off")
    assert house.state("sensor", "pump_load_status") == PAUSED
    await house.minutes(2)
    assert house.state("sensor", "pump_load_status") == PAUSED


async def test_watch_only_never_pauses_anything(house: House) -> None:
    pump = await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.battery, house.load = 0.0, 6.0
    await house.start(with_demand(), [pump])
    await house.call("input_boolean.turn_on", PUMP)
    house.calls.clear()
    await house.minutes(5)
    assert house.hub.foresight.guard
    assert house.sent() == []
    assert house.hass.states.is_state(PUMP, "on")


async def test_vetoed_start_never_claims_a_later_manual_run(house: House) -> None:
    pump = await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.battery, house.load = 0.0, 6.0
    await house.start(with_demand(), [pump])
    await house.control()
    await house.minutes(3)
    guard = house.hub.foresight
    assert guard.guard
    load = house.hub.loads["pump"]
    now = dt_util.now().timestamp()
    load.command = load.control.decide("cheap", now, False, 0.0, cheap=True)
    assert load.command.on
    guard.hold_load(load, "cheap", now)
    assert load.command.on is None
    assert load.command.reason == PAUSED
    assert not load.control.ours
    assert load.control.awaiting_on is None
    assert load.control.switched_at == float("-inf")
    await house.call("input_boolean.turn_on", PUMP)
    await house.minutes(1)
    assert guard.guard
    assert house.hass.states.is_state(PUMP, "on")
    assert not load.control.ours


async def test_a_car_waits_but_charge_now_does_not(house: House) -> None:
    car = Charger(house)
    await car.add()
    house.soc, house.battery, house.load = 100, 0.0, 2.5
    house.freezer.move_to(at("2026-06-11T00:02"))
    options = with_demand(TOU, demand_start="00:00", demand_end="06:00")
    await house.start(options, [part("car", "car", "Test car", CAR)])
    await house.control()
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option="cheap"
    )
    await house.minutes(3)
    assert not car.on
    assert house.state("sensor", "car_car_status") == PAUSED
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option="now"
    )
    await house.minutes(2)
    assert car.on
    assert car.amps == 32


async def test_cars_draw_only_the_room_left(house: House) -> None:
    await Charger(house).add()
    house.soc, house.battery, house.load = 100, 0.0, 0.5
    house.freezer.move_to(at("2026-06-11T00:02"))
    options = with_demand(TOU, demand_start="00:00", demand_end="06:00")
    await house.start(options, [part("car", "car", "Test car", CAR)])
    await house.minutes(1)
    room = house.hub.foresight.import_limit(house.hub.import_limit)
    assert room < house.hub.import_limit
    assert room == pytest.approx(2.0, abs=0.5)


async def test_no_demand_charge_after_an_upgrade(house: House) -> None:
    entry = await house.start()
    await house.tick()
    hub = house.hub
    assert hub.foresight.demand is None
    registry = er.async_get(house.hass)
    for key in ("demand_peak", "demand_cost"):
        assert (
            registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{key}")
            is None
        )
    now = dt_util.utcnow().timestamp()
    assert hub.foresight.import_limit(hub.import_limit) == hub.import_limit
    limits = hub.limits()
    assert hub.foresight.limits(limits, now) is limits
    assert all(s.peak_kw == 0 for s in hub.slots)
    assert "demand" not in hub.data.problems


async def test_the_window_is_planned_with_its_cost(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T08:00"))
    await house.start(with_demand())
    await house.tick()
    hub = house.hub
    marked = [s for s in hub.slots if s.peak_kw > 0]
    assert marked
    assert all(10 <= s.start.hour < 14 for s in marked)
    limits = hub.foresight.limits(hub.limits(), dt_util.utcnow().timestamp())
    assert limits.peak_cost == pytest.approx(0.5 * 30)


async def test_the_peak_survives_a_restart(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T09:58"))
    house.battery, house.load = 0.0, 3.0
    entry = await house.start(with_demand())
    await house.minutes(34)
    peak = house.state("sensor", "demand_peak")
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    house.load = 0.5
    await house.tick()
    assert house.state("sensor", "demand_peak") == peak


async def test_last_month_is_kept(house: House) -> None:
    house.freezer.move_to(at("2026-06-30T09:58"))
    house.battery, house.load = 0.0, 3.0
    await house.start(with_demand())
    await house.minutes(34)
    await house.jump(at("2026-07-01T09:00"))
    attrs = house.attributes("sensor", "demand_peak")
    assert attrs["last_month_kw"] == pytest.approx(3.0, abs=0.1)
    assert house.state("sensor", "demand_peak") == "unknown"
    assert house.hub.foresight.last_month["cost"] == pytest.approx(45, abs=2)


async def test_unknown_grid_readings_are_not_guessed(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T09:58"))
    house.battery, house.load = 0.0, 3.0
    await house.start(with_demand())
    house.silent = True
    house.hass.states.async_set(GRID, "unavailable")
    await house.minutes(34)
    assert house.state("sensor", "demand_peak") == "unknown"
    assert not house.hub.foresight.guard


async def test_settings_that_make_no_sense(
    house: House, caplog: pytest.LogCaptureFixture
) -> None:
    await house.start(with_demand(demand_keep_under="lots"))
    await house.tick()
    hub = house.hub
    assert hub.foresight.demand is None
    assert hub.data.problems["demand"].startswith(
        "The demand charge settings do not make sense"
    )
    assert "Demand charge ignored" in caplog.text


async def test_the_words(house: House) -> None:
    await house.start(with_demand())
    await house.tick()
    names = {
        "demand_peak": "Highest half hour this month",
        "demand_cost": "Demand charge this month",
    }
    for key, name in names.items():
        assert house.attributes("sensor", key)["friendly_name"].endswith(name)
    assert house.attributes("sensor", "demand_peak")["unit_of_measurement"] == "kW"


async def test_the_wizard_asks_for_it(
    hass: Any, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)
    walk = await to_plan(hass)
    await walk.answer("plan", template="flat", price_unit="small")
    await walk.answer(
        "plan_rates",
        base_rate=31,
        demand_rate=50,
        demand_start="16:00:00",
        demand_end="21:00:00",
        demand_keep_under=3,
    )
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    plan = walk.done["plan"]
    assert plan["demand_rate"] == 0.5
    assert plan["demand_start"] == "16:00"
    assert plan["demand_end"] == "21:00"
    assert plan["demand_days"] == "all"
    assert plan["demand_keep_under"] == 3


async def test_the_wizard_without_it(
    hass: Any, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)
    walk = await to_plan(hass)
    await walk.answer("plan", template="flat", price_unit="small")
    await walk.answer("plan_rates", base_rate=31)
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    assert "demand_rate" not in walk.done["plan"]
