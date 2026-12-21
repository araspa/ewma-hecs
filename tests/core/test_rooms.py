# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Prospective room forecasts and measured comfort."""

from __future__ import annotations

import json
from math import exp, inf, nan, pi, sin

import pytest

from custom_components.hecs.core.rooms import RoomModels
from custom_components.hecs.core.thermal import Thermal


def learned():
    rooms = RoomModels("one")
    rooms.load({"one": {"model": Thermal(k=0.1, g=0.0, n=48).dump()}})
    return rooms


def tick(rooms, t, value=20, **options):
    args = {"mode": "off", "weather": (30, 0), "t_out": 30, "low": 18, "high": 25}
    rooms.update(t, {"one": value}, **{**args, **options})
    return rooms.report()["one"]


def test_room_predictions_are_independent_and_beat_persistence_on_a_known_house():
    rooms = RoomModels(["one", "two", "two"])
    assert rooms.ids == ("one", "two")
    temps = {"one": 21, "two": 21}
    for n in range(7 * 48 * 6 + 1):
        clock = (n // 6) % 48 / 2
        outside = 18 + 10 * sin((clock - 8) * pi / 12)
        sun = max(0, sin((clock - 6) * pi / 12))
        rooms.update(n * 300, temps, mode="off", weather=(outside, sun), t_out=outside)
        for key, k, g in (("one", 0.08, 0.9), ("two", 0.03, 0.1)):
            equilibrium = outside + g * sun / k
            temps[key] = equilibrium + (temps[key] - equilibrium) * exp(-k / 12)
    for room in rooms.report().values():
        assert room["samples"] == 336
        assert room["ready"]
        assert room["scored"] == 336 - 48
        assert room["source"] == "model"
        assert room["mae"] < room["persistence_mae"] / 2
        assert room["skill_pct"] > 50
    assert rooms.dump()["one"]["model"]["k"] > rooms.dump()["two"]["model"]["k"]


def test_freeze_at_issue_and_score_against_the_same_interpolated_endpoint():
    rooms = learned()
    initial = tick(rooms, 0)
    predicted = 30 - 10 * exp(-0.05)
    assert initial["forecast"] == pytest.approx(predicted)
    assert initial["due"] == 1800
    for t in range(250, 1800, 250):
        row = tick(rooms, t, 20 + t / 1800, t_out=0)
        assert row["forecast"] == initial["forecast"]
    scored = tick(rooms, 2000, 20 + 2000 / 1800)
    assert scored["scored"] == 1
    assert scored["mae"] == pytest.approx(21 - predicted)
    assert scored["persistence_mae"] == pytest.approx(1)
    assert scored["due"] == 3800
    assert tick(rooms, 2000)["scored"] == 1


def test_bad_predictions_revert_to_persistence_and_keep_scoring():
    rooms = learned()
    for t in range(0, 9 * 1800 + 1, 300):
        row = tick(rooms, t)
    assert row["scored"] == 9
    assert row["source"] == "persistence"
    assert row["forecast"] == 20
    assert row["mae"] > 0
    assert row["persistence_mae"] == 0
    assert row["skill_pct"] is None


@pytest.mark.parametrize("mode", ["heat", "cool", "mixed", None])
def test_only_uninterrupted_off_intervals_can_train_or_score(mode):
    rooms = learned()
    for t in range(0, 1801, 300):
        row = tick(rooms, t, mode=mode if t == 900 else "off")
        if t == 900:
            assert row["forecast"] is None
    assert row["samples"] == 48
    assert row["scored"] == 0
    assert row["observed_hours"] == pytest.approx(0.5)


def test_exposure_interpolates_both_band_crossings_and_resets_on_change():
    rooms = RoomModels("one")
    tick(rooms, 0, 16)
    row = tick(rooms, 300, 28)
    assert row["cold_degree_hours"] == pytest.approx(2 * 2 / (2 * 12 * 12))
    assert row["hot_degree_hours"] == pytest.approx(3 * 3 / (2 * 12 * 12))
    assert tick(rooms, 600, 28, high=27)["observed_hours"] == 0
    assert tick(rooms, 900, 28, high=27)["hot_degree_hours"] == pytest.approx(1 / 12)
    tick(rooms, 1200, 28, high=nan)
    assert tick(rooms, 1500, 28, high=27)["observed_hours"] == pytest.approx(1 / 12)


def test_missing_readings_only_break_the_affected_series():
    rooms = RoomModels(["one", "two"])
    for t in range(0, 1801, 300):
        temps = {"one": 21, "two": None if t == 300 else 20}
        rooms.update(t, temps, mode="off", t_out=22, weather=(22, 0))
    assert rooms.report()["one"]["samples"] == 1
    assert rooms.report()["two"]["samples"] == 0
    assert rooms.report()["one"]["hot_degree_hours"] is None


@pytest.mark.parametrize("bad", [nan, inf, -inf, None])
def test_bad_weather_falls_back_and_bad_measurements_withhold(bad):
    rooms = learned()
    for t in range(0, 1801, 300):
        row = tick(rooms, t, weather=(30, bad))
    assert row["source"] == "persistence"
    assert row["samples"] == 48
    assert row["scored"] == 0
    assert tick(rooms, 2100, bad)["forecast"] is None
    json.dumps(rooms.report(), allow_nan=False)


def test_gaps_clock_reversal_and_reload_cannot_invent_observations():
    rooms = learned()
    tick(rooms, 0)
    assert tick(rooms, 1800)["scored"] == 0
    assert tick(rooms, 900)["due"] == 2700
    assert tick(rooms, nan)["forecast"] is None
    for t in range(3000, 4801, 300):
        row = tick(rooms, t, 26)
    assert row["scored"] == 1
    restored = RoomModels(["one", "new"])
    restored.load(json.loads(json.dumps(rooms.dump())))
    assert restored.report()["one"]["forecast"] is None
    after = tick(restored, 5100, 26)
    assert after["observed_hours"] == row["observed_hours"]
    assert after["mae"] == row["mae"]
    assert restored.report()["new"]["samples"] == 0
    restored.load(None)
    assert restored.report()["one"]["samples"] == 0


def test_bad_restore_cannot_poison_other_rooms():
    rooms = learned()
    data = rooms.dump()
    data["one"].update(scored=2, error=nan, baseline=1, hours=inf, hot=0, cold=0)
    data["one"]["model"]["p"][0] = -1
    rooms.load({**data, "unconfigured": {}})
    assert list(rooms.report()) == ["one"]
    row = tick(rooms, 0)
    assert not row["ready"]
    assert row["mae"] is None
    assert row["observed_hours"] == 0
    json.dumps(rooms.dump(), allow_nan=False)
