# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The test run: HECS's own decisions against the days as really run."""

from __future__ import annotations

from dataclasses import replace

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import CHARGE
from custom_components.hecs.core.shadow import ShadowDay

from .common import House
from .insight_helpers import reload

KEY = "test_run_saving"


async def test_nothing_to_show_on_a_first_start(house: House) -> None:
    """No day compared yet: the sensor waits."""
    await house.start()
    assert house.state("sensor", KEY) == STATE_UNKNOWN


async def test_decisions_are_kept_while_watching(house: House) -> None:
    """With control off, every update counts towards what HECS would do."""
    await house.start()
    await house.minutes(10)
    held = sum(seconds for seconds, _ in house.hub.shadow.mix.values())
    assert 500 <= held <= 600


async def test_control_stops_the_test_run(house: House) -> None:
    """Once HECS runs the battery itself, the real days are its own."""
    await house.start()
    await house.minutes(5)
    assert house.hub.shadow.mix
    await house.control()
    await house.minutes(5)
    assert house.hub.shadow.mix == {}
    assert house.hub.shadow.last_ts is None


async def test_days_show_and_survive_a_restart(house: House) -> None:
    """Compared days fill the sensor, and are still there after a restart."""
    await house.start()
    hub = house.hub
    hub.shadow.days = [
        ShadowDay("2026-06-07", 3.10, 2.40, 24),
        ShadowDay("2026-06-08", 2.00, 2.25, 24),
    ]
    hub.async_update_listeners()
    await house.hass.async_block_till_done()
    assert float(house.state("sensor", KEY)) == -0.25
    attrs = house.attributes("sensor", KEY)
    assert attrs["day"] == "2026-06-08"
    assert attrs["paid"] == 2.0
    assert attrs["hecs_would_have_paid"] == 2.25
    assert attrs["days_compared"] == 2
    assert attrs["hours"] == 24
    assert attrs["paid_in_those_days"] == 5.1
    assert attrs["hecs_in_those_days"] == 4.65
    assert attrs["saved_in_those_days"] == 0.45
    assert attrs["days_hecs_cheaper"] == 1
    await reload(house)
    assert [d.day for d in house.hub.shadow.days] == ["2026-06-07", "2026-06-08"]
    assert float(house.state("sensor", KEY)) == -0.25


async def test_partly_missing_live_prices_never_score_as_real(house: House) -> None:
    await house.start()
    hub = house.hub
    hub.tariff.live = True
    stamp = 1781049600
    hub.shadow.decide(stamp, CHARGE, 2)
    hub.ledger.kept_s[stamp] = 300
    hub._shadow_hour(HourRow(ts=stamp, seconds=3600, price_in=0.1, price_out=0.0))
    assert hub.shadow.day is None
    assert hub.shadow.last_ts is None


async def test_shadow_records_power_after_the_site_limit(house: House) -> None:
    await house.start({"watch_only": True})
    hub = house.hub
    data = hub.data
    data.action = CHARGE
    data.plan.charge_kw = 5
    data.action_charge_kw = 0.6
    hub._shadow_decide(1781049600, data)
    assert hub.shadow.last_kw == 0.6


async def test_capacity_estimate_is_not_yet_the_planning_size(house: House) -> None:
    await house.start()
    hub = house.hub
    hub.capacity.drops = [(28.0, 8.4)]
    hub.async_update_listeners()
    attrs = house.attributes("sensor", "capacity")
    assert not attrs["confirmed"]
    assert attrs["discharges_measured"] == 1
    assert attrs["deep_discharges_measured"] == 0
    assert attrs["planning_size"] == 10
    assert float(house.state("sensor", "capacity")) == 8.4


async def test_efficiency_excludes_energy_and_soc_across_a_gap(house: House) -> None:
    await house.start()
    hub = house.hub
    now = int(dt_util.utcnow().timestamp() // 3600) * 3600
    # Each run has 24 complete pairs. The drop between runs has no meters.
    rows = {}
    for day, soc in ((0, 85.0), (1, 15.0)):
        for index in range(25):
            ts = now - (52 - day * 27 - index) * 3600
            rows[ts] = HourRow(ts=ts, seconds=3600, batt_in=1, batt_out=0.9, soc=soc)
    hub.ledger.rows = rows
    assert hub.measured_round_trip() == pytest.approx(0.9)
    rows.pop(max(rows))
    assert hub.measured_round_trip() is None


async def test_future_charge_is_not_already_spare(house: House) -> None:
    await house.start()
    hub = house.hub
    hub.data.meters = replace(hub.data.meters, soc=10)
    hub.data.plan.slots = [replace(slot, soc=100) for slot in hub.data.plan.slots]
    assert hub._stored_spare(hub.data) == 0
