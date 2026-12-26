# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A heartbeat is not a new visit, but a break between polls still is."""

from __future__ import annotations

import pytest

from .common import FLAT, House, part
from .test_cars import CAR, LEVEL, PLUG, POWER, Charger

TRACKER = CAR["tracker"]


async def _setup(house: House) -> Charger:
    charger = Charger(house)
    await charger.add()
    await house.start(
        {"plan": FLAT, "watch_only": True},
        [part("car", "car", "Test car", CAR)],
    )
    assert not house.hub.control
    assert house.hub.cars["car"].can_start
    return charger


def _evidence(house: House) -> None:
    put = house.hass.states.async_set
    put(PLUG, "on", force_update=True)
    put(POWER, "2300", {"unit_of_measurement": "W"}, force_update=True)
    put(LEVEL, "51", {"unit_of_measurement": "%"}, force_update=True)


async def _heartbeat(house: House) -> None:
    house.freezer.tick(0.001)
    house.hass.states.async_set(TRACKER, "home", force_update=True)
    await house.hass.async_block_till_done()


async def test_continuous_home_heartbeats_keep_evidence(house: House) -> None:
    charger = await _setup(house)
    vehicle = house.hub.cars["car"]
    for _ in range(3):
        house.freezer.tick(9.999)
        _evidence(house)
        await _heartbeat(house)
        states = house.hass.states
        assert states.get(TRACKER).last_changed > states.get(PLUG).last_reported
    await house.hub.async_refresh()
    assert vehicle.state.plugged is True
    assert vehicle.state.ready
    assert vehicle.state.home_kw == pytest.approx(2.3)
    assert vehicle.raw_soc == 51
    assert vehicle.can_start
    assert vehicle.home_charge_power() == pytest.approx(2.3)
    assert not charger.said()


@pytest.mark.parametrize(
    "break_state", ["not_home", "unknown", "unavailable", "removed", "restored"]
)
async def test_break_and_return_between_polls_needs_new_evidence(
    house: House, break_state: str
) -> None:
    charger = await _setup(house)
    vehicle = house.hub.cars["car"]
    states = house.hass.states
    house.freezer.tick(1)
    if break_state == "removed":
        states.async_remove(TRACKER)
    elif break_state == "restored":
        states.async_set(TRACKER, "home", {"restored": True}, force_update=True)
    else:
        states.async_set(TRACKER, break_state)
    # Neither another controller tick nor a vehicle.read between location events.
    assert not vehicle.can_start
    assert vehicle.home_charge_power() is None
    house.freezer.tick(1)
    _evidence(house)
    await _heartbeat(house)
    assert not vehicle.can_start
    state = vehicle.read()
    assert state.plugged is None
    assert state.soc is None
    assert state.home_kw == 0
    assert vehicle.home_charge_power() is None
    house.freezer.tick(1)
    _evidence(house)
    await _heartbeat(house)
    assert vehicle.read().home_kw == pytest.approx(2.3)
    assert vehicle.can_start
    assert not charger.said()


@pytest.mark.parametrize("force", [True, False])
async def test_stale_tracker_cannot_reuse_pre_return_reports(
    house: House, force: bool
) -> None:
    charger = await _setup(house)
    vehicle = house.hub.cars["car"]
    house.freezer.tick(901)
    _evidence(house)
    assert not vehicle.location_ok
    assert not vehicle.can_start
    assert vehicle.home_charge_power() is None
    house.freezer.tick(0.001)
    house.hass.states.async_set(TRACKER, "home", force_update=force)
    await house.hass.async_block_till_done()
    assert vehicle.read().plugged is None
    assert not vehicle.can_start
    house.freezer.tick(1)
    _evidence(house)
    assert vehicle.read().ready
    assert vehicle.can_start
    assert not charger.said()


async def test_reload_does_not_restore_continuity(house: House) -> None:
    charger = await _setup(house)
    previous = house.hub.cars["car"]
    house.freezer.tick(1)
    _evidence(house)
    await _heartbeat(house)
    assert previous.read().ready
    assert previous.can_start
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    current = house.hub.cars["car"]
    assert current is not previous
    assert not current.can_start
    assert current.home_charge_power() is None
    house.freezer.tick(1)
    _evidence(house)
    await _heartbeat(house)
    assert current.read().ready
    assert current.can_start
    assert not charger.said()
