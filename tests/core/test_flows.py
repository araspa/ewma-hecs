# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who feeds whom, and when HECS calls itself ready."""

from __future__ import annotations

import random

import pytest

from custom_components.hecs.core.flows import Flows, split
from custom_components.hecs.core.health import (
    IN_CONTROL,
    LEARN_DAYS,
    LEARNING,
    READY,
    WATCH_DAYS,
    days_to_go,
    stage,
)


def total(flows: Flows) -> float:
    return sum(vars(flows).values())


def test_a_sunny_noon_feeds_house_battery_and_grid() -> None:
    flows = split(pv=6, load=1, grid_in=0, grid_out=2, batt_in=3, batt_out=0)
    assert flows == Flows(solar_house=1, solar_battery=3, solar_grid=2)


def test_an_evening_on_the_battery() -> None:
    flows = split(pv=0, load=2, grid_in=0.5, grid_out=0, batt_in=0, batt_out=1.5)
    assert flows == Flows(battery_house=1.5, grid_house=0.5)


def test_charging_from_the_grid_at_night() -> None:
    flows = split(pv=0, load=0.5, grid_in=5.5, grid_out=0, batt_in=5, batt_out=0)
    assert flows == Flows(grid_house=0.5, grid_battery=5)


def test_selling_from_the_battery() -> None:
    flows = split(pv=0, load=1, grid_in=0, grid_out=4, batt_in=0, batt_out=5)
    assert flows == Flows(battery_house=1, battery_grid=4)


def test_a_house_with_no_panels_and_no_battery() -> None:
    flows = split(
        pv=None, load=1.2, grid_in=1.2, grid_out=0, batt_in=None, batt_out=None
    )
    assert flows == Flows(grid_house=1.2)


def test_a_battery_without_panels() -> None:
    flows = split(pv=None, load=1, grid_in=4, grid_out=0, batt_in=3, batt_out=0)
    assert flows == Flows(grid_house=1, grid_battery=3)


@pytest.mark.parametrize("missing", ["load", "grid_in", "grid_out"])
def test_no_reading_is_not_a_zero(missing: str) -> None:
    readings: dict[str, float | None] = {
        "pv": 1,
        "load": 1,
        "grid_in": 0,
        "grid_out": 0,
        "batt_in": 0,
        "batt_out": 0,
    }
    readings[missing] = None
    assert split(**readings) is None


def test_every_kilowatt_is_counted_once() -> None:
    """Whatever the meters say, each flow stays inside the meter it came from."""
    rng = random.Random(7)
    for _ in range(2000):
        pv, use = rng.uniform(0, 10), rng.uniform(0, 8)
        battery = rng.uniform(-5, 5)  # + is filling
        grid = use + battery - pv  # + is buying
        flows = split(
            pv=pv,
            load=use,
            grid_in=max(grid, 0),
            grid_out=max(-grid, 0),
            batt_in=max(battery, 0),
            batt_out=max(-battery, 0),
        )
        assert flows is not None
        assert min(vars(flows).values()) >= 0
        assert (
            flows.solar_house + flows.solar_battery + flows.solar_grid
            == pytest.approx(pv)
        )
        assert (
            flows.solar_house + flows.battery_house + flows.grid_house
            == pytest.approx(use)
        )
        assert flows.grid_house + flows.grid_battery == pytest.approx(max(grid, 0))
        assert flows.solar_grid + flows.battery_grid == pytest.approx(max(-grid, 0))
        assert flows.solar_battery + flows.grid_battery == pytest.approx(
            max(battery, 0)
        )
        assert flows.battery_house + flows.battery_grid == pytest.approx(
            max(-battery, 0)
        )


def test_meters_that_disagree_never_give_a_negative_flow() -> None:
    rng = random.Random(11)
    for _ in range(2000):
        values = [rng.choice([None, rng.uniform(-1, 9)]) for _ in range(6)]
        flows = split(
            pv=values[0],
            load=values[1],
            grid_in=values[2],
            grid_out=values[3],
            batt_in=values[4],
            batt_out=values[5],
        )
        if flows is not None:
            assert min(vars(flows).values()) >= 0


# ------------------------------------------------------------- learning mode


def test_a_new_house_is_learning() -> None:
    assert (
        stage(control=False, days_learned=0, days_watched=0, healthy=True) == LEARNING
    )
    assert days_to_go(0, 0) == LEARN_DAYS


def test_history_alone_is_not_enough() -> None:
    """Sixty days from the recorder teach the house, but HECS has shown nothing yet."""
    assert (
        stage(control=False, days_learned=60, days_watched=0.2, healthy=True)
        == LEARNING
    )
    assert days_to_go(60, 0.2) == WATCH_DAYS


def test_ready_after_a_week_it_knows_and_days_it_watched() -> None:
    known = {"days_learned": LEARN_DAYS, "days_watched": float(WATCH_DAYS)}
    assert stage(control=False, healthy=True, **known) == READY
    assert days_to_go(**known) == 0


def test_a_problem_keeps_it_learning() -> None:
    assert (
        stage(control=False, days_learned=30, days_watched=30, healthy=False)
        == LEARNING
    )


def test_control_is_the_owners_choice_on_any_day() -> None:
    assert (
        stage(control=True, days_learned=0, days_watched=0, healthy=False) == IN_CONTROL
    )


def test_days_to_go_counts_whole_days() -> None:
    assert days_to_go(5, 10) == 2
    assert days_to_go(60, 2.4) == 1
    assert days_to_go(60, 3.0) == 0


def test_no_flow_is_ever_below_zero() -> None:
    """A meter that says minus nothing must not show as -0.00 kW on the card."""
    got = split(
        pv=4.96, load=4.9, grid_in=-0.0, grid_out=-0.0, batt_in=0.06, batt_out=-0.0
    )
    assert got is not None
    assert all(str(v)[0] != "-" for v in vars(got).values())
