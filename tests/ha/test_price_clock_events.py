# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Home Assistant event requests survive clock changes with their original duration."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from .common import House


async def test_free_hour_runs_once_and_reloads_in_the_right_hour(house: House) -> None:
    zone = ZoneInfo("America/New_York")
    await house.hass.config.async_update(time_zone=zone.key)
    await house.start()
    await house.call(
        "hecs.set_event",
        start="2026-11-01T01:00:00-05:00",
        end="2026-11-01T02:00:00-05:00",
        price=0,
    )
    hub = house.hub
    first = datetime(2026, 11, 1, 1, 30, tzinfo=zone)
    second = first.replace(fold=1)
    for _ in range(2):
        assert hub.tariff.import_rate(first) == pytest.approx(0.08)
        assert hub.tariff.import_rate(second) == 0
        saved = hub._dump()["events"]
        hub.clear_events()
        hub._restore_events(saved)
    # The first occurrence ends when the second begins. They do not overlap.
    await house.call(
        "hecs.set_event", start="2026-11-01T01:00:00-04:00", hours=1, price=0.04
    )
    assert hub.tariff.import_rate(first) == pytest.approx(0.04)
    assert hub.tariff.import_rate(second) == 0


@pytest.mark.parametrize("date", ["2026-11-01T01:30:00", "2027-03-14T01:30:00"])
async def test_one_event_hour_means_sixty_elapsed_minutes(
    house: House, date: str
) -> None:
    await house.hass.config.async_update(time_zone="America/New_York")
    await house.start()
    await house.call("hecs.set_event", start=date, hours=1, price=0)
    [(start, end, _)] = house.hub.tariff.events
    assert end.timestamp() - start.timestamp() == 3600


async def test_skip_corrupted_event_storage(house: House) -> None:
    await house.start()
    start = datetime(2026, 11, 1, 4, tzinfo=UTC).isoformat()
    end = datetime(2026, 11, 1, 5, tzinfo=UTC).isoformat()
    house.hub._restore_events(
        [
            [start, end, float("nan")],
            [start, end, 10**400],
            [end, start, 0],
            [start, "2026-11-01T06:00:00", 0],
            [start, end, -0.05],
        ]
    )
    assert len(house.hub.tariff.events) == 1
    assert house.hub.tariff.events[0][2] == -0.05
