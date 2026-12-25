# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Times saved by a wrong clock, and a raise that shows late."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from custom_components.hecs.core.pool import PoolNeed
from custom_components.hecs.core.raised import SETTLE_S, SLOW_RETRY_S, Raised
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


# --------------------------------------- lead-166: a raise that shows late


def asleep(wanted: float = 90) -> Raised:
    """A car at 80 that was told to raise, and that still shows 80."""
    raised = Raised()
    assert raised.decide(0, current=80, wanted=wanted) == wanted
    assert raised.decide(30, current=80, wanted=wanted) is None
    return raised


@pytest.mark.parametrize("restart", [False, True])
def test_lead_166_a_raise_that_shows_after_the_wish_is_put_back(restart: bool) -> None:
    """The car is unplugged first and shows the raise later: 80 comes back."""
    raised = asleep()
    writes = [raised.decide(60, current=80, wanted=None)]
    if restart:
        data = saved(raised)
        raised = Raised()
        raised.load(data)
    writes += [raised.decide(ts, current=80, wanted=None) for ts in (90, 300)]
    assert writes == [None, None, None]  # the owner's value shows: no need to write
    assert raised.decide(330, current=90, wanted=None) == 80
    assert raised.decide(360, current=80, wanted=None) is None
    assert not raised.held


@pytest.mark.parametrize("own", [60, 75, 85, 90, 100])
def test_lead_166_a_limit_the_owner_sets_after_the_wish_stays(own: float) -> None:
    """HECS waits for its own 95 only: any other limit is the owner's and stays."""
    raised = asleep(95)
    assert raised.decide(60, current=80, wanted=None) is None
    writes = [
        raised.decide(ts, current=own, wanted=None)
        for ts in range(300, 300 + 2 * HOUR, 30)
    ]
    assert set(writes) == {None}
    assert not raised.held


def test_lead_166_the_wait_for_a_late_raise_ends_after_an_hour() -> None:
    """After an hour the raise was lost, and a new limit is the owner's own."""
    raised = asleep()
    assert raised.decide(60, current=80, wanted=None) is None
    assert raised.decide(60 + SLOW_RETRY_S - 1, current=80, wanted=None) is None
    assert raised.held
    assert raised.decide(60 + SLOW_RETRY_S, current=80, wanted=None) is None
    assert not raised.held
    assert raised.decide(60 + SLOW_RETRY_S + 30, current=90, wanted=None) is None


def test_lead_166_the_hour_starts_again_after_a_new_wish() -> None:
    """A wish that came back and went again gets its own hour."""
    raised = asleep()
    assert raised.decide(60, current=80, wanted=None) is None
    assert raised.decide(3000, current=80, wanted=90) == 90
    assert raised.decide(3060, current=80, wanted=None) is None
    assert raised.decide(60 + SLOW_RETRY_S, current=80, wanted=None) is None
    assert raised.decide(60 + SLOW_RETRY_S + 30, current=90, wanted=None) == 80


def test_lead_166_the_hour_holds_when_the_clock_is_set_back() -> None:
    """The wait is an hour of real time, also when it began on a wrong clock."""
    raised = Raised()
    raised.decide(T + 365 * DAY, current=80, wanted=90)
    raised.decide(T + 365 * DAY + 30, current=80, wanted=None)
    raised.decide(T, current=80, wanted=None)
    assert raised.held
    raised.decide(T + SLOW_RETRY_S, current=80, wanted=None)
    assert not raised.held


def test_lead_166_a_raise_that_was_seen_ends_at_once() -> None:
    """Control: 90 was seen, so 80 on the car is the end of it."""
    raised = asleep()
    assert raised.decide(45, current=90, wanted=90) is None
    assert raised.decide(60, current=80, wanted=None) is None
    assert not raised.held
