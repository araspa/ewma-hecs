# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise the real overnight decision and actuator against a simulated charger."""

from __future__ import annotations

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import HecsCoordinator
from custom_components.hecs.core import ev

from .common import FLAT, GRID, House, at, part
from .test_cars import AMPS, CAR, SWITCH, Charger, choose


@pytest.fixture
async def parked(house: House, monkeypatch: pytest.MonkeyPatch) -> Charger:
    """An opted-out parked car and a high-confidence free daytime refill."""
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85
    charger = Charger(house)
    await charger.add()

    def forecast(_hub):
        start = int(dt_util.now().timestamp()) // 1800 * 1800
        return {
            ts: 2.5
            if 6 <= dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour < 17
            else 0.0
            for ts in range(start, start + 48 * 3600, 1800)
        }

    monkeypatch.setattr(HecsCoordinator, "solar_slots", forecast)
    monkeypatch.setattr(HecsCoordinator, "expected_load", lambda _hub, _when: 0.5)
    return charger


async def setup_hub(house: House, *, watch=False, credit=0.0):
    await house.start(
        {"plan": {**FLAT, "export_rate": credit}, "watch_only": watch},
        [part("car", "car", "Test car", CAR)],
    )
    if not watch:
        await house.control()
    assert house.state("switch", "car_morning_solar") == "off"
    assert house.state("select", "car_car_mode") == "solar"
    await house.minutes(2)
    await house.call("switch.turn_on", house.entity("switch", "car_morning_solar"))


async def test_opt_in_starts_a_real_charge_then_stops_at_five(
    house: House, parked: Charger
):
    await setup_hub(house)
    assert not parked.on
    assert parked.said() == []
    await house.minutes(3)
    assert parked.on, house.hub.cars["car"].command
    assert house.hub._morning_active == "car"
    assert parked.said()[0][0] == "amps"
    assert parked.said()[1] == ("on", None)
    assert 0 < parked.kw() <= 5 - house.load
    assert float(house.hass.states.get(GRID).state) <= 0
    assert "before morning solar" in house.state("sensor", "car_car_status")
    await house.minutes(2)
    assert dt_util.now().hour == 5
    assert not parked.on
    assert house.hub._morning_active is None
    assert ("off", None) in parked.said()


async def test_watch_only_previews_and_never_writes(house: House, parked: Charger):
    await setup_hub(house, watch=True)
    await house.minutes(1)
    assert "would top up" in house.state("sensor", "car_car_status")
    # Unlike an active charger, a preview never begins the start countdown.
    # At 04:58 there is no longer enough time to start safely from scratch.
    await house.minutes(2)
    assert "Too little spare power or time" in house.state("sensor", "car_car_status")
    assert not parked.on
    assert parked.said() == []
    assert house.hub._morning_active is None


@pytest.mark.parametrize("cut", ["opt_out", "lost_solar"])
async def test_active_transfer_stops_when_permission_or_refill_is_lost(
    house: House, parked: Charger, monkeypatch: pytest.MonkeyPatch, cut: str
):
    await setup_hub(house)
    await house.minutes(3)
    assert parked.on
    if cut == "opt_out":
        await house.call("switch.turn_off", house.entity("switch", "car_morning_solar"))
    else:
        monkeypatch.setattr(HecsCoordinator, "solar_slots", lambda _hub: {})
        house.hub.replan()
    await house.tick()
    assert not parked.on
    assert house.hub._morning_active is None


async def test_owner_charge_now_survives_the_deadline(house: House, parked: Charger):
    await setup_hub(house)
    await house.minutes(3)
    assert parked.on
    await choose(house, ev.NOW)
    house.calls.clear()
    await house.minutes(3)
    assert parked.on
    assert ("off", None) not in parked.said()
    assert house.hub._morning_active is None


async def test_manually_started_charger_is_left_alone(house: House, parked: Charger):
    await setup_hub(house)
    await house.call("input_number.set_value", AMPS, value=8)
    await house.call("input_boolean.turn_on", SWITCH)
    house.calls.clear()
    await house.minutes(6)
    assert parked.on
    assert parked.amps == 8
    assert parked.said() == []


@pytest.mark.parametrize("block", ["clouds", "credit", "too_early", "unplugged"])
async def test_no_transfer_without_evidence(
    house: House, parked: Charger, monkeypatch: pytest.MonkeyPatch, block: str
):
    if block == "clouds":
        monkeypatch.setattr(HecsCoordinator, "solar_slots", lambda _hub: {})
    if block == "too_early":
        house.freezer.move_to(at("2026-06-10T21:30"))
    if block == "unplugged":
        parked.plugged = False
    await setup_hub(house, credit=0.05 if block == "credit" else 0.0)
    await house.minutes(3)
    assert parked.said() == []
    assert not parked.on
    assert house.hub._morning_active is None


async def test_reload_preserves_the_early_stop(house: House, parked: Charger):
    await setup_hub(house)
    await house.minutes(3)
    assert parked.on
    assert house.entry
    await house.hub.async_save()
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.minutes(2)
    assert dt_util.now().hour == 5
    assert not parked.on
    assert house.hub._morning_active is None
