# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An AI may say what it thinks. It is scored, and it never decides anything."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .common import FRONIUS, House, at
from .test_learning import saved_day, start_with

AI = {"ai_task": "ai_task.test"}


class Oracle:
    """The pretend AI."""

    def __init__(self) -> None:
        """An answer that is far from what HECS expects."""
        self.asked: list[dict[str, Any]] = []
        self.answer: Any = {"solar_kwh": 1, "load_kwh": 90, "note": "Storms all day."}

    async def __call__(self, _hass: HomeAssistant, **question: Any) -> Any:
        """Answer."""
        self.asked.append(question)
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(data=self.answer)


@pytest.fixture
def oracle(monkeypatch: pytest.MonkeyPatch) -> Oracle:
    """Replace the AI Task integration's own action."""
    ai = Oracle()
    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", ai)
    return ai


async def test_it_is_asked_once_each_evening(house: House, oracle: Oracle) -> None:
    house.freezer.move_to(at("2026-06-10T20:20"))
    await house.start(AI)
    await house.minutes(5)
    assert oracle.asked == []
    await house.minutes(20)
    (question,) = oracle.asked
    assert question["entity_id"] == "ai_task.test"
    assert house.state("sensor", "second_opinion") == "Storms all day."
    assert house.attributes("sensor", "second_opinion")["ai_house"] == 90
    await house.jump(at("2026-06-11T20:31"))
    await house.minutes(1)
    assert len(oracle.asked) == 2


async def test_only_numbers_are_sent(house: House, oracle: Oracle) -> None:
    house.freezer.move_to(at("2026-06-10T20:20"))
    await house.start(AI)
    for day in (8, 9):
        for row in saved_day(date(2026, 6, day), load=1.0, pv=0.5, t_out=21.0):
            house.hub.ledger.rows[row.ts] = row
    await house.minutes(15)
    text = oracle.asked[0]["instructions"]
    assert "Tuesday: solar 12.0 kWh, house 24.0 kWh, warmest hour 21 C" in text
    for secret in ("Test house", "sensor.", "147", "-20", "Brisbane", "Roof"):
        assert secret not in text


async def test_it_never_changes_the_plan(house: House, oracle: Oracle) -> None:
    """The AI shouts. The plan is the same as a minute ago."""

    def plan() -> dict[Any, str]:
        return {s.start: s.action for s in house.hub.data.plan.slots[1:]}

    house.freezer.move_to(at("2026-06-10T20:20"))
    await house.add_inverter()
    await house.start({**FRONIUS, **AI})
    await house.control()
    await house.minutes(9)
    assert oracle.asked == []
    house.calls.clear()
    before = plan()
    keys = ("solar_tomorrow", "load_tomorrow")
    numbers = [float(house.state("sensor", k)) for k in keys]
    await house.minutes(1.5)
    assert oracle.asked
    house.hub.replan()
    await house.tick()
    after = [float(house.state("sensor", k)) for k in keys]
    assert after == pytest.approx(numbers, abs=0.3)
    now = plan()
    assert len(set(now) & set(before)) > 40
    house.hub.ai = {}  # the same minute, as if the AI had never been asked
    house.hub.replan()
    await house.tick()
    assert plan() == now
    assert house.sent() == []


async def test_both_are_scored_the_next_day(house: House, oracle: Oracle) -> None:
    house.freezer.move_to(at("2026-06-10T20:29"))
    await house.start(AI)
    await house.minutes(3)
    await house.jump(at("2026-06-11T01:00"))
    for row in saved_day(date(2026, 6, 11), load=0.75, pv=1.0):  # as HECS expected
        house.hub.ledger.rows[row.ts] = row
    await house.jump(at("2026-06-12T00:01"))
    await house.minutes(1)
    marks = house.attributes("sensor", "second_opinion")
    assert house.hub.ai_error.value is not None
    assert house.hub.own_error.value is not None
    assert house.hub.ai_error.value > 1
    assert house.hub.own_error.value < 0.3
    assert any(isinstance(v, int | float) for v in marks.values())


@pytest.mark.parametrize(
    "answer",
    [
        HomeAssistantError("Out of credit"),
        {"solar_kwh": "lots", "load_kwh": 3, "note": "x"},
        {},
        None,
        "I think it will be sunny",
    ],
)
async def test_a_bad_answer_is_no_answer(
    house: House, oracle: Oracle, answer: Any
) -> None:
    oracle.answer = answer
    house.freezer.move_to(at("2026-06-10T20:29"))
    await house.start(AI)
    await house.minutes(10)
    assert len(oracle.asked) == 1
    assert house.state("sensor", "second_opinion") == "No answer tonight"
    assert house.state("binary_sensor", "problem") == "off"
    await house.jump(at("2026-06-11T01:00"))
    for row in saved_day(date(2026, 6, 11), load=1.0):
        house.hub.ledger.rows[row.ts] = row
    await house.jump(at("2026-06-12T00:01"))
    assert house.hub.ai_error.value is None


async def test_without_an_ai_there_is_no_sensor(house: House) -> None:
    await house.start()
    with pytest.raises(AssertionError, match="no sensor"):
        house.state("sensor", "second_opinion")


# ------------------------------------------------------------ an earned vote


def tomorrow_use(house: House) -> float:
    """What the plan would be built on for the day the AI guessed."""
    day = house.hub.ai["day"]
    slots = house.hub.build_slots(dt_util.utcnow().timestamp())
    return sum(s.load for s in slots if s.start.date().isoformat() == day)


async def asked_once(house: House, **options: Any) -> None:
    """A house whose AI has just said tomorrow needs far more than HECS thinks."""
    house.freezer.move_to(at("2026-06-10T20:29"))
    await house.start({**AI, **options})
    await house.minutes(3)
    assert house.hub.ai["load"] == 90


def proven(house: House, days: int = 12) -> None:
    """Pretend the AI has been the closer one for a while."""
    hub = house.hub
    hub.ai_error.value, hub.ai_error.n = 0.05, days
    hub.own_error.value, hub.own_error.n = 0.30, days


async def test_the_vote_is_off_unless_asked_for(house: House, oracle: Oracle) -> None:
    await asked_once(house)
    before = tomorrow_use(house)
    proven(house)
    assert tomorrow_use(house) == before
    assert house.hub.ai_vote() == (0.0, 1.0, 1.0)


async def test_the_vote_has_to_be_earned(house: House, oracle: Oracle) -> None:
    await asked_once(house, ai_vote=True)
    before = tomorrow_use(house)
    proven(house, days=9)
    assert tomorrow_use(house) == before
    house.hub.ai_error.value = 0.5  # scored long enough, but worse than HECS
    house.hub.ai_error.n = 30
    assert tomorrow_use(house) == before


async def test_an_earned_vote_moves_the_forecast_a_little(
    house: House, oracle: Oracle
) -> None:
    await asked_once(house, ai_vote=True)
    before = tomorrow_use(house)
    own = float(house.state("sensor", "load_tomorrow"))
    proven(house)
    # The AI said 90 kWh. It is believed for half, and then held to a fifth.
    assert tomorrow_use(house) == pytest.approx(before * 1.2)
    await house.tick()
    assert float(house.state("sensor", "load_tomorrow")) == pytest.approx(own, abs=0.3)
    marks = house.attributes("sensor", "second_opinion")
    assert marks["say_in_the_forecast"] == 50
    assert marks["house_moved_by"] == 20
    assert marks["days_scored"] == 12


async def test_the_vote_only_touches_the_day_it_was_for(
    house: House, oracle: Oracle
) -> None:
    await asked_once(house, ai_vote=True)
    hub = house.hub
    today = [
        s.load
        for s in hub.build_slots(dt_util.utcnow().timestamp())
        if s.start.day == 10
    ]
    proven(house)
    assert [
        s.load
        for s in hub.build_slots(dt_util.utcnow().timestamp())
        if s.start.day == 10
    ] == today


# -------------------------------------------------------------- the calendar


def calendar(house: House, events: list[dict[str, str]]) -> list[dict[str, Any]]:
    """A pretend calendar. Returns the questions it was asked."""
    asked: list[dict[str, Any]] = []

    async def get_events(call: ServiceCall) -> dict[str, Any]:
        asked.append(dict(call.data))
        return {"calendar.family": {"events": events}}

    house.hass.services.async_register(
        "calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY
    )
    return asked


EVENTS = [
    {
        "start": "2026-06-11T09:00:00+10:00",
        "end": "2026-06-11T17:00:00+10:00",
        "summary": "Everyone out for the day",
    },
    {"start": "2026-06-11", "end": "2026-06-12", "summary": "Visitors staying"},
]


async def test_the_calendar_is_not_read_unless_chosen(
    house: House, oracle: Oracle
) -> None:
    asked = calendar(house, EVENTS)
    await asked_once(house)
    assert asked == []
    assert "calendar" not in oracle.asked[0]["instructions"]
    assert "Everyone out" not in oracle.asked[0]["instructions"]


async def test_a_chosen_calendar_tells_the_ai_about_tomorrow(
    house: House, oracle: Oracle
) -> None:
    asked = calendar(house, EVENTS)
    await asked_once(house, ai_calendar="calendar.family")
    (question,) = asked
    assert question["entity_id"] == "calendar.family"
    assert question["start_date_time"].startswith("2026-06-11T00:00")
    text = oracle.asked[0]["instructions"]
    assert "09:00 to 17:00: Everyone out for the day" in text
    assert "all day to all day: Visitors staying" in text
    assert "calendar.family" not in text


async def test_a_broken_calendar_does_not_stop_the_question(
    house: House, oracle: Oracle
) -> None:
    await asked_once(house, ai_calendar="calendar.gone")  # no such action at all
    assert len(oracle.asked) == 1
    assert house.hub.ai["load"] == 90


# ------------------------------------------------------- a note on the day


async def test_the_ai_writes_a_note_on_a_judged_day(
    house: House, oracle: Oracle, hass_storage: dict[str, Any]
) -> None:
    oracle.answer = {"note": "Bought all day at the peak.", "tip": "Run it at noon."}
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0, soc=10.0)
    await start_with(house, hass_storage, rows, **AI)
    await house.minutes(4)
    (question,) = [
        q for q in oracle.asked if q["task_name"] == "HECS review of the day"
    ]
    text = question["instructions"]
    assert "With perfect hindsight" in text
    assert "house 1.0, car 0.0, bought 1.0, sold 0.0" in text
    for secret in ("Test house", "sensor.", "147", "Brisbane", "Roof"):
        assert secret not in text
    marks = house.attributes("sensor", "review")
    assert marks["ai_note"] == "Bought all day at the peak."
    assert marks["ai_tip"] == "Run it at noon."
    assert house.state("sensor", "review").startswith("The battery ran short")


async def test_no_note_without_a_verdict_or_an_answer(
    house: House, oracle: Oracle, hass_storage: dict[str, Any]
) -> None:
    oracle.answer = HomeAssistantError("Out of credit")
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0, soc=10.0)
    await start_with(house, hass_storage, rows, **AI)
    await house.minutes(4)
    assert house.attributes("sensor", "review")["ai_note"] is None
    assert house.state("binary_sensor", "problem") == "off"
