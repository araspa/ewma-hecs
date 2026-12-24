# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The forecast challenger never gets a command path."""

from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from custom_components.hecs.ai_comparison import Comparison

from .common import House, at
from .test_learning import saved_day, start_with

AI = {"ai_task": "ai_task.test", "ai_vote": True, "ai_call_cost": 0.02}


async def test_upgrade_offer_once(house: House, hass_storage: dict[str, Any]) -> None:
    with patch(
        "custom_components.hecs.coordinator.persistent_notification.async_create"
    ) as create:
        await start_with(house, hass_storage, [])
        calls = [
            c
            for c in create.call_args_list
            if c.kwargs.get("notification_id") == "hecs_ai_setup"
        ]
        assert len(calls) == 1
        create.reset_mock()
        await house.hass.config_entries.async_reload(house.hub.config_entry.entry_id)
        assert not [
            c
            for c in create.call_args_list
            if c.kwargs.get("notification_id") == "hecs_ai_setup"
        ]


async def test_skip_is_local(house: House, hass_storage: dict[str, Any]) -> None:
    with patch(
        "custom_components.hecs.coordinator.persistent_notification.async_create"
    ) as create:
        await start_with(house, hass_storage, [], ai_seen=True)
        assert not house.hub.ai_entity
        assert not [
            c
            for c in create.call_args_list
            if c.kwargs.get("notification_id") == "hecs_ai_setup"
        ]


async def test_scores_survive_reload_only_for_the_same_source(house: House) -> None:
    await house.start(AI)
    hub = house.hub
    yesterday = dt_util.now().date() - timedelta(days=1)
    hub.record_ai_result(
        yesterday.isoformat(),
        {"solar": 9.0, "load": 28.0, "own_solar": 8.0, "own_load": 30.0},
        10.0,
        25.0,
    )
    state = hub.comparison.status()
    assert state["solar_error_change_pct"] == 50
    assert state["load_error_change_pct"] == 40
    assert state["local_solar_mae_kwh"] == 2
    assert state["ai_solar_mae_kwh"] == 1
    assert state["local_load_mae_kwh"] == 5
    assert state["ai_load_mae_kwh"] == 3
    assert state["estimated_net_saving"] is None
    stored = hub.comparison.dump()
    restored = Comparison(hub)
    assert restored.restore(stored)
    assert restored.status() == state
    assert not Comparison(hub).restore({**stored, "model": "changed"})
    hub.reset_ai_evidence()
    assert hub.comparison.status()["comparison_days"] == 0


async def test_fee_loss_holds_vote(house: House) -> None:
    await house.start(AI)
    hub = house.hub
    hub.ai = {"load": 26, "own_load": 20, "solar": 18, "own_solar": 28}
    hub.ai["day"] = dt_util.now().date().isoformat()
    for i in range(10):
        day = dt_util.now().date() - timedelta(days=10 - i)
        assert hub.ai_usage.reserve(day - timedelta(days=1), "forecast", AI)
        hub.ai_error.update(0.1)
        hub.own_error.update(0.2)
        hub.record_ai_result(
            day.isoformat(),
            {"solar": 9.0, "load": 14.0, "own_solar": 7.0, "own_load": 11.0},
            10.0,
            15.0,
        )
        hub.comparison.results[day.isoformat()]["saved"] = 0.01
    assert hub.comparison.outcome()[0] == 10
    assert hub.comparison.status()["estimated_net_saving"] == -0.1
    assert hub.ai_vote() == (0, 1, 1)
    hub.comparison.results[day.isoformat()]["saved"] = 0.5
    assert hub.comparison.status()["estimated_net_saving"] == 0.39
    assert hub.ai_vote()[0] == 0.5
    hub.reset_ai_evidence()
    assert hub.ai_usage.comparison_cost(dt_util.now().date(), 30) == 0.2


async def test_untrusted_history_cannot_claim_gains(house: House) -> None:
    await house.start(AI)
    results = house.hub.comparison
    today = dt_util.now().date()
    malformed = {
        "pv": 1,
        "base": 1,
        "ai_pv": 1,
        "ai_base": 1,
        "actual_pv": 5,
        "actual_base": 5,
        "saved": float("inf"),
    }
    assert results.restore(
        {
            "model": results.source,
            "pending": [],
            "results": {
                "bad": {},
                "2000-02-03": {"saved": 2},
                today.isoformat(): malformed,
                (today - timedelta(days=2)).isoformat(): malformed,
            },
        }
    )
    assert not results.results
    assert results.outcome() == (0, None, None)


async def test_frozen_pair_priced_after_close(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T20:20"))
    await house.start(AI)
    hub = house.hub
    day = date(2026, 6, 11)
    key = day.isoformat()
    hub.record_ai_baseline(key)
    assert key in hub.comparison.pending
    house.freezer.move_to(at("2026-06-12T00:04"))
    for row in saved_day(day, load=0.8, pv=0.5):
        hub.ledger.rows[row.ts] = row
    hub.record_ai_result(
        key,
        {"solar": 12.0, "load": 20.0, "own_solar": 11.0, "own_load": 22.0},
        12.0,
        19.2,
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert hub.comparison.status()["cost_days"] == 1
    assert hub.comparison.status()["estimated_net_saving"] is None
    assert not hub.control


async def test_keep_the_better_local_channel_and_report_demand_change(
    house: House,
) -> None:
    await house.start(AI)
    hub = house.hub
    today = dt_util.now().date()
    for n in range(1, 23):
        day = (today - timedelta(days=n)).isoformat()
        observed = 20 if n == 1 else 10
        hub.record_ai_result(
            day,
            {"own_solar": 8.0, "solar": 6.0, "own_load": 15.0, "load": 10.0},
            8.0,
            observed,
        )
        hub.ai_error.update(0.1)
        hub.own_error.update(0.3)
    hub.ai = {
        "day": today.isoformat(),
        "solar": 6.0,
        "own_solar": 8.0,
        "load": 10.0,
        "own_load": 15.0,
    }
    share, solar, load = hub.ai_vote()
    assert share == 0.5
    assert solar == 1
    assert load < 1
    assert "10.0 kWh higher" in hub.comparison.status()["demand_pattern"]
    hub.ai["day"] = (today - timedelta(days=1)).isoformat()
    assert hub.ai_vote() == (0, 1, 1)


async def test_ignore_broken_costs_and_invalid_data(house: House) -> None:
    await house.start(AI)
    hub = house.hub
    today = dt_util.now().date()
    point = {
        "pv": 1,
        "base": 1,
        "ai_pv": 1,
        "ai_base": 1,
        "actual_pv": 3,
        "actual_base": 7,
    }
    rows = {
        (today - timedelta(days=n)).isoformat(): {**point, **values}
        for n, values in enumerate(
            [
                {"saved": 5.0},
                {"base": -1.0},
                {"actual_pv": 10**400},
                {"local_cost": 1.0, "ai_cost": 0.5, "saved": 4.0},
            ],
            1,
        )
    }
    assert hub.comparison.restore({"model": hub.comparison.source, "results": rows})
    assert hub.comparison.outcome() == (0, None, None)
    assert hub.comparison.status()["comparison_days"] == 2


async def test_elapsed_hours_drive_daily_forecasts(house: House) -> None:
    await house.start()
    tz = ZoneInfo("Australia/Sydney")
    hub = house.hub
    with patch.object(hub, "expected_load", return_value=1):
        for first, total in (("2026-10-04", 23), ("2026-04-05", 25)):
            start = datetime.fromisoformat(first).replace(tzinfo=tz)
            assert hub._day_load(start, start + timedelta(days=1)) == total


async def test_no_cost_evidence_when_plan_has_no_battery_reading(house: House) -> None:
    house.freezer.move_to(at("2026-06-10T20:20"))
    await house.start(AI)
    hub = house.hub
    hub._planned_blind = True
    hub.record_ai_baseline("2026-06-11")
    assert not hub.comparison.pending


async def test_upgrade_requalifies_without_repeating_request(house: House) -> None:
    await house.start(AI)
    hub = house.hub
    day = (dt_util.now().date() + timedelta(days=1)).isoformat()
    for _ in range(12):
        hub.ai_error.update(0.1)
        hub.own_error.update(0.2)
    legacy = {
        "ai_source": [hub.ai_entity, hub.ai_calendar],
        "ai": {"day": day, "note": "Old forecast"},
        "ai_error": hub.ai_error.dump(),
        "own_error": hub.own_error.dump(),
        "ai_pending": {day: {"solar": 9, "load": 15, "own_solar": 8, "own_load": 16}},
    }
    hub.reset_ai_evidence()
    hub._restore_ai(legacy)
    assert hub.ai_error.n == hub.own_error.n == 0
    assert hub.ai == {"day": day}
    assert not hub.ai_pending
    assert hub.ai_vote() == (0, 1, 1)


async def test_old_wins_do_not_qualify_a_sparse_window(house: House) -> None:
    await house.start(AI)
    hub = house.hub
    today = dt_util.now().date()
    hub.ai = {
        "day": today.isoformat(),
        "load": 18,
        "own_load": 20,
        "solar": 21,
        "own_solar": 18,
    }
    for _ in range(20):
        hub.ai_error.update(0.1)
        hub.own_error.update(0.4)
    for n in range(10):
        assert hub.ai_vote() == (0, 1, 1)
        hub.record_ai_result(
            (today - timedelta(days=n + 1)).isoformat(),
            {"solar": 9, "load": 14, "own_solar": 7, "own_load": 11},
            10,
            15,
        )
    assert hub.ai_vote()[0] == 0.5
    house.freezer.tick(timedelta(days=21))
    hub.ai["day"] = dt_util.now().date().isoformat()
    assert hub.ai_vote() == (0, 1, 1)
    assert hub.comparison.status()["comparison_days"] == 9


async def test_forecast_percentages_use_matched_totals(house: House) -> None:
    await house.start(AI)
    hub = house.hub
    today = dt_util.now().date()
    assert hub.comparison.status()["solar_error_change_pct"] is None
    # Local solar error is zero, local demand error is 1 and AI misses by 3.
    hub.record_ai_result(
        (today - timedelta(days=2)).isoformat(),
        {"solar": 8, "own_solar": 10, "load": 13, "own_load": 11},
        10,
        10,
    )
    state = hub.comparison.status()
    assert state["solar_error_change_pct"] is None
    assert state["load_error_change_pct"] == -200.0
    hub.record_ai_result(
        (today - timedelta(days=1)).isoformat(),
        {"solar": 10, "own_solar": 8, "load": 11, "own_load": 15},
        10,
        10,
    )
    # The ratios of the sums are 2/2 and 4/6. Averaging daily percentages
    # would give a misleading answer and omit the day with a zero baseline.
    state = hub.comparison.status()
    assert state["solar_error_change_pct"] == 0
    assert state["load_error_change_pct"] == 33.3
    assert state["estimated_net_saving"] is None
    assert hub.ai_vote() == (0, 1, 1)
