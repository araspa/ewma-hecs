"""An AI may say what it thinks. It is scored, and it never decides anything."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .common import FRONIUS, House, at
from .test_learning import saved_day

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
    both = set(now) & set(before)
    assert len(both) > 40
    assert {k: now[k] for k in both} == {k: before[k] for k in both}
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
