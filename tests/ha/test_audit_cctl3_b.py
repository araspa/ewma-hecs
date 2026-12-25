# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Loads and cars: half a start, a shared switch, a watched car, an empty house."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import HecsCoordinator
from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, TOU, House, at, part
from .test_audit_ctl_b import OTHER, delete, sunny_pump
from .test_audit_ev2_a import COOL, COOL_TO, OFF, ON, STOP, refuse, warm_room
from .test_audit_ev_b import Wallbox
from .test_car_timer import TIMER
from .test_cars import CAR, PLUG, SWITCH, choose
from .test_loads import PUMP, add_pump, device, pump
from .test_morning_transfer import setup_hub

WATCHED = {"switch": "", "current": ""}
SHARED = "Not controlled, because its switch is used twice"


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# ----------------------------------------------------------------------- lead-69


@pytest.mark.parametrize(
    ("hours", "household", "text"),
    [
        ({}, "away", "Not needed while the house is empty"),
        # Control: at noon these hours really are over, and somebody is at home.
        ({"from": "22:00", "to": "06:00"}, "normal", "Outside its allowed hours"),
    ],
    ids=["away", "hours_control"],
)
async def test_lead_69_hot_water_says_the_house_is_empty(
    house: House, sky: Any, hours: dict[str, str], household: str, text: str
) -> None:
    """In Away the status does not blame allowed hours that nobody set."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    house.pv, house.soc = 6.0, 100
    await house.start({"plan": FLAT}, [pump(kind="hot_water", **hours)])
    await house.control()
    await house.call(
        "select.select_option", house.entity("select", "household"), option=household
    )
    await house.minutes(5)
    assert house.state("sensor", "pump_load_status") == text
    assert house.sent() == []


# ----------------------------------------------------------------------- lead-48


async def test_lead_48_a_load_deleted_right_after_half_a_start_is_stopped(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """The air conditioner went on, only its temperature was refused. It is ours."""
    unit = await warm_room(house, sky)
    refuse(house, unit, "set_temperature", HomeAssistantError("No"))
    await house.call("hecs.run_load", device_id=device(house, "air"), minutes=60)
    while not unit.calls:
        await house.tick()
    assert unit.calls == [COOL, COOL_TO]
    await delete(house, "air")
    caplog.clear()
    assert unit.calls == [COOL, COOL_TO, STOP]


async def test_lead_48_control_a_refused_start_is_not_stopped(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture
) -> None:
    """When the start itself was refused, there is nothing of HECS's to stop."""
    unit = await warm_room(house, sky)
    refuse(house, unit, "set_hvac_mode", HomeAssistantError("No"))
    await house.call("hecs.run_load", device_id=device(house, "air"), minutes=60)
    while not unit.calls:
        await house.tick()
    await delete(house, "air")
    caplog.clear()
    assert unit.calls == [COOL]


# --------------------------------------------------------------------- energy-07


@pytest.mark.parametrize(
    ("data", "base_kw"),
    [
        # By hand: 1 kW of house and 7.36 kW of car. HECS never books this car.
        (WATCHED, 8.36),
        # Control: a car HECS switches may be drawing part of it, so it is unknown.
        ({}, None),
    ],
    ids=["watched", "switch_control"],
)
async def test_energy_07_a_watched_car_does_not_stop_the_learning(
    house: House, box: Wallbox, data: dict[str, str], base_kw: float | None
) -> None:
    """A car that always counts as house use leaves nothing unclear."""
    house.load = 1.0
    box.stuck_on = True  # started at the car, not by HECS
    box.missing = (PLUG,)
    house.freezer.move_to(at("2026-06-10T10:59:40"))
    parts = [part("car", "car", "Test car", {**CAR, **data})]
    await house.start({"plan": FLAT}, parts)
    await house.minutes(5)
    now = house.hub.data.base_kw
    assert now == (base_kw and pytest.approx(base_kw, abs=0.01))
    assert bool(house.hub.unclear_s) is (base_kw is None)


@pytest.mark.parametrize(
    ("data", "target"),
    [
        # Six hours of 1 kWh without the car, 0.949 of it left after the inverter:
        # 6.32 kWh of a 10 kWh battery on top of the lowest level of 10 %.
        ({**TIMER, "current": ""}, 73.2),
        ({}, 73.2),  # control: a car with a switch was always taken out
        (WATCHED, 100.0),  # control: 24 kWh, more than the battery holds
    ],
    ids=["timer", "switch_control", "watched_control"],
)
async def test_energy_07_the_peak_target_leaves_out_a_car_with_a_timer(
    house: House, box: Wallbox, sky: Any, data: dict[str, str], target: float
) -> None:
    """A car HECS books by its timer is not bought for a second time."""
    box.plugged = False
    when = at("2026-06-10T12:00:10")
    house.freezer.move_to(when)
    house.soc = 50.0
    own = {**TOU, "export_rate": 0, "base_rate": 0.10}
    parts = [part("car", "car", "Test car", {**CAR, **data})]
    await house.start({"watch_only": True, "plan": own}, parts)
    for ago in range(1, 15):
        for hour in range(15, 21):
            start = (when - timedelta(days=ago)).replace(hour=hour, second=0)
            ts = int(start.timestamp())
            row = HourRow(ts, load=4.0, ev=3.0, seconds=3600)
            house.hub.ledger.rows[ts] = row
    await house.call("switch.turn_on", house.entity("switch", "protect_peak"))
    await house.tick(2)
    found = house.attributes("sensor", "why")["peak_protection"]
    assert found["target_soc"] == pytest.approx(target, abs=0.5)
    assert house.written() == []


# ---------------------------------------------------------------------- setup-05


def second(entity: str) -> Any:
    """Another load, on the plug given."""
    data = {"name": "Second", "kind": "other", "entity": entity, "kw": 1.0}
    return part("load", "second", "Second", data)


def blocked(house: House) -> dict[str, str]:
    """What Health says about cars and loads."""
    found = house.hub.data.problems
    return {k: v for k, v in found.items() if k.startswith(("car_", "load_"))}


def told(name: str) -> str:
    """What Health says about a load whose switch is used twice."""
    return (
        f"{name}: not controlled. Another car or load in HECS uses the same switch. "
        "Give each its own switch in settings."
    )


async def test_setup_05_two_loads_on_one_switch_are_left_alone(
    house: House, sky: Any
) -> None:
    """Two loads saved with one switch would switch each other, so neither runs."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 5.0
    await house.start(parts=[pump(), second(PUMP)])
    await house.control()
    await house.minutes(10)
    with pytest.raises(HomeAssistantError, match="HECS does not control Test pump"):
        await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    await house.minutes(3)
    assert house.sent() == []
    assert blocked(house) == {
        "load_pump": told("Test pump"),
        "load_second": told("Second"),
    }
    assert house.state("sensor", "pump_load_status") == SHARED
    assert house.state("sensor", "second_load_status") == SHARED


async def test_setup_05_control_two_loads_with_their_own_switch_run(
    house: House, sky: Any
) -> None:
    """With a switch each, spare sun runs both loads and Health is quiet."""
    await sunny_pump(house)
    entry = house.entry
    assert entry
    house.hass.config_entries.async_add_subentry(entry, saved(OTHER))
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.control()
    await house.minutes(10)
    on = [data["entity_id"] for _, data in house.sent(ON)]
    assert sorted(on) == sorted([PUMP, OTHER])
    assert house.sent(OFF) == []
    assert blocked(house) == {}


def saved(entity: str) -> ConfigSubentry:
    """A second load, as an older version of HECS could save it."""
    found = second(entity)
    return ConfigSubentry(
        data=found["data"],
        subentry_id="second",
        subentry_type="load",
        title="Second",
        unique_id=None,
    )


async def test_setup_05_a_load_that_hecs_started_is_still_switched_off(
    house: House, sky: Any
) -> None:
    """The clash comes while the pump runs for HECS. It gets its stop, once."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    assert house.entry
    house.hass.config_entries.async_add_subentry(house.entry, saved(PUMP))
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(10)
    assert house.sent() == [(ON, {"entity_id": PUMP}), (OFF, {"entity_id": PUMP})]


async def test_setup_05_a_car_and_a_load_on_one_switch_are_left_alone(
    house: House, box: Wallbox, sky: Any
) -> None:
    """A charger that is also saved as a load is switched by neither of them."""
    house.pv = 5.0
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    parts = [part("car", "car", "Test car", CAR), second(SWITCH)]
    await house.start({"plan": FLAT}, parts)
    await house.control()
    await choose(house, "solar")
    await house.minutes(10)
    assert house.sent() == []
    assert blocked(house) == {
        "car_car": "Test car: charging blocked. Check for shared vehicle sensors "
        "or controls in settings.",
        "load_second": told("Second"),
    }


# ------------------------------------------------------------------------- ev-02


@pytest.mark.parametrize(
    "missing", [(), (CAR["tracker"],), (PLUG,)], ids=["control", "place", "plug"]
)
async def test_ev_02_a_top_up_ends_at_five_after_a_plug_gap(
    house: House,
    box: Wallbox,
    monkeypatch: pytest.MonkeyPatch,
    missing: tuple[str, ...],
) -> None:
    """A top-up from the battery ends by 05:00, also when a report went missing.

    The gap is one update, just before the hour. HECS sends nothing during it.
    """
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85

    def forecast(_hub: HecsCoordinator) -> dict[int, float]:
        start = int(dt_util.now().timestamp()) // 1800 * 1800
        slots = range(start, start + 48 * 3600, 1800)
        clock = {ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)) for ts in slots}
        return {ts: 2.5 if 6 <= clock[ts].hour < 17 else 0.0 for ts in slots}

    monkeypatch.setattr(HecsCoordinator, "solar_slots", forecast)
    monkeypatch.setattr(HecsCoordinator, "expected_load", lambda _hub, _when: 0.5)
    await setup_hub(house)
    while dt_util.now() < at("2026-06-10T04:59:30"):
        await house.tick()
    assert box.on
    house.calls.clear()
    box.missing = missing
    await house.tick()
    box.missing = ()
    await house.tick(2)
    assert not box.on
    assert ("off", None) in box.said()
