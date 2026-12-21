# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Replay: what the HECS plan would have saved over the weeks already on record."""

from __future__ import annotations

import threading
from datetime import date
from typing import Any

import pytest
from homeassistant.components import persistent_notification
from homeassistant.const import STATE_UNKNOWN
from homeassistant.util import dt as dt_util

from custom_components.hecs import insight as insight_module
from custom_components.hecs.core.replay import NOTE

from .common import FLAT, FRONIUS, House
from .insight_helpers import notes, reload, restart_with, saved_days

DAY = date(2026, 6, 9)  # the last whole day before the house fixture's Wednesday
BOUGHT = {"load": 1.0, "grid_in": 1.0}  # every kWh bought, the battery unused
REPLAY = "hecs_replay"


async def test_upgrade_from_1_5_with_nothing_saved(house: House) -> None:
    """A first start has no history: the sensor waits and nothing is said."""
    await house.start()
    assert house.state("sensor", "replay_saving") == STATE_UNKNOWN
    assert house.attributes("sensor", "replay_saving")["note"] is None
    assert REPLAY not in notes(house.hass)


async def test_the_replay_is_told_once(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Weeks on record fill the sensor and one notification, never a second."""
    await restart_with(house, hass_storage, rows=saved_days(DAY, 9, **BOUGHT))
    saved = float(house.state("sensor", "replay_saving"))
    assert saved > 0
    attrs = house.attributes("sensor", "replay_saving")
    assert attrs["days"] == 9
    assert attrs["actual"] - attrs["planned"] == pytest.approx(saved, abs=0.02)
    assert attrs["note"].startswith(NOTE)  # the upper bound is always said
    assert attrs["best_day"] is not None
    told = notes(house.hass)[REPLAY]
    assert told.startswith("Over the last 9 days HECS's plan would have cost $")
    assert NOTE in told
    persistent_notification.async_dismiss(house.hass, REPLAY)
    await reload(house)
    assert float(house.state("sensor", "replay_saving")) == saved
    assert REPLAY not in notes(house.hass)


async def test_an_old_house_is_not_told(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A 1.x house running for months already sees its savings: sensor only."""
    old = dt_util.utcnow().timestamp() - 90 * 86400
    await restart_with(
        house,
        hass_storage,
        rows=saved_days(DAY, 9, **BOUGHT),
        drop=("insight",),
        store={"since": old},
    )
    assert float(house.state("sensor", "replay_saving")) > 0
    assert REPLAY not in notes(house.hass)


async def test_no_notification_without_a_saving(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """One flat price and an empty battery: nothing to gain, so nothing is said."""
    rows = saved_days(DAY, 9, soc=10.0, **BOUGHT)
    await restart_with(house, hass_storage, rows=rows, plan=FLAT)
    assert float(house.state("sensor", "replay_saving")) <= 0
    assert "little to gain" in house.attributes("sensor", "replay_saving")["note"]
    assert REPLAY not in notes(house.hass)


async def test_the_replay_runs_off_the_event_loop(
    house: House, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Weeks of planning are heavy, so they run in a worker thread."""
    loop_thread = threading.get_ident()
    threads: list[int] = []
    real = insight_module.replay

    def watched(*args: Any, **kwargs: Any) -> Any:
        threads.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(insight_module, "replay", watched)
    await restart_with(house, hass_storage, rows=saved_days(DAY, 9, **BOUGHT))
    assert threads
    assert loop_thread not in threads


async def test_replayed_again_after_a_week(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The replay is run again weekly, and the notification still only once."""
    await restart_with(house, hass_storage, rows=saved_days(DAY, 9, **BOUGHT))
    insight = house.hub.insight
    first = insight._replay_tried
    assert first is not None
    await house.minutes(10)
    assert insight._replay_tried == first
    house.freezer.tick(7 * 86400)
    await house.tick()
    assert insight._replay_tried is not None
    assert insight._replay_tried > first
    assert list(notes(house.hass)).count(REPLAY) == 1


async def test_watch_only_writes_nothing(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The replay, the savings and the always-on use never touch a device."""
    await house.add_inverter()
    await restart_with(
        house,
        hass_storage,
        rows=saved_days(DAY, 9, **BOUGHT),
        watch_only=True,
        **FRONIUS,
    )
    await house.minutes(10)
    assert house.hub.insight.replayed is not None
    assert house.hub.insight.looked
    assert house.sent() == []


async def test_replay_without_enough_recent_history_clears_the_previous_estimate(
    house: House, hass_storage: dict[str, Any]
) -> None:
    await restart_with(house, hass_storage, rows=saved_days(DAY, 9, **BOUGHT))
    assert house.state("sensor", "replay_saving") != STATE_UNKNOWN
    house.hub.ledger.rows.clear()
    await house.hub.insight.async_replay()
    assert house.state("sensor", "replay_saving") == STATE_UNKNOWN
    assert house.attributes("sensor", "replay_saving")["days"] is None
