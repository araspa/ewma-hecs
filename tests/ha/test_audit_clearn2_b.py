# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: shade counted once, and an AI adjustment that lasts its whole day."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow

from .common import FLAT, House, at
from .test_audit_ai2_a import (  # noqa: F401 - one of them is a fixture
    AI,
    Provider,
    provider,
)
from .test_learning import saved_day
from .test_second_opinion import proven

DAY = date(2026, 6, 10)

# ----------------------------------------------- lead-79: shade that is measured already


async def shaded_roof(house: House) -> None:
    """One in the morning. A tree halves the sun at four in the afternoon.

    Every day of the last week made 4 kWh in each hour from noon to four, and 2 kWh in
    the hour after that. HECS learned the shade while there still was a forecast.
    """
    await house.start({"plan": FLAT, "open_meteo": False, "arrays": []})
    hub = house.hub
    for back in range(1, 8):
        for hour in range(12, 17):
            ts = int(at(f"{DAY - timedelta(days=back)}T{hour}:00").timestamp())
            pv = 2.0 if hour == 16 else 4.0
            hub.ledger.rows[ts] = HourRow(ts=ts, pv=pv, load=0.5, seconds=3600.0)
    for hour, learner in enumerate(hub.solar.shade.hours):
        learner.value, learner.n = 0.5 if hour == 16 else 1.0, 10


def sun_at(house: House, when: str) -> float:
    """The expected solar power in the half hour of the plan that starts then."""
    slots = house.hub.build_slots(dt_util.utcnow().timestamp())
    slot = next(s for s in slots if s.start == at(when))
    return slot.pv / slot.hours


@pytest.mark.parametrize("ended", [False, True])
async def test_lead_79_real_production_is_not_shaded_again(
    house: House, ended: bool
) -> None:
    """What the panels really made was made in the shade, so it stands as it is."""
    await shaded_roof(house)
    if ended:  # a forecast that stopped yesterday is no forecast either
        first = int(at("2026-06-09T12:00").timestamp())
        table = {first + i * 1800: 2.0 for i in range(10)}
        house.hub.forecasts.solar = {"stopped": table}
    assert list(house.hub.solar_by_provider()) == ["history"]
    assert sun_at(house, "2026-06-10T16:00") == pytest.approx(2.0)
    assert sun_at(house, "2026-06-10T12:00") == pytest.approx(4.0)


async def test_lead_79_control_a_real_forecast_is_still_shaded(house: House) -> None:
    """A forecast that does not know the tree gets the shade HECS learned."""
    await shaded_roof(house)
    first = int(at("2026-06-10T12:00").timestamp())
    table = {first + i * 1800: 2.0 for i in range(10)}
    house.hub.forecasts.solar = {"sky": table}  # 4 kW from noon to five
    # 5 x 4 = 20 kWh becomes 4 x 4 + 2 = 18, and the day keeps its 20 kWh:
    # 2 x 20 / 18 = 2.222 at four and 4 x 20 / 18 = 4.444 at noon.
    assert sun_at(house, "2026-06-10T16:00") == pytest.approx(2.222, abs=0.001)
    assert sun_at(house, "2026-06-10T12:00") == pytest.approx(4.444, abs=0.001)


# ---------------------------------------------- ai-05: today's adjustment lasts all day


def moved(house: House, monkeypatch: pytest.MonkeyPatch, day: int) -> float:
    """How far the AI moves the use of one day in the plan, after this half hour."""
    hub = house.hub

    def use() -> float:
        slots = hub.build_slots(dt_util.utcnow().timestamp())[1:]
        return sum(s.load for s in slots if s.start.day == day)

    voted = use()
    with monkeypatch.context() as m:
        m.setattr(hub, "ai_vote", lambda *_: (0.0, 1.0, 1.0))
        return voted / use()


@pytest.mark.parametrize(
    ("failed", "allowed"), [(False, True), (True, True), (True, False)]
)
async def test_ai_05_todays_adjustment_lasts_until_midnight(
    house: House,
    provider: Provider,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    failed: bool,
    allowed: bool,
) -> None:
    """Asking about tomorrow leaves the rest of today as it was."""
    house.freezer.move_to(at("2026-06-10T20:29"))
    await house.start({**AI, "ai_vote": allowed})
    await house.minutes(2)
    await house.jump(at("2026-06-11T20:26"))
    proven(house)
    # The AI said 90 kWh. That is held to a fifth more, and to nothing at all when
    # the owner did not allow it.
    most = 1.2 if allowed else 1.0
    assert moved(house, monkeypatch, 11) == pytest.approx(most)
    assert moved(house, monkeypatch, 12) == pytest.approx(1.0)
    if failed:
        provider.answer = HomeAssistantError("Offline")
    await house.minutes(7)
    assert len(provider.asked) == 2
    assert house.hub.ai["day"] == "2026-06-12"
    for restarted in (False, True):
        if restarted:
            assert house.entry is not None
            await house.hass.config_entries.async_reload(house.entry.entry_id)
            await house.tick()
        assert moved(house, monkeypatch, 11) == pytest.approx(most)
        # No answer about tomorrow is no reason to move tomorrow.
        tomorrow = 1.0 if failed else most
        assert moved(house, monkeypatch, 12) == pytest.approx(tomorrow)
    # What the sensor says still is about the day it names.
    marks = house.attributes("sensor", "second_opinion")
    assert marks["for_day"] == "2026-06-12"
    assert marks["house_moved_by"] == pytest.approx((tomorrow - 1) * 100)
    assert house.sent() == []


@pytest.mark.parametrize(
    "now", [pytest.param("20:27", id="control-before-asking"), "20:45"]
)
async def test_ai_05_today_is_still_compared_with_the_adjusted_forecast(
    house: House,
    provider: Provider,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
    now: str,
) -> None:
    """A day that runs as the AI said is not corrected a second time after 20:30."""
    provider.answer = HomeAssistantError("Offline")
    house.freezer.move_to(at("2026-06-10T20:15"))
    house.battery, house.load, house.pv = 0.0, 1.2, 3.2
    await house.start({**AI, "plan": FLAT, "ai_vote": True})
    hub = house.hub
    assert hub.load_model.learn_day(dict.fromkeys(range(24), 1.0), {}, rest_day=False)
    for _ in range(8):  # the correction for today has earned its place
        hub.in_day.plain.update(0.2)
        hub.in_day.scaled.update(0.1)
    for row in saved_day(DAY, load=1.2, grid_in=1.2)[:20]:
        hub.ledger.rows[row.ts] = row
    first = int(at("2026-06-10T19:30").timestamp())
    table = {first + i * 1800: 2.0 for i in range(6)}  # 4 kW, a long summer evening
    table[int(at("2026-06-11T12:00").timestamp())] = 2.0
    monkeypatch.setattr(hub, "solar_slots", lambda: dict(table))
    hub.solar.recent.clear()
    proven(house)
    # Half of the way from 20 to 12 kWh of sun is 16 / 20 = 0.8, and half of the way
    # from 20 to 28 kWh of use is 24 / 20 = 1.2.
    pair = {"solar": 12.0, "own_solar": 20.0, "load": 28.0, "own_load": 20.0}
    hub.ai = {"day": "2026-06-10", **pair}
    hub.ai_pending = {"2026-06-10": pair}
    hub.replan()
    while dt_util.now() < at(f"2026-06-10T{now}"):
        await house.minutes(1)
    asked = now == "20:45"
    assert len(provider.asked) == asked
    assert hub.ai["day"] == ("2026-06-11" if asked else "2026-06-10")
    slots = hub.build_slots(dt_util.utcnow().timestamp())[1:]
    today = [s for s in slots if s.start.date() == DAY]
    # The house uses 1.2 for the 1.0 kW HECS expected, and the panels make 3.2 of 4 kW.
    # That is what the AI said, so nothing is left to correct.
    sunny = [s.pv / s.hours for s in today if s.pv]
    assert sunny == pytest.approx([3.2] * len(sunny))
    assert len(sunny) == (3 if asked else 4)  # until half past ten
    assert [s.load / s.hours for s in today] == pytest.approx([1.2] * len(today))
