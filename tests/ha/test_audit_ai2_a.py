# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The second forecast is judged on fair days, for the model that made it."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.ai_comparison import Comparison
from custom_components.hecs.second_opinion import SecondOpinion, build_question

from .common import House, at
from .test_learning import saved_day, start_with

TASK = "ai_task.test"
AI = {"ai_task": TASK}
PAIR = {"solar": 9.0, "load": 14.0, "own_solar": 7.0, "own_load": 11.0}


class Provider:
    """A pretend AI service with a model that its owner can change."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Register the task the way a real provider does."""
        self.hass = hass
        self.asked: list[str] = []
        self.answer: Any = {"solar_kwh": 8, "load_kwh": 90, "note": "Rain"}
        self.change_during: str | None = None
        self.entry = MockConfigEntry(domain="fake_ai", options={"chat_model": "one"})
        self.entry.add_to_hass(hass)
        row = er.async_get(hass).async_get_or_create(
            "ai_task",
            "fake_ai",
            "task",
            suggested_object_id="test",
            config_entry=self.entry,
        )
        assert row.entity_id == TASK
        hass.states.async_set(TASK, "unknown", {"supported_features": 1})

    def use_model(self, name: str) -> None:
        """Pick another model in the provider's own settings."""
        self.hass.config_entries.async_update_entry(
            self.entry, options={"chat_model": name}
        )

    async def __call__(self, _hass: HomeAssistant, **question: Any) -> Any:
        """Answer, or fail."""
        self.asked.append(question["task_name"])
        if self.change_during:
            self.use_model(self.change_during)
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(data=self.answer)


@pytest.fixture
def provider(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> Provider:
    """Replace the AI Task integration's own action."""
    ai = Provider(hass)
    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", ai)
    return ai


# ------------------------------------------------- ai-01: panels that were held back


@pytest.mark.parametrize(
    ("held_s", "pairs", "vote"),
    [
        # Half way from 30 to 15 kWh is a factor of 0.75, held to the limit of 0.8.
        # Half an hour is the most that still counts, as for the local forecast.
        (0.0, 12, (0.5, 0.8, 1.0)),
        (1800.0, 12, (0.5, 0.8, 1.0)),
        # Longer than that, 15 kWh is only a minimum. Nobody knows who was right.
        (1802.0, 0, (0.0, 1.0, 1.0)),
        (7200.0, 0, (0.0, 1.0, 1.0)),
    ],
)
async def test_ai_01_held_back_days_do_not_judge_a_forecast(
    house: House,
    provider: Provider,
    held_s: float,
    pairs: int,
    vote: tuple[float, float, float],
) -> None:
    """A day with the panels held back never earns the AI a say."""
    house.freezer.move_to(at("2026-06-08T00:01"))
    await house.start({**AI, "ai_vote": True})
    hub = house.hub
    opinion = SecondOpinion(hub, TASK)
    said = {"own_solar": 30.0, "own_load": 24.0, "solar": 15.0, "load": 24.0}
    for back in range(12, 0, -1):
        day = date(2026, 6, 20) - timedelta(days=back)
        rows = saved_day(day, load=1.0, pv=0.625)  # 24 x 0.625 is 15 kWh
        # Spread over two hours, so neither hour alone passes the limit.
        rows[11].throttled_s = rows[12].throttled_s = held_s / 2
        for row in rows:
            hub.ledger.rows[row.ts] = row
        house.freezer.move_to(
            dt_util.start_of_local_day(day + timedelta(days=1)) + timedelta(minutes=1)
        )
        hub.ai_pending[day.isoformat()] = dict(said)
        opinion.score()
    hub.ai = {"day": "2026-06-20", **said}
    assert hub.ai_vote() == vote
    assert hub.comparison.status()["comparison_days"] == pairs
    assert hub.ai_error.n == pairs
    assert hub.own_error.n == pairs
    assert not hub.ai_pending


async def test_ai_01_the_ai_is_told_that_a_held_back_day_is_a_minimum(
    house: House, provider: Provider
) -> None:
    """The question never shows the output of held-back panels as all there was."""
    house.freezer.move_to(at("2026-06-10T12:00"))
    await house.start(AI)
    for day, held_s in ((8, 3600.0), (9, 0.0)):
        rows = saved_day(date(2026, 6, day), load=1.0, pv=0.5)
        rows[12].throttled_s = held_s
        for row in rows:
            house.hub.ledger.rows[row.ts] = row
    text = build_question(house.hub)
    assert "Tuesday: solar 12.0 kWh, house 24.0 kWh" in text
    assert "Monday: solar at least 12.0 kWh, house 24.0 kWh" in text


# ------------------------------------------------------- ai-02: a change of model


@pytest.mark.parametrize("model", ["one", "two"])
async def test_ai_02_a_new_model_is_asked_without_a_reload(
    house: House, provider: Provider, model: str
) -> None:
    """A change of model starts a fresh comparison, and the questions go on."""
    house.freezer.move_to(at("2026-06-10T20:29"))
    await house.start(AI)
    await house.minutes(2)
    assert len(provider.asked) == 1
    hub = house.hub
    hub.ai_error.update(0.1)
    hub.own_error.update(0.2)
    provider.use_model(model)
    await house.jump(at("2026-06-11T20:31"))
    assert len(provider.asked) == 2
    assert hub.ai["day"] == "2026-06-12"
    assert hub.comparison.source.endswith(f"/{model}")
    # The old model's score stays with the old model.
    scored = 1 if model == "one" else 0
    assert hub.ai_error.n == scored
    assert hub.own_error.n == scored
    await house.jump(at("2026-06-12T20:31"))
    assert len(provider.asked) == 3


async def test_ai_02_a_change_during_a_request_drops_that_answer(
    house: House, provider: Provider
) -> None:
    """An answer that crossed a change of model is dropped and not asked again."""
    house.freezer.move_to(at("2026-06-10T20:29"))
    provider.change_during = "two"
    await house.start(AI)
    await house.minutes(3)
    hub = house.hub
    assert len(provider.asked) == 1
    assert not hub.ai_pending
    assert "load" not in hub.ai
    await house.jump(at("2026-06-11T20:31"))
    assert len(provider.asked) == 2
    assert hub.ai["load"] == 90


@pytest.mark.parametrize("when", ["before", "during"])
async def test_ai_02_the_note_on_the_day_follows_the_model(
    house: House, provider: Provider, hass_storage: dict[str, Any], when: str
) -> None:
    """A changed model writes the note, but not when it changed in mid-request."""
    provider.answer = {"note": "Bought at the peak.", "tip": ""}
    house.freezer.move_to(at("2026-06-10T23:58"))
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0, soc=10.0)
    await start_with(house, hass_storage, rows, **AI, ai_review=True)
    provider.asked.clear()
    if when == "before":
        provider.use_model("two")
    else:
        provider.change_during = "two"
    await house.minutes(4)
    assert provider.asked == ["HECS review of the day"]
    note = "Bought at the peak." if when == "before" else None
    assert house.attributes("sensor", "review")["ai_note"] == note


# ------------------------------------------- ai-03: whose fees are in the net figure


def win_ten_days(house: House) -> None:
    """Ten days with a free model, each 0.10 better in the replay."""
    hub = house.hub
    today = dt_util.now().date()
    for back in range(10, 0, -1):
        sent = today - timedelta(days=back + 1)
        assert hub.ai_usage.reserve(sent, "forecast", {"ai_free": True})
        day = (today - timedelta(days=back)).isoformat()
        hub.record_ai_result(day, PAIR, 10.0, 15.0)
        hub.comparison.results[day].update(local_cost=0.1, ai_cost=0.0, saved=0.1)


@pytest.mark.parametrize("earlier", [False, True])
async def test_ai_03_fees_belong_to_the_model_that_charged_them(
    house: House, provider: Provider, earlier: bool
) -> None:
    """The net figure of a new model leaves out what the last model charged."""
    house.freezer.move_to(at("2026-06-20T12:00"))
    await house.start({**AI, "ai_vote": True})
    hub = house.hub
    today = dt_util.now().date()
    if earlier:
        for back in range(30, 11, -1):  # 19 requests at 0.30 is 5.70
            sent = today - timedelta(days=back)
            assert hub.ai_usage.reserve(sent, "forecast", {"ai_call_cost": 0.3})
    provider.use_model("two")
    hub.reset_ai_evidence()
    win_ten_days(house)
    # Ten days at 0.10 is 1.00, and the new model is free.
    assert hub.comparison.status()["estimated_net_saving"] == 1.0
    assert hub.comparison.suspension() is None
    # The allowance still knows every request.
    calls = hub.ai_usage.status(today, hub.options)["total_calls"]
    assert calls == (29 if earlier else 10)

    # The same figure after a restart.
    saved = hub.comparison.dump()
    again = Comparison(hub)
    assert again.restore(saved)
    assert again.status()["estimated_net_saving"] == 1.0
    # A file from before this was kept, or a damaged one, charges every fee.
    whole = -4.7 if earlier else 1.0
    saved.pop("earlier", None)
    for damaged in (None, "x", {"forecast": 7}, {"forecast": "2099-01-01"}):
        old = Comparison(hub)
        assert old.restore({**saved, "earlier": damaged} if damaged else saved)
        assert old.status()["estimated_net_saving"] == whole


async def test_ai_03_the_new_models_own_fees_all_count(
    house: House, provider: Provider
) -> None:
    """From its first evening on, a new model pays for its failed requests too."""
    house.freezer.move_to(at("2026-06-10T20:29"))
    await house.start({**AI, "ai_call_cost": 0.3})
    await house.minutes(2)
    provider.use_model("two")
    answer = provider.answer
    provider.answer = HomeAssistantError("Offline")
    await house.jump(at("2026-06-11T20:31"))
    provider.answer = answer
    await house.jump(at("2026-06-12T20:31"))
    await house.jump(at("2026-06-14T12:00"))
    assert len(provider.asked) == 3
    hub = house.hub
    hub.record_ai_result("2026-06-13", PAIR, 10.0, 15.0)
    hub.comparison.results["2026-06-13"]["saved"] = 1.0
    # Two requests by the new model at 0.30. The first model's 0.30 is not its.
    assert hub.comparison.status()["estimated_net_saving"] == 0.4


async def test_ai_03_a_change_found_at_the_start_leaves_old_fees_behind(
    house: House, provider: Provider
) -> None:
    """A model changed while HECS was stopped starts with no fees of its own."""
    house.freezer.move_to(at("2026-06-20T12:00"))
    entry = await house.start(AI)
    today = dt_util.now().date()
    old = house.hub.ai_usage
    assert old.reserve(today - timedelta(days=12), "forecast", {"ai_call_cost": 0.3})
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    provider.use_model("two")
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.ai_usage is not old
    win_ten_days(house)
    assert house.hub.ai_usage.status(today, {})["total_calls"] == 11
    assert house.hub.comparison.status()["estimated_net_saving"] == 1.0
