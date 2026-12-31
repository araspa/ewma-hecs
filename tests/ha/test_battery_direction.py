# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery whose direction was flipped after days of use the wrong way round."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import House

LOAD = 0.8  # what the house really used in every hour


def saved_days(now: datetime, wrong: int, right: int) -> dict[int, HourRow]:
    """Days without a house meter: filled at noon from the sun, emptied at night."""
    rows, level = {}, 20.0
    today = dt_util.start_of_local_day(now)
    first = today - timedelta(days=wrong)
    last = dt_util.as_utc(now).replace(minute=0, second=0, microsecond=0)
    ts = int(dt_util.as_utc(first).timestamp())
    while ts < last.timestamp():
        hour = dt_util.as_local(dt_util.utc_from_timestamp(ts)).hour
        kw = 1.0 if 9 <= hour < 15 else -LOAD if hour >= 17 else 0.0
        level += kw * 10
        came, went = max(kw, 0.0), max(-kw, 0.0)
        pv, grid_in = (LOAD + 1.0, 0.0) if kw > 0 else (0.0, LOAD + kw)
        if ts < last.timestamp() - right * 3600:
            came, went = went, came
        load = max(pv + grid_in + went - came, 0.0)
        rows[ts] = HourRow(
            ts=ts,
            pv=pv,
            grid_in=grid_in,
            batt_in=came,
            batt_out=went,
            load=load,
            soc=level,
            seconds=3600,
            t_out=20.0,
        )
        ts += 3600
    return rows


def warning(house: House) -> str | None:
    return house.hub.data.problems.get("battery_sign")


@pytest.mark.parametrize("measured", [False, True])
async def test_saved_hours_follow_the_flip(house: House, measured: bool) -> None:
    """The warning goes, and the house is learned again from the corrected hours."""
    house.freezer.move_to(house.freezer().replace(hour=14, minute=50))
    await house.start()
    hub = house.hub
    rows = saved_days(dt_util.now(), wrong=5, right=5)
    if measured:
        for row in rows.values():
            row.load = LOAD
    hub.ledger.rows = dict(rows)
    before = {ts: (row.batt_in, row.batt_out) for ts, row in rows.items()}
    learned = hub.load_model
    await hub._keep_days(dt_util.now())
    yesterday = (dt_util.now() - timedelta(days=1)).date()
    if not measured:
        assert hub.daybook.days[yesterday].used != pytest.approx(24 * LOAD)
    await house.tick()
    assert warning(house)

    await house.minutes(20)  # the hour ends
    turned = [ts for ts, was in before.items() if rows[ts].batt_in != was[0]]
    assert turned
    assert all(
        (rows[ts].batt_in, rows[ts].batt_out) == before[ts][::-1] for ts in turned
    )
    assert {ts: row.load for ts, row in rows.items()} == pytest.approx(
        dict.fromkeys(rows, LOAD)
    )
    assert warning(house) is None
    assert (hub.load_model is learned) is measured
    if not measured:
        assert hub.load_model.predict(20, False, 20.0, 2) == pytest.approx(LOAD)
        assert hub.insight.baseload.watts == 800
    await hub._keep_days(dt_util.now())
    assert hub.daybook.days[yesterday].used == pytest.approx(24 * LOAD, abs=0.01)

    await hub.async_save()
    assert await house.hass.config_entries.async_reload(house.entry.entry_id)
    kept = house.hub.ledger.rows
    assert [kept[ts].batt_in for ts in turned] == [rows[ts].batt_in for ts in turned]


async def test_a_direction_that_is_still_wrong_keeps_its_warning(house: House) -> None:
    house.freezer.move_to(house.freezer().replace(hour=14, minute=50))
    await house.start()
    rows = saved_days(dt_util.now(), wrong=5, right=0)
    before = {ts: row.batt_in for ts, row in rows.items()}
    house.hub.ledger.rows = dict(rows)
    await house.minutes(20)
    assert {ts: rows[ts].batt_in for ts in before} == before
    assert "Flip the battery direction" in (warning(house) or "")
