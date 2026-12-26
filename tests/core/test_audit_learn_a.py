# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of what HECS learned: sun advice, room scores, the test run, solar storage."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.insights import Insight, insights
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import HOLD, Limits
from custom_components.hecs.core.rooms import RoomModels
from custom_components.hecs.core.shadow import Shadow, ShadowDay
from custom_components.hecs.core.solar import SolarModel
from custom_components.hecs.core.tariff import Tariff, Window
from custom_components.hecs.core.thermal import Thermal

START = datetime(2026, 7, 1, tzinfo=UTC)
# 0.15 from 00:00 to 06:00, 0.50 from 15:00 to 21:00, else 0.30. Selling pays 0.05.
TOU = Tariff(
    "TOU",
    base_rate=0.30,
    windows=[Window("Off peak", 0.15, 0, 360), Window("Peak", 0.50, 900, 1260)],
    export_rate=0.05,
)

# ---------------------------------------------------------------- sun advice

BIGGER = (
    "The battery filled up early on most of those days, so a bigger one would keep "
    "more sun."
)
LESS_GRID = "Charge the battery less from the grid so it has room for the sun each day."
RESERVE = "Lower the battery reserve so it has room for the sun each morning."
# Sun sold at noon, power bought back in the evening and at night.
SOLD_AND_BOUGHT = {
    12: {"pv": 5, "load": 1, "grid_out": 4},
    19: {"load": 9, "batt_out": 8, "grid_in": 1},
    22: {"load": 3, "grid_in": 3},
}
NIGHT_FILL = {1: {"grid_in": 4.5, "batt_in": 4.5}, 2: {"grid_in": 4.5, "batt_in": 4.5}}


def sun_finding(*days: dict[int, dict[str, float]], battery: float = 10) -> Insight:
    """The finding about sold sun for these days, one row for each hour."""
    rows = [
        HourRow(
            ts=int((START + timedelta(days=day, hours=hour)).timestamp()),
            seconds=3600,
            **fields.get(hour, {}),
        )
        for day, fields in enumerate(days)
        for hour in range(24)
    ]
    found = insights(
        rows,
        TOU,
        lambda ts: datetime.fromtimestamp(ts, UTC),
        has_battery=battery > 0,
        battery_kwh=battery,
        limit=9,
    )
    return next((i for i in found if i.key == "sun_sold_then_bought"), None)


@pytest.mark.parametrize(
    ("morning", "advice"),
    [
        # All 9 kWh came from the grid at night.
        (NIGHT_FILL, LESS_GRID),
        # 4.5 kWh from the grid and 4 of sun: sun alone did not fill 8 of the 10 kWh.
        (
            {1: NIGHT_FILL[1], 10: {"pv": 5, "load": 1, "batt_in": 4}},
            LESS_GRID,
        ),
        # One hour with both: 5 kWh in, of which 4 were bought. Then 3 more of sun.
        (
            {
                9: {"pv": 2, "load": 1, "grid_in": 4, "batt_in": 5},
                10: {"pv": 3, "batt_in": 3},
            },
            LESS_GRID,
        ),
    ],
)
def test_gaplearn_01_a_battery_full_of_bought_power_is_not_too_small(
    morning, advice
) -> None:
    """Only a battery that the sun filled is called too small."""
    found = sun_finding(*[{**SOLD_AND_BOUGHT, **morning}] * 7)
    assert found.action == advice


@pytest.mark.parametrize(
    ("morning", "advice"),
    [
        # 9 kWh of sun went in, and none was bought: 9 is over 8.
        ({10: {"pv": 10, "load": 1, "batt_in": 9}}, BIGGER),
        # Only 2 kWh went in at all.
        ({10: {"pv": 3, "load": 1, "batt_in": 2}}, RESERVE),
    ],
)
def test_gaplearn_01_advice_for_a_battery_on_sun_only_stays(morning, advice) -> None:
    """Without night charging the advice is the same as before."""
    found = sun_finding(*[{**SOLD_AND_BOUGHT, **morning}] * 7)
    assert found.action == advice


def test_gaplearn_01_most_days_decide_the_advice() -> None:
    """Three days of night charging do not hide four days on which sun filled it."""
    sunny = {**SOLD_AND_BOUGHT, 10: {"pv": 10, "load": 1, "batt_in": 9}}
    bought = {**SOLD_AND_BOUGHT, **NIGHT_FILL}
    assert sun_finding(*[sunny] * 4, *[bought] * 3).action == BIGGER
    assert sun_finding(*[sunny] * 3, *[bought] * 4).action == LESS_GRID


def test_gaplearn_01_power_sold_from_the_battery_is_not_sun() -> None:
    """A house whose panels made nothing did not sell sun."""
    day = {
        2: {"grid_in": 9, "batt_in": 9},
        18: {"batt_out": 6, "grid_out": 6},
        22: {"load": 5, "grid_in": 5},
    }
    assert sun_finding(*[day] * 7) is None
    # The two meters never agree to the last bit, and that rest is not sun.
    day[18] = {"batt_out": 5.6, "grid_out": 6}
    assert sun_finding(*[day] * 7) is None


def test_gaplearn_01_only_the_sun_is_counted_and_priced() -> None:
    """Battery power sold at 18:00 adds nothing to the sun that was sold at noon."""
    day = {
        12: {"pv": 5, "load": 1, "grid_out": 4},
        16: {"load": 2, "grid_in": 2},
        18: {"load": 1, "batt_out": 6, "grid_out": 5},
        22: {"load": 3, "grid_in": 3},
    }
    found = sun_finding(*[day] * 7)
    # 4 kWh of sun sold at 0.05. Bought after noon: (2 x 0.50 + 3 x 0.30) / 5 = 0.38.
    # The smaller of 4 and 5 is 4, and 4 x (0.38 - 0.05) = 1.32 a day, 481.80 a year.
    assert found.yearly == pytest.approx(481.80)
    assert "bought 28 kWh back" in found.detail  # 4 kWh on 7 days


def test_gaplearn_01_a_house_without_a_battery_reads_the_same() -> None:
    """The sum for plain sun sold and bought back does not change."""
    day = {
        12: {"pv": 5, "load": 1, "grid_in": 0.5, "grid_out": 4.5},
        22: {"load": 5, "grid_in": 5},
    }
    found = sun_finding(*[day] * 7, battery=0)
    # 4.5 kWh x (0.30 - 0.05) x 365 days = 410.62 a year.
    assert found.yearly == pytest.approx(410.62, abs=0.01)
    nothing_after = {8: {"grid_in": 1}, 20: {"pv": 2, "grid_out": 2}}
    assert sun_finding(*[nothing_after] * 7, battery=0) is None
    noise = {12: {"pv": 1, "grid_out": 0.04}, 22: {"grid_in": 3}}
    assert sun_finding(*[noise] * 7, battery=0) is None


# --------------------------------------------------------------- room scores


def tick(rooms: RoomModels, now: float, temp: float) -> dict:
    """One reading at 30 degrees outside without sun, with the air-con off."""
    rooms.update(now, {"one": temp}, mode="off", weather=(30, 0), t_out=30)
    return rooms.report()["one"]


def losing_room() -> RoomModels:
    """A room that stays at 20 while its forecast says that it warms up."""
    rooms = RoomModels("one")
    rooms.load({"one": {"model": Thermal(k=0.1, g=0.0, n=48).dump()}})
    for now in range(0, 30 * 1800 + 1, 300):
        tick(rooms, now, 20)
    return rooms


def restart(rooms: RoomModels) -> RoomModels:
    again = RoomModels("one")
    again.load(json.loads(json.dumps(rooms.dump())))
    return again


def test_gaplearn_02_a_losing_score_survives_a_restart() -> None:
    """The errors of a room forecast that lost are kept, like those of one that won."""
    rooms = losing_room()
    before = rooms.report()["one"]
    # After 24 lost windows the forecast is set aside, and no more are scored.
    assert before["scored"] == 24
    assert not before["ready"]
    after = restart(rooms).report()["one"]
    assert after["scored"] == 24
    assert after["mae"] == before["mae"] > 0
    assert after["persistence_mae"] == 0  # the room never moved


def test_gaplearn_02_a_restart_gives_no_free_start() -> None:
    """A forecast that lost must earn its place again after a restart too."""
    rooms = restart(losing_room())
    now, temp = 10**6, 20.0
    row = tick(rooms, now, temp)
    for _ in range(100 * 6):
        if row["ready"]:
            break
        now, temp = now + 300, temp + (30 - temp) * 0.01  # now it does warm up
        row = tick(rooms, now, temp)
    assert row["ready"]
    # 24 windows lost, none won since: the last reading is still the better guess.
    assert row["source"] == "persistence"


def test_gaplearn_02_other_scores_load_as_before() -> None:
    """A winning score is kept, and a score without its forecast is not."""
    fit = Thermal(k=0.1, g=0.0, n=90)
    saved = {"model": fit.dump(), "scored": 40, "error": 10.0, "baseline": 20.0}
    rooms = RoomModels("one")
    rooms.load({"one": saved})
    assert rooms.report()["one"]["scored"] == 40
    assert rooms.report()["one"]["mae"] == 0.25  # 10 / 40
    for bad in (
        {**saved, "model": {**fit.dump(), "k": 9}},  # the fit is damaged
        {**saved, "model": {**fit.dump(), "n": 5}},  # too young to have a score
        {**saved, "error": -1},
    ):
        rooms.load({"one": bad})
        assert rooms.report()["one"]["scored"] == 0


# -------------------------------------------------------------- the test run

SPEC = BatterySpec(10, 5, 5, round_trip=1.0)
FIRST = "2026-07-01"
# 24 kWh bought at 0.30 is 7.20. HECS held the battery at 5 kWh and the real one
# ended at 4, so HECS has 1 kWh more, worth 0.30: 7.20 - 0.30 = 6.90.
WHOLE_DAY = ShadowDay(FIRST, 7.2, 6.9, 24)


def follow(shadow: Shadow, hours: range) -> None:
    """Follow these hours, counted from the first midnight, with a held battery."""
    for hour in hours:
        when = START + timedelta(hours=hour)
        ts = int(when.timestamp())
        for second in range(0, 3600, 300):
            shadow.decide(ts + second, HOLD, 0)
        level = 40 if hour == 23 else 50
        row = HourRow(ts, load=1, grid_in=1, seconds=3600, soc=level)
        day = when.date().isoformat()
        shadow.hour(day, when, row, 0.30, 0, 50, SPEC, Limits())


def test_gaplearn_03_a_pause_after_midnight_keeps_the_finished_day() -> None:
    """A day that was followed to its end counts, also when the run stops at 00:20."""
    shadow = Shadow()
    follow(shadow, range(24))
    shadow.decide((START + timedelta(days=1)).timestamp(), HOLD, 0)
    shadow.pause()
    assert shadow.days == [WHOLE_DAY]
    shadow.pause()  # every update with control on pauses again
    follow(shadow, range(24, 26))
    assert shadow.days == [WHOLE_DAY]


def test_gaplearn_03_a_pause_after_a_restart_keeps_the_finished_day() -> None:
    """The finished day also counts when Home Assistant restarted in between."""
    shadow = Shadow()
    follow(shadow, range(24))
    again = Shadow.restore(json.loads(json.dumps(shadow.dump())))
    again.pause()
    assert again.days == [WHOLE_DAY]


def test_gaplearn_03_other_pauses_still_break_the_day() -> None:
    """A day that had not ended is never counted, however late the pause."""
    shadow = Shadow()
    follow(shadow, range(23))
    shadow.pause()
    assert shadow.days == []
    follow(shadow, range(23, 25))
    assert shadow.days == []
    whole = Shadow()
    follow(whole, range(25))  # without a pause the day counts, as before
    whole.pause()
    assert whole.days == [WHOLE_DAY]


# ------------------------------------------------------------- solar storage


@pytest.mark.parametrize(
    "damage",
    [
        {"skills": [1]},
        {"skills": "x"},
        {"skills": 5},
        {"shade": 5},
        {"shade": True},
        {"shade": {"1": 2}},
        {"skills": [1], "shade": 5},
    ],
)
def test_gaplearn_04_a_damaged_solar_part_is_empty(damage) -> None:
    """A saved part with the wrong shape is empty, and the other parts still load."""
    old = SolarModel()
    old.skill("one").ratio.update(0.8)
    old.shade.hours[8].update(0.5)
    old.day_error.update(0.3)
    model = SolarModel()
    model.load({**json.loads(json.dumps(old.dump())), **damage})
    assert model.day_error.value == 0.3
    kept = {name: skill.ratio.value for name, skill in model.skills.items()}
    assert kept == ({} if "skills" in damage else {"one": 0.8})
    assert model.shade.hours[8].value == (None if "shade" in damage else 0.5)
