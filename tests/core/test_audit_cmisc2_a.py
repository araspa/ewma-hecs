# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Times that were saved while the clock was ahead."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from custom_components.hecs.core.pool import PoolNeed
from custom_components.hecs.core.raised import SETTLE_S, Raised
from custom_components.hecs.core.storm import StormWatch

HOUR = 3600
DAY = 24 * HOUR
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
T = NOW.timestamp()

# The same steps with the clock right all along are the control.
AHEAD = pytest.mark.parametrize(
    "ahead", [pytest.param(365 * DAY, id="year_ahead"), pytest.param(0, id="right")]
)


def saved(module: Any) -> Any:
    """What a restart gives back."""
    return json.loads(json.dumps(module.dump()))


# ----------------------------------------- lead-165: the clock was a year ahead


@AHEAD
@pytest.mark.parametrize("restart", [True, False])
def test_lead_165_a_storm_seen_while_the_clock_was_ahead(
    ahead: int, restart: bool
) -> None:
    """The storm reserve waits an hour after the last sign, not a year."""
    watch = StormWatch()
    watch.update(T + ahead, "Severe thunderstorm warning")
    if restart:
        data = saved(watch)
        watch = StormWatch()
        watch.load(data)
    # The clock is right again, and the warning is gone.
    on = []
    for ts in (T, T + HOUR - 1, T + HOUR):
        watch.update(ts, None)
        on.append(watch.on(ts))
    assert on == [True, True, False]
    assert watch.reason(T + HOUR) is None


def swim(need: PoolNeed, now: datetime, temp_c: float) -> None:
    """Six minutes of a running pump, read every minute."""
    for minute in range(7):
        here = now + timedelta(minutes=minute)
        need.read(here.timestamp(), here.date(), temp_c, running=True)


@AHEAD
@pytest.mark.parametrize("restart", [True, False])
def test_lead_165_pool_water_read_while_the_clock_was_ahead(
    ahead: int, restart: bool
) -> None:
    """The pump runs for the water of today, not for a day a year from now."""
    need = PoolNeed()
    swim(need, NOW - timedelta(hours=1) + timedelta(seconds=ahead), 20)
    if restart:
        data = saved(need)
        need = PoolNeed()
        need.load(data)
    swim(need, NOW, 30)
    # 30 degrees calls for twice the owner's 240 minutes.
    assert need.day == NOW.date()
    assert need.water == 30
    assert need.minutes(240, NOW.date()) == 480


def test_lead_165_a_pool_day_to_come_is_not_the_water_of_today() -> None:
    """With no reading for today the owner's own minutes hold."""
    need = PoolNeed()
    swim(need, NOW + timedelta(days=365), 30)
    need.read(T, NOW.date(), None, running=False)
    assert need.water is None
    assert need.days == {}


@AHEAD
def test_lead_165_a_put_back_sent_while_the_clock_was_ahead(ahead: int) -> None:
    """The owner's value is tried again two minutes later, not a year later."""
    raised = Raised()
    raised.decide(T + ahead - 90, current=70, wanted=90)
    raised.decide(T + ahead - 60, current=90, wanted=90)
    assert raised.decide(T + ahead, current=90, wanted=None) == 70
    sent = [
        ts
        for ts in range(0, 600, 30)
        if raised.decide(T + ts, current=90, wanted=None) == 70
    ]
    # Three quick tries, two minutes apart.
    assert sent == [120, 240, 360]


@AHEAD
def test_lead_165_a_change_by_hand_while_the_clock_was_ahead(ahead: int) -> None:
    """A change by hand counts a minute later, not a year later."""
    raised = Raised()
    raised.decide(T + ahead - 90, current=70, wanted=90)
    raised.decide(T + ahead - 60, current=90, wanted=90)
    raised.decide(T + ahead, current=75, wanted=90)
    raised.decide(T, current=75, wanted=90)
    raised.decide(T + SETTLE_S, current=75, wanted=90)
    assert not raised.held
    assert raised.hands_off
