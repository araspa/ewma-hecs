# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: corrections counted twice, and learners that no test had ever run."""

from __future__ import annotations

from datetime import date, timedelta
from math import exp
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Slot

from .common import FLAT, House, at, part
from .conftest import Sky
from .test_learning import saved_day
from .test_second_opinion import proven

DAY = date(2026, 6, 10)  # a Wednesday
ONE = "2026-06-10T13:00"


async def afternoon(house: House, real: list[float], away: list[float]) -> None:
    """One o'clock in a house that normally uses 1 kWh in every hour.

    `real` is what each hour since midnight used, `away` how much of each hour the
    house was set to Away or Guests. The correction for today has earned its place.
    """
    house.freezer.move_to(at(ONE))
    house.battery, house.load = 0.0, real[-1]
    await house.start({"plan": FLAT, "ai_task": "ai_task.test", "ai_vote": True})
    hub = house.hub
    assert hub.load_model.learn_day(dict.fromkeys(range(24), 1.0), {}, rest_day=False)
    for _ in range(8):
        hub.in_day.plain.update(0.2)
        hub.in_day.scaled.update(0.1)
    assert hub.in_day.on
    for row, kwh, share in zip(saved_day(DAY), real, away, strict=False):
        row.load = row.grid_in = kwh
        row.unusual_s = 3600 * share
        hub.ledger.rows[row.ts] = row


def planned(house: House, when: str) -> Slot:
    """The half hour of the plan that starts then, as made at one o'clock."""
    slots = house.hub.build_slots(at(ONE).timestamp())
    return next(s for s in slots if s.start == at(when))


def rest_of_today(house: House) -> float:
    """House use from half past one to midnight in the plan."""
    slots = house.hub.build_slots(at(ONE).timestamp())
    return sum(s.load for s in slots[1:] if s.start.date() == DAY)


# ------------------------------------------------ judge-10: Away and Guests, then today


@pytest.mark.parametrize(
    ("setting", "used", "kw"),
    [
        # Away expects 0.6 of 1 kW and 0.6 was used: the day is right on its forecast.
        ("away", 0.6, 0.6),
        # Guests expects 1.25 of 1 kW and 1.25 was used.
        ("guests", 1.25, 1.25),
        pytest.param("normal", 1.0, 1.0, id="control-normal"),
    ],
)
async def test_judge_10_away_and_guests_are_counted_once(
    house: House, setting: str, used: float, kw: float
) -> None:
    """A house that uses what Away or Guests expects keeps that forecast."""
    share = 0.0 if setting == "normal" else 1.0
    await afternoon(house, [used] * 13, [share] * 13)
    select = house.entity("select", "household")
    await house.call("select.select_option", select, option=setting)
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.001)
    assert rest_of_today(house) == pytest.approx(10.5 * kw, abs=0.01)
    # Tomorrow was never touched by the correction for today.
    slot = planned(house, "2026-06-11T10:00")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.001)


@pytest.mark.parametrize(
    ("setting", "kw"),
    [
        # Away expects 13 x 0.6 = 7.8 and 9.36 was used: 1.2 times as much. Half of
        # that counts, and it fades: 0.6 x (1 + 0.1 x 0.85 ^ 0.5) = 0.6553.
        ("away", 0.6553),
        # The same 0.72 an hour in a normal house is 0.72 times as much:
        # 1 - 0.14 x 0.85 ^ 0.5 = 0.8709. This passed before.
        pytest.param("normal", 0.8709, id="control-normal"),
    ],
)
async def test_judge_10_a_day_that_differs_is_still_corrected(
    house: House, setting: str, kw: float
) -> None:
    """Use above what Away expects still lifts the rest of the day."""
    share = 0.0 if setting == "normal" else 1.0
    await afternoon(house, [0.72] * 13, [share] * 13)
    house.hub.house = setting
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.0005)


@pytest.mark.parametrize(
    ("setting", "real", "away", "kw"),
    [
        # Home again at one. The hours away say nothing about a house with people in.
        pytest.param("normal", [0.6] * 13, [1.0] * 13, 1.0, id="came-home"),
        # Left at half past eight: 8 h at 1, one at 0.8 and 4 h at 0.6, as expected.
        pytest.param(
            "away",
            [1.0] * 8 + [0.8] + [0.6] * 4,
            [0.0] * 8 + [0.5] + [1.0] * 4,
            0.6,
            id="left",
        ),
        pytest.param("away", [1.0] * 13, [0.0] * 13, 0.6, id="control-leaves-now"),
    ],
)
async def test_judge_10_each_hour_has_the_setting_it_was_lived_in(
    house: House, setting: str, real: list[float], away: list[float], kw: float
) -> None:
    """Changing Away in the middle of a day does not make the day look odd."""
    await afternoon(house, real, away)
    house.hub.house = setting
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.001)


# ------------------------------------------- ai-04: an earned vote, and what is measured


def vote(house: House) -> None:
    """The AI has earned half the say, and moves today's sun by 0.8 and use by 1.2.

    Its half of the way from 20 to 12 kWh is 16 / 20 = 0.8, and from 20 to 28 kWh
    it is 24 / 20 = 1.2.
    """
    proven(house)
    house.hub.ai = {
        "day": DAY.isoformat(),
        "solar": 12.0,
        "own_solar": 20.0,
        "load": 28.0,
        "own_load": 20.0,
    }
    assert house.hub.ai_vote() == (0.5, pytest.approx(0.8), pytest.approx(1.2))


@pytest.mark.parametrize(
    ("voted", "kw"),
    [
        # The AI was right about today: 1.2 kWh an hour is what its forecast says.
        (True, 1.2),
        # Without the AI the day runs at 1.2 of the forecast. Half of it, fading:
        # 1 + 0.1 x 0.85 ^ 0.5 = 1.0922.
        pytest.param(False, 1.0922, id="control-no-vote"),
    ],
)
async def test_ai_04_use_the_ai_foresaw_is_not_added_again(
    house: House, voted: bool, kw: float
) -> None:
    """Today is compared with the forecast it corrects, the AI's say included."""
    house.hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    await afternoon(house, [1.2] * 13, [0.0] * 13)
    if voted:
        vote(house)
    slot = planned(house, "2026-06-10T13:30")
    assert slot.load / slot.hours == pytest.approx(kw, abs=0.0005)
    if voted:
        assert rest_of_today(house) == pytest.approx(10.5 * 1.2, abs=0.01)


def bend(ratio: float, ahead: float) -> float:
    """The correction from the panels now: it halves in about an hour and a half."""
    return 1 + (ratio - 1) * exp(-ahead / 2)


@pytest.mark.parametrize(
    ("voted", "made", "plan", "ratio"),
    [
        # 4 kW was forecast, the AI made that 3.2, and 3.2 is what the panels make.
        (True, 3.2, 3.2, 1.0),
        # The AI was wrong and 4 kW is made: 1.25 of 3.2, of which 1.2 is believed.
        (True, 4.0, 3.2, 1.2),
        pytest.param(False, 3.2, 4.0, 0.8, id="control-no-vote"),
    ],
)
async def test_ai_04_sun_the_ai_foresaw_is_not_taken_off_again(
    house: House,
    monkeypatch: pytest.MonkeyPatch,
    voted: bool,
    made: float,
    plan: float,
    ratio: float,
) -> None:
    """The panels are compared with the forecast they correct, the AI's say included."""
    house.hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    house.freezer.move_to(at(ONE))
    house.pv = made
    await house.start({"plan": FLAT, "ai_task": "ai_task.test", "ai_vote": True})
    hub = house.hub
    first = int(at("2026-06-10T12:00").timestamp())
    table = {first + i * 1800: 2.0 for i in range(12)}  # 4 kW from noon to six
    monkeypatch.setattr(hub, "solar_slots", lambda: dict(table))
    hub.solar.recent.clear()
    if voted:
        vote(house)
    hub.replan()
    await house.minutes(20)
    now = dt_util.utcnow().timestamp()
    slots = [s for s in hub.build_slots(now) if s.pv][1:]
    assert len(slots) == 9  # half past one to half past five
    for slot in slots:
        ahead = (slot.start.timestamp() - now) / 3600
        want = plan * bend(ratio, ahead)
        assert slot.pv / slot.hours == pytest.approx(want, abs=0.001), slot.start
    # What people see is the forecast made here, with or without a vote.
    hub.replan()
    await house.tick()
    shown = hub.data.solar_left
    assert shown is not None
    hub.ai = {}
    hub.replan()
    await house.tick()
    assert hub.data.solar_left == pytest.approx(shown, abs=0.1)  # one minute less sun


# --------------------------------------------- tests-11: learning from running air-con

UNIT = "climate.test_air"
OTHER = "climate.test_other"
ROOM = "sensor.test_room"


def air(key: str, entity: str) -> Any:
    """An air conditioner."""
    data = {"name": key, "kind": "ac", "entity": entity, "kw": 2.0}
    return part("load", key, key, data)


@pytest.mark.parametrize(
    ("units", "outside", "start", "speed", "learned"),
    [
        # Inside goes from 26 to 25 in half an hour, 30 outside. A house that leaks
        # 1/40 of the gap an hour warms by 4 / 40 = 0.1 an hour on its own, and
        # 1 degree in half an hour is 2.0126 an hour at the start: 2.0126 + 0.1.
        ([("cool", "cooling")], 30.0, 26.0, -2.0, ("cool", 2.1126)),
        ([("cool", None)], 30.0, 26.0, -2.0, ("cool", 2.1126)),
        # From 20 to 21 with 10 outside: it loses 10 / 40 = 0.25 an hour.
        ([("heat", "heating")], 10.0, 20.0, 2.0, ("heat", 2.2626)),
        ([("heat_cool", "heating")], 10.0, 20.0, 2.0, ("heat", 2.2626)),
        # A unit that waits, or is off, leaves the house to itself.
        ([("heat", "idle")], 10.0, 20.0, -0.5, ("idle", None)),
        ([("off", "off")], 10.0, 20.0, -0.5, ("idle", None)),
        # Nobody can tell what these do, so nothing is learned. Set to `heat_cool`, a
        # unit can heat, cool or wait. Here it waits while a hot night warms the
        # house by 0.4 in half an hour, which is not a heater of 0.6 an hour.
        ([("heat_cool", None)], 30.0, 22.0, 0.8, None),
        ([("heat_cool", None)], 30.0, 26.0, -2.0, None),
        ([("auto", None)], 30.0, 26.0, -2.0, None),
        ([("heat", "defrosting")], 10.0, 20.0, 2.0, None),
        ([("unavailable", None)], 10.0, 20.0, 2.0, None),
        ([("heat", "heating"), ("heat", "idle")], 10.0, 20.0, 2.0, None),
    ],
)
async def test_tests_11_the_air_con_teaches_only_what_it_was_seen_doing(
    hass: HomeAssistant,
    house: House,
    sky: Sky,
    units: list[tuple[str, str | None]],
    outside: float,
    start: float,
    speed: float,
    learned: tuple[str, float | None] | None,
) -> None:
    """Half an hour of cooling, heating or rest goes to its own learner, or to none."""
    sky.warm = outside + 5  # the pretend night is 5 degrees under this
    began = dt_util.utcnow().timestamp()
    names = [UNIT, OTHER][: len(units)]

    def rooms() -> float:
        hours = (dt_util.utcnow().timestamp() - began) / 3600
        unit = {"unit_of_measurement": "°C", "device_class": "temperature"}
        put = hass.states.async_set
        put(ROOM, f"{start + speed * hours:.4f}", unit, force_update=True)
        for name, (state, action) in zip(names, units, strict=True):
            put(name, state, {"hvac_action": action} if action else {})
        return 0.0

    house.extra = rooms
    parts = [air(name.partition(".")[2], name) for name in names]
    await house.start({"indoor_temp": [ROOM]}, parts)
    thermal = house.hub.thermal
    await house.minutes(32)
    seen = {
        "cool": thermal.cool_rate.n,
        "heat": thermal.heat_rate.n,
        "idle": thermal.n,
    }
    want = {"cool": 0, "heat": 0, "idle": 0}
    if learned is None:
        assert seen == want
        return
    kind, rate = learned
    assert seen == {**want, kind: 1}
    if rate is not None:
        value = (thermal.cool_rate if kind == "cool" else thermal.heat_rate).value
        assert value == pytest.approx(rate, abs=0.005)
    assert house.sent() == []


# --------------------------------------- tests-11: sun without a forecast from anybody


async def no_forecast(house: House) -> None:
    """Panels, but nobody who forecasts them. It is one in the morning."""
    await house.start({"plan": FLAT, "open_meteo": False, "arrays": []})
    assert house.hub.forecasts.solar == {}


async def test_tests_11_without_a_forecast_the_last_week_is_the_forecast(
    house: House,
) -> None:
    """The same hours of the last seven days stand in for a forecast."""
    await no_forecast(house)
    hub = house.hub

    def keep(back: int, hour: int, pv: float, seconds: float = 3600.0) -> None:
        when = at(f"{DAY - timedelta(days=back)}T{hour:02}:00")
        ts = int(when.timestamp())
        hub.ledger.rows[ts] = HourRow(ts=ts, pv=pv, load=0.5, seconds=seconds)

    for back in range(1, 8):
        # Noon: 3 kWh on four days and 1 kWh on three is (4 x 3 + 3 x 1) / 7 = 2.1429.
        keep(back, 12, 3.0 if back <= 4 else 1.0)
        # Ten o'clock was only measured in full on one day, and 2 kWh was made then.
        keep(back, 10, 2.0 if back == 3 else 0.2, 3600.0 if back == 3 else 600.0)
    keep(8, 12, 9.0)  # more than a week ago
    pattern = hub.solar_by_provider()
    assert list(pattern) == ["history"]
    table = pattern["history"]
    for when, kwh in {
        "2026-06-10T12:00": 2.1429 / 2,
        "2026-06-10T12:30": 2.1429 / 2,
        "2026-06-10T10:30": 1.0,
        "2026-06-11T12:30": 2.1429 / 2,
    }.items():
        assert table[int(at(when).timestamp())] == pytest.approx(kwh, abs=0.0001)
    # Nobody measured two in the afternoon. That is not the same as no sun.
    assert int(at("2026-06-10T14:00").timestamp()) not in table
    slots = hub.build_slots(dt_util.utcnow().timestamp())
    noon = next(s for s in slots if s.start == at("2026-06-10T12:00"))
    assert noon.pv == pytest.approx(2.1429 / 2, abs=0.0001)


async def test_tests_11_without_any_history_nothing_is_made_up(house: House) -> None:
    """No forecast and no history is no forecast."""
    await no_forecast(house)
    house.hub.ledger.rows.clear()
    assert house.hub.solar_by_provider() == {}


async def test_tests_11_control_a_real_forecast_goes_first(house: House) -> None:
    """The last week is only used when nobody forecasts the sun."""
    await house.start()
    for row in saved_day(DAY - timedelta(days=1), pv=1.0):
        house.hub.ledger.rows[row.ts] = row
    assert "history" not in house.hub.solar_by_provider()
    assert house.hub.solar_by_provider()
