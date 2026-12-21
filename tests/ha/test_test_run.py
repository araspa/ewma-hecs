# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The test run: HECS's own decisions against the days as really run."""

from __future__ import annotations

from homeassistant.const import STATE_UNKNOWN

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
    assert attrs["paid_in_those_days"] == 5.1
    assert attrs["hecs_in_those_days"] == 4.65
    assert attrs["saved_in_those_days"] == 0.45
    assert attrs["days_hecs_cheaper"] == 1
    await reload(house)
    assert [d.day for d in house.hub.shadow.days] == ["2026-06-07", "2026-06-08"]
    assert float(house.state("sensor", KEY)) == -0.25
