# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS still owes a charger: a deadline, a stop, a note to its owner."""

from __future__ import annotations

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs.coordinator import HecsCoordinator

from .common import House, at
from .test_audit_ev_b import Wallbox
from .test_cars import AMPS, LEVEL, PLUG, POWER
from .test_morning_transfer import setup_hub

EVERYTHING = (PLUG, POWER, AMPS)


@pytest.fixture
async def night(house: House, monkeypatch: pytest.MonkeyPatch) -> Wallbox:
    """A parked car at 04:53, and a day whose sun is sure to fill the battery."""
    house.freezer.move_to(at("2026-06-10T04:53"))
    house.soc = 85
    charger = Wallbox(house)
    await charger.add()

    def forecast(_hub: HecsCoordinator) -> dict[int, float]:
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


# ------------------------------------------------------------------ lead-277


@pytest.mark.parametrize("late", [(), (POWER,), (LEVEL,), (AMPS,)])
async def test_lead_277_a_late_reading_does_not_lose_the_deadline(
    house: House, night: Wallbox, late: tuple[str, ...]
) -> None:
    """A top-up from the battery still ends at 05:00 when a reading comes back late.

    The charger is away for one update at 04:58:30. At 04:59:00 its plug is back and
    one other reading is not. The control case has every reading back at once.
    """
    await setup_hub(house)
    await house.minutes(3)
    assert night.on
    assert house.hub._morning_active == "car"
    house.calls.clear()
    night.missing = EVERYTHING
    await house.tick()
    night.missing = late
    await house.tick()
    night.missing = ()
    await house.minutes(1)
    assert dt_util.now().hour == 5
    assert not night.on
    assert night.said() == [("off", None)]
    assert house.hub._morning_active is None


async def test_lead_277_control_a_pulled_cable_ends_the_top_up(
    house: House, night: Wallbox
) -> None:
    """A plug that is known to be out is no short break: the top-up is over."""
    await setup_hub(house)
    await house.minutes(3)
    house.calls.clear()
    night.missing = (POWER,)
    night.plugged = False
    await house.tick()
    night.missing = ()
    await house.tick()
    assert house.hub._morning_active is None
    assert night.said()[0] == ("off", None)
    assert not night.on
