# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The race, the pretend house's numbers and the developer guide."""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOON = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)


def _load(monkeypatch: pytest.MonkeyPatch, name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _model(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    path = ROOT / "dev" / "custom_components" / "sim_house" / "model.py"
    return _load(monkeypatch, "sim_model_e", path)


def _race(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    # The tool puts its own two folders on the path; take them off afterwards.
    monkeypatch.setattr(sys, "path", list(sys.path))
    return _load(monkeypatch, "race_under_test", ROOT / "dev" / "race.py")


def _verdict(
    monkeypatch: pytest.MonkeyPatch, **everything: float
) -> tuple[ModuleType, int]:
    """The race's exit code when the third house came to the given month."""
    race = _race(monkeypatch)
    # Four weeks: 4 hours of pool a day is 112 hours.
    timers = {"cost": 100.0, "car": 260.0, "pool_hours": 112.0, "water": 170.0}
    scores = []
    for month in (timers, timers, {**timers, "cost": 50.0, **everything}):
        score = race.Score()
        for key, value in month.items():
            setattr(score, key, value)
        scores.append(score)

    class Pool:
        def __enter__(self) -> Pool:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def map(self, *_work: Any) -> list[Any]:
            return scores

    monkeypatch.setattr(race, "ProcessPoolExecutor", Pool)
    monkeypatch.setattr(sys, "argv", ["race.py"])
    return race, race.main()


@pytest.mark.parametrize(
    "left_undone",
    [
        {"car": 0.0, "pool_hours": 0.0},
        {"car": 0.0},
        {"pool_hours": 0.0},
        {"water": 0.0},
    ],
)
def test_gapdev_07_a_race_won_by_not_doing_the_work_fails(
    monkeypatch: pytest.MonkeyPatch, left_undone: dict[str, float]
) -> None:
    """A cheap month counts only when the car, pool and water got their share."""
    assert _verdict(monkeypatch, **left_undone)[1] == 1


def test_gapdev_07_a_race_that_did_the_work_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A car one day's driving short, and less hot water, is still the work done."""
    # One day of driving is 14% of 60 kWh, 9.3 kWh from the wall.
    assert _verdict(monkeypatch, car=250.7, pool_hours=112.0, water=130.0)[1] == 0


def test_gapdev_07_the_race_counts_the_hot_water(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An hour of a 2.4 kW heater is 2.4 kWh of hot water in the score."""
    race = _race(monkeypatch)
    one = race.Racer("x", battery=False, things=False)
    one.house.water = 2.4
    one.count(NOON, 1.0)
    assert one.score.water == pytest.approx(2.4)


def _hot_water_kwh(monkeypatch: pytest.MonkeyPatch, tank: float) -> float:
    house = _model(monkeypatch).House(-35.31, 149.12)
    house.tank = tank
    house.switches.hot_water = True
    used = 0.0
    for _ in range(60):
        house.step(NOON, 60)
        used += house.water / 60
    return used


def test_gapdev_09_a_hot_tank_takes_only_what_it_loses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tank that is already hot draws its 0.25 kW of losses, no more."""
    # One hour of 0.25 kW is 0.25 kWh.
    assert _hot_water_kwh(monkeypatch, 0.0) == pytest.approx(0.25)


def test_gapdev_09_a_cold_tank_heats_at_full_power(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A half cold tank (2.5 kWh) takes the full 2.4 kW for an hour."""
    assert _hot_water_kwh(monkeypatch, 0.5) == pytest.approx(2.4)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (8.0, 8.0),
        (20.1, 20.0),
        # A minute of 14 percent an hour is 0.2333 percent.
        (50.0, 50.0 - 14 / 60),
    ],
)
def test_gapdev_10_driving_never_charges_the_car(
    monkeypatch: pytest.MonkeyPatch, before: float, after: float
) -> None:
    """The noon drive takes energy from the car or leaves it, and never adds any."""
    model = _model(monkeypatch)
    house = model.House(-35.31, 149.12)
    house.car_soc = before
    model.habits(house, NOON, 60)
    assert house.car_soc == pytest.approx(after)


@pytest.mark.parametrize(
    ("soc", "mode", "kw"),
    [
        (100.0, "charge_from_grid", 0.0),
        (5.0, "discharge_to_grid", 0.0),
        (50.0, "charge_from_grid", 5.0),
        (50.0, "discharge_to_grid", -5.0),
    ],
)
def test_sim_15_the_first_sample_keeps_to_full_and_empty(
    monkeypatch: pytest.MonkeyPatch, soc: float, mode: str, kw: float
) -> None:
    """A full battery takes nothing and an empty one gives nothing, from the start."""
    house = _model(monkeypatch).House(-35.31, 149.12)
    house.soc = soc
    house.switches.mode = mode
    house.step(NOON, 0)
    assert house.battery == kw
    assert house.soc == soc


def test_cardsplan_02_the_guide_runs_the_plan_card_check() -> None:
    """The developer guide gives the command that checks the plan card."""
    guide = (ROOT / "dev" / "README.md").read_text(encoding="utf-8")
    assert (ROOT / "dev" / "overview_check.py").is_file()
    assert "python dev/overview_check.py --browser both" in guide
