# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A half hour that ended while HECS restarted, for the demand charge."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from custom_components.hecs.core.demand import DemandSpec, DemandTracker

ZONE = timezone(timedelta(hours=8))
EVENING = DemandSpec(rate=0.5, start=15 * 60, end=21 * 60)
LATE = DemandSpec(rate=0.5, start=18 * 60, end=24 * 60)


def restarted(spec: DemandSpec, begin: str, minutes: int, kw: float) -> DemandTracker:
    """Measure this long from the start of a half hour, stop, and start again."""
    before = DemandTracker(spec)
    first = datetime.fromisoformat(begin).replace(tzinfo=ZONE)
    for minute in range(minutes + 1):
        now = first + timedelta(minutes=minute)
        before.update(now.timestamp(), now, kw)
    after = DemandTracker(spec)
    after.load(json.loads(json.dumps(before.dump())))
    return after


def read(
    tracker: DemandTracker, when: str, kw: float
) -> tuple[str, float | None] | None:
    """The first reading after the restart."""
    now = datetime.fromisoformat(when).replace(tzinfo=ZONE)
    return tracker.update(now.timestamp(), now, kw)


# A half hour counts when 27 of its 30 minutes were measured. 6 kW all that time is
# an average of 6 kW, and 6 x 0.50 x 30 days is 90.
@pytest.mark.parametrize(
    ("begin", "minutes", "back", "peak"),
    [
        ("2026-06-10T20:30", 29, "2026-06-10T21:01", 6.0),  # the window is over
        ("2026-06-10T18:00", 29, "2026-06-10T18:31", 6.0),  # the window goes on
        ("2026-06-10T18:00", 28, "2026-06-12T09:00", 6.0),  # away for two days
        pytest.param(
            "2026-06-10T18:00", 26, "2026-06-10T18:31", None, id="control-too-little"
        ),
        pytest.param(
            "2026-06-10T14:30", 29, "2026-06-10T15:01", None, id="control-not-charged"
        ),
    ],
)
def test_lead_46_a_measured_half_hour_survives_a_restart(
    begin: str, minutes: int, back: str, peak: float | None
) -> None:
    """A half hour measured before a restart counts, also when it ended meanwhile."""
    tracker = restarted(EVENING, begin, minutes, 6.0)
    assert read(tracker, back, 0.2) is None  # the month goes on
    assert tracker.measured_peak == (None if peak is None else pytest.approx(peak))
    assert tracker.cost(30) == pytest.approx(0.0 if peak is None else 90.0)
    # The next half hour starts from nothing.
    assert tracker.block == 0.0


def test_lead_46_it_never_lowers_a_higher_peak() -> None:
    """Control: a lower half hour leaves the month's highest as it was."""
    # 29 minutes of 3 kW are 1.45 kWh.
    block = {"start": "2026-06-10T18:00:00+08:00", "used": 1.45, "measured": 1740.0}
    tracker = DemandTracker(EVENING)
    tracker.load({"peak": 7.0, "month": "2026-06", "counted": True, "block": block})
    read(tracker, "2026-06-10T18:31", 0.2)
    assert tracker.measured_peak == 7.0


def test_lead_46_the_last_half_hour_of_the_month_counts_for_that_month() -> None:
    """A restart over midnight on the last day still counts for the month that ended."""
    tracker = restarted(LATE, "2026-06-30T23:30", 29, 6.0)
    ended = read(tracker, "2026-07-01T00:01", 0.2)
    assert ended == ("2026-06", pytest.approx(6.0))
    assert tracker.measured_peak is None  # nothing was measured in July yet
