# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The AI is not judged on, or told, use that nobody knows."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.second_opinion import build_question

from .common import House, at
from .test_cars import POWER, Charger, begin
from .test_learning import saved_day

TASK = "ai_task.test"
AI = {"ai_task": TASK}


class Provider:
    """A pretend AI service that keeps every question."""

    def __init__(self) -> None:
        """Nothing was asked yet."""
        self.asked: list[tuple[str, str]] = []

    async def __call__(self, _hass: HomeAssistant, **question: Any) -> Any:
        """Give an answer that fits both kinds of question."""
        self.asked.append((question["task_name"], question["instructions"]))
        return SimpleNamespace(
            data={"solar_kwh": 0, "load_kwh": 12, "note": "Quiet.", "tip": ""}
        )


@pytest.fixture
def provider(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> Provider:
    """Replace the AI Task integration's own action."""
    ai = Provider()
    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", ai)
    hass.states.async_set(TASK, "unknown", {"supported_features": 1})
    return ai


# -------------------------------------- learn-04: an hour with car power nobody can see


@pytest.fixture
async def charger(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    result = Charger(house)
    house.soc = 100
    await result.add()
    return result


async def day_with_a_charge(house: House, charger: Charger, seen: bool) -> None:
    """A Wednesday at 0.5 kW, and a car that takes 7.36 kW from ten in the evening.

    Five real minutes let HECS find out for itself whether it can see the car. The
    rest of the day is filled in the way HECS saves it.
    """
    house.load = 0.5
    charger.stuck_on = True  # started at the charger, 32 A x 230 V
    usual = house.report

    def report(seconds: float = 0.0) -> None:
        usual(seconds)
        if not seen:
            house.hass.states.async_set(POWER, "unavailable")

    house.report = report  # type: ignore[method-assign]
    await begin(house, "2026-06-10T22:54:40", "off", options={**AI, "ai_review": True})
    await house.minutes(6)
    rows = saved_day(date(2026, 6, 10), load=0.5, grid_in=0.5, soc=100.0)
    rows[22].load = rows[22].grid_in = 7.86
    rows[22].ev = 7.36 if seen else 0.0
    hub = house.hub
    for row in rows:
        hub.ledger.rows[row.ts] = row
    hub.ai_pending["2026-06-10"] = {
        "own_solar": 0.0,
        "own_load": 12.0,
        "solar": 0.0,
        "load": 19.4,
    }
    await house.jump(at("2026-06-11T00:01"))


@pytest.mark.parametrize("seen", [True, False])
async def test_learn_04_an_unseen_charge_does_not_judge_a_forecast(
    house: House, charger: Charger, provider: Provider, seen: bool
) -> None:
    """A day whose house use is not known says nothing about either forecast."""
    await day_with_a_charge(house, charger, seen)
    hub = house.hub
    # The house used 24 x 0.5 = 12 kWh, as HECS said. With the car in it, it looks
    # like 23 x 0.5 + 7.86 = 19.36, as the AI said, and the wrong one would win.
    assert not hub.ai_pending.get("2026-06-10")
    assert hub.ai_error.n == (1 if seen else 0)
    assert hub.own_error.n == (1 if seen else 0)
    assert list(hub.comparison.results) == (["2026-06-10"] if seen else [])
    if seen:
        assert hub.own_error.value == pytest.approx(0.0)
        assert hub.comparison.results["2026-06-10"]["actual_base"] == pytest.approx(12)


@pytest.mark.parametrize("seen", [True, False])
async def test_learn_04_the_ai_is_not_told_that_a_charge_was_house_use(
    house: House, charger: Charger, provider: Provider, seen: bool
) -> None:
    """The question gives a day's house use only when it is known."""
    await day_with_a_charge(house, charger, seen)
    (line,) = [
        x for x in build_question(house.hub).splitlines() if x.startswith("Wednesday:")
    ]
    known = "Wednesday: solar 0.0 kWh, house 12.0 kWh"
    unknown = "Wednesday: solar 0.0 kWh, house use not known"
    assert line.startswith(known if seen else unknown)


@pytest.mark.parametrize("seen", [True, False])
async def test_learn_04_the_review_does_not_call_a_charge_house_use(
    house: House, charger: Charger, provider: Provider, seen: bool
) -> None:
    """The hour by hour list never splits an hour that HECS could not split."""
    await day_with_a_charge(house, charger, seen)
    (text,) = [q for name, q in provider.asked if name == "HECS review of the day"]
    (line,) = [x for x in text.splitlines() if x.startswith("22:")]
    split = "22: sun 0.0, house 0.5, car 7.4, bought 7.9, sold 0.0"
    whole = "22: sun 0.0, house and any car or load together 7.9, bought 7.9, sold 0.0"
    assert line.startswith(split if seen else whole)
    # The hours around it are known either way.
    assert "\n21: sun 0.0, house 0.5, car 0.0, bought 0.5, sold 0.0" in text
