# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Check peak advice, opt-in and persistence without starting an inverter."""

from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.peak import PeakTarget
from custom_components.hecs.core.planner import CHARGE, SELF_USE, Plan

from .common import TOU, House, at
from .test_loads import INDOOR, air, sunny


async def test_peak_protection_is_opt_in(house: House, sky: Any) -> None:
    when = at("2026-06-10T12:00:10")
    house.freezer.move_to(when)
    own = {**TOU, "export_rate": 0, "base_rate": 0.10}
    await house.start({"watch_only": True, "plan": own})
    hub = house.hub
    switch = house.entity("switch", "protect_peak")
    assert house.state("switch", "protect_peak") == "off"
    assert hub.data.peak_target is None
    for ago in range(1, 15):
        for hour in range(15, 21):
            ts = int(
                (when - timedelta(days=ago)).replace(hour=hour, second=0).timestamp()
            )
            hub.ledger.rows[ts] = HourRow(ts, load=1.0, seconds=3600)
    await house.call("switch.turn_on", switch)
    await house.tick(2)
    assert house.state("switch", "protect_peak") == "on"
    attrs = house.attributes("sensor", "why")["peak_protection"]
    assert attrs
    assert attrs["sample_days"] == 14
    assert attrs["by"].startswith("2026-06-10T15:00")
    assert attrs["target_soc"] >= 73
    assert not hub.control
    assert not house.sent()
    assert house.entry
    await house.hass.config_entries.async_reload(house.entry.entry_id)
    await house.tick(2)
    assert house.state("switch", "protect_peak") == "on"
    await house.call("switch.turn_off", house.entity("switch", "grid_charging"))
    await house.tick(2)
    assert house.hub.data.peak_target is None
    assert not house.sent()


async def test_peak_protection_does_not_add_buyback_income(
    house: House, sky: Any
) -> None:
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    await house.start({"plan": TOU})
    await house.call("switch.turn_on", house.entity("switch", "protect_peak"))
    await house.tick(2)
    assert house.hub.data.peak_target is None
    assert not house.hub.control


async def test_climate_timing_heat_direction_and_usable_power(
    house: House, sky: Any
) -> None:
    await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "28")
    await house.start({"indoor_temp": [INDOOR]}, [air()])
    hub = house.hub
    load = hub.loads["air"]
    data = hub.data
    data.t_in = 28
    data.stored_spare = 5
    now = at("2026-06-10T11:20:00")
    house.freezer.move_to(now)
    hub.slots = [replace(s, t_out=5, buy=0.55) for s in hub.slots]
    hub.slots[0] = replace(hub.slots[0], buy=0.09)
    with patch("custom_components.hecs.coordinator.advise") as fn:
        hub._advise(load, 0, data)
        assert load.cooling
        kwargs = fn.call_args.kwargs
        assert kwargs["first_step_h"] == pytest.approx(1 / 6)
        assert kwargs["prices"][:2] == [0.09, 0.55]
        assert kwargs["stored_kwh"] == pytest.approx(5 * hub.battery_spec().one_way)
        data.t_in = 16
        hub.slots = [replace(s, t_out=37) for s in hub.slots]
        hub._advise(load, 0, data)
        assert not load.cooling
    data.coast_hours = 4
    hub.slots[0] = replace(hub.slots[0], t_out=None)
    hub._advise(load, 0, data)
    assert load.advice is None
    assert data.coast_hours is None
    assert not house.sent()


async def test_revoked_permission_during_executor(house: House, sky: Any) -> None:
    when = at("2026-06-10T11:00:00")
    house.freezer.move_to(when)
    await house.start({"watch_only": True})
    hub = house.hub
    # Invalidate a plan after computing its first order, before publication.
    original = house.hass.async_add_executor_job

    async def changed(job: Any, *args: Any) -> Any:
        result = await original(job, *args)
        if getattr(job, "__name__", "") == "work":
            hub.allow_grid_charge = False
            hub._replan = True
            return result[0], result[1], Plan(action=CHARGE, charge_kw=2)
        return result

    with patch.object(house.hass, "async_add_executor_job", changed):
        await hub._plan(when.timestamp(), when, hub.data.meters, hub.data)
    assert hub._replan
    assert hub.data.plan.action == SELF_USE
    assert not hub.slots
    assert not house.sent()


async def test_disabling_protection_discards_cached_order(
    house: House, sky: Any
) -> None:
    when = at("2026-06-10T11:00:00")
    house.freezer.move_to(when)
    await house.start({"watch_only": True})
    hub = house.hub
    hub.data.peak_target = PeakTarget(0, 90, 0.75, 10, 5, 3)
    hub.data.plan = Plan(action=CHARGE, charge_kw=3, target_soc=90)
    hub.protect_peak = False
    await hub._act(when.timestamp(), when, hub.data.meters, hub.data)
    assert hub._replan
    assert hub.data.peak_target is None
    assert hub.data.plan.action == SELF_USE
    assert not house.sent()
