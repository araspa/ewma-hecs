# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the saved state may claim after a restart: whose switch, and which run."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import HecsCoordinator

from . import test_load_boost as boost
from .common import FLAT, House, at
from .test_audit_coord_life import OFF, ON, crash, start_again, stop
from .test_audit_ctl_b import OTHER, sunny_pump
from .test_audit_ev_a import Wallbox, restart
from .test_loads import PUMP, add_pump, device, pump
from .test_morning_transfer import setup_hub

OTHER_TANK = "water_heater.other_tank"


def edit(house: House, key: str, **data: Any) -> None:
    """Change the answers of one load while HECS does not run."""
    assert house.entry
    assert house.entry.state is not ConfigEntryState.LOADED
    sub = house.entry.subentries[key]
    house.hass.config_entries.async_update_subentry(
        house.entry, sub, data={**sub.data, **data}
    )


async def enable(house: House, on: bool) -> None:
    """The owner disables HECS, or enables it again."""
    assert house.entry
    await house.hass.config_entries.async_set_disabled_by(
        house.entry.entry_id, None if on else ConfigEntryDisabler.USER
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)


async def waiting_run(house: House) -> None:
    """Somebody asks for an hour of the pump, but there is no room for it yet.

    The house uses 0.5 of the 1.0 kW it may take, and the pump needs 1 kW.
    """
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T19:00:10"))
    house.battery = 0.0
    grid = {"has_solar": False, "has_battery": False, "import_limit": 1.0}
    await house.start({**grid, "plan": FLAT}, [pump()])
    await house.control()
    await house.minutes(1)
    await house.call("hecs.run_load", device_id=device(house, "pump"), minutes=60)
    assert house.sent() == []


# --------------------------------------------------------------- control-08


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        pytest.param(
            {"name": "Renamed pump"},
            [(OFF, {"entity_id": PUMP})],
            id="same_plug_control",
        ),
        pytest.param(
            {"entity": OTHER},
            [(OFF, {"entity_id": PUMP})],
            id="another_plug",
        ),
    ],
)
async def test_control_08_a_plug_picked_while_hecs_was_down_is_not_ours(
    house: House, changed: dict[str, Any], expected: list[Any]
) -> None:
    """HECS only switches off the plug it switched on, not one picked since then."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(6)
    assert house.sent() == [(ON, {"entity_id": PUMP})]
    await stop(house)
    await house.call("input_boolean.turn_on", OTHER)  # by hand
    edit(house, "pump", **changed)
    house.pv = 0.0
    house.calls.clear()
    await start_again(house)
    # Five minutes for a cloud and 15 for the shortest run, so 25 is plenty.
    await house.minutes(25)
    assert house.sent() == expected
    assert house.hass.states.is_state(OTHER, "on")


async def test_control_08_a_plug_picked_while_disabled_is_not_ours(
    house: House,
) -> None:
    """Disable HECS, pick another plug, enable it: the other plug stays on."""
    await sunny_pump(house)
    states = house.hass.states  # behind either plug is a device of 1 kW
    house.extra = lambda: 1.0 * sum(states.is_state(x, "on") for x in (PUMP, OTHER))
    await house.control()
    await house.minutes(6)
    await enable(house, False)
    assert house.sent() == [(ON, {"entity_id": PUMP}), (OFF, {"entity_id": PUMP})]
    await house.call("input_boolean.turn_on", OTHER)  # by hand
    edit(house, "pump", entity=OTHER)
    house.pv = 0.0
    house.calls.clear()
    house.freezer.tick(7200)
    house.report()
    await enable(house, True)
    assert house.hub.control
    await house.minutes(25)
    assert house.sent() == []
    assert house.hass.states.is_state(OTHER, "on")


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        pytest.param({"kw": 0.9}, [(ON, {"entity_id": PUMP})], id="same_plug_control"),
        pytest.param({"entity": OTHER}, [], id="another_plug"),
    ],
)
async def test_control_08_a_run_asked_for_does_not_move_to_another_plug(
    house: House, changed: dict[str, Any], expected: list[Any]
) -> None:
    """A run was asked for on the old plug. The new one is not started for it."""
    await waiting_run(house)
    await stop(house)
    house.hass.states.async_set(OTHER, "off")
    edit(house, "pump", **changed)
    house.load = 0.0  # now there is room
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == expected


async def test_control_08_another_tank_keeps_its_own_temperature(
    hass: HomeAssistant, house: House
) -> None:
    """The setting HECS raised belongs to the old tank and is not written to a new one.

    HECS raised the old tank from 60 to 70. The owner has the other tank at 70.
    """
    await boost.sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert boost.writes(house) == [70]
    await enable(house, False)
    assert boost.writes(house) == [70, 60]
    hass.states.async_set(
        OTHER_TANK, "off", {"temperature": 70, "min_temp": 40, "max_temp": 80}
    )
    edit(house, "tank", entity=OTHER_TANK)
    house.pv = 0.0
    house.calls.clear()
    house.freezer.tick(120)
    house.report()
    await enable(house, True)
    await house.minutes(5)
    heater = [f"water_heater.{x}" for x in ("turn_on", "turn_off", "set_temperature")]
    assert house.sent(*heater) == []


# --------------------------------------------------------------- control-06


@pytest.mark.parametrize(
    "waited",
    [pytest.param(16, id="after_a_save_control"), pytest.param(2, id="soon")],
)
async def test_control_06_a_run_that_still_waits_survives_a_power_cut(
    house: House, hass_storage: dict[str, Any], waited: int
) -> None:
    """A run somebody asked for starts after a power cut, if it could not before."""
    await waiting_run(house)
    await house.minutes(waited)
    assert house.sent() == []
    await crash(house, hass_storage)
    house.load = 0.0  # now there is room
    await start_again(house)
    await house.minutes(3)
    assert house.sent() == [(ON, {"entity_id": PUMP})]


@pytest.mark.parametrize(
    "after_s", [pytest.param(30, id="after_an_update_control"), 10]
)
async def test_control_06_a_stop_by_hecs_is_not_taken_for_a_stop_by_hand(
    house: House, hass_storage: dict[str, Any], after_s: int
) -> None:
    """HECS stopped the pump for a cloud, so after a power cut it may start it again."""
    await sunny_pump(house)
    await house.control()
    await house.minutes(20)
    house.pv = 0.0
    while house.hass.states.is_state(PUMP, "on"):
        await house.tick()
    assert house.sent() == [(ON, {"entity_id": PUMP}), (OFF, {"entity_id": PUMP})]
    await house.tick(seconds=after_s)
    await crash(house, hass_storage)
    house.pv = 5.0
    house.calls.clear()
    await start_again(house)
    await house.minutes(25)
    assert house.sent() == [(ON, {"entity_id": PUMP})]


# ------------------------------------------------------------------- ev-01


@pytest.fixture
async def early(house: House, monkeypatch: pytest.MonkeyPatch) -> Wallbox:
    """A parked car at 04:53, before a day of 2.5 kW of sun from 6 to 17 o'clock."""
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85
    box = Wallbox(house)
    await box.add()

    def forecast(_hub: HecsCoordinator) -> dict[int, float]:
        start = int(dt_util.now().timestamp()) // 1800 * 1800
        slots = range(start, start + 48 * 3600, 1800)
        clock = {ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)) for ts in slots}
        return {ts: 2.5 if 6 <= clock[ts].hour < 17 else 0.0 for ts in slots}

    monkeypatch.setattr(HecsCoordinator, "solar_slots", forecast)
    monkeypatch.setattr(HecsCoordinator, "expected_load", lambda _hub, _when: 0.5)
    await setup_hub(house)
    await house.minutes(3)
    assert box.on
    assert house.hub._morning_active == "car"
    return box


@pytest.mark.parametrize("full", [pytest.param(False, id="reload_control"), True])
async def test_ev_01_a_top_up_still_ends_at_five_after_a_restart(
    house: House, early: Wallbox, full: bool
) -> None:
    """The top-up from the battery has to end by 05:00, not when a cloud would."""
    if full:
        await restart(house, early, down_s=180)
    else:
        await stop(house)
        house.freezer.tick(180)
        early._report(180)
        house.calls.clear()
        await start_again(house)
    assert dt_util.now().hour == 5
    await house.tick()
    assert not early.on
    assert ("off", None) in early.said()
    assert house.hub._morning_active is None


async def test_ev_01_a_restart_does_not_end_the_charge_of_somebody_else(
    house: House, early: Wallbox
) -> None:
    """Another current after the restart means that somebody took the car over."""
    await stop(house)
    early.leave()
    house.freezer.tick(180)
    early.held = (True, 20.0)
    house.calls.clear()
    early.back()
    assert house.entry
    assert await house.hass.config_entries.async_setup(house.entry.entry_id)
    await house.minutes(7)
    assert early.on
    assert early.said() == []
    assert house.hub._morning_active is None
