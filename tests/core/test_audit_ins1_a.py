# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: what a watched car bought is counted once, and at what it paid."""

from __future__ import annotations

from dataclasses import replace

import pytest

from .test_audit_base3_b import charge, week
from .test_insights import find, history, yearly

# The prices of these tests: 0.15 from 00:00 to 06:00, 0.50 from 15:00 to 21:00,
# 0.30 in the other hours.

# ---------------------------------------- lead-263: a watched and a controlled car


def test_lead_263_one_shared_hour_keeps_the_whole_evening() -> None:
    """A controlled car in one hour does not hide what the watched car paid."""
    # The watched car takes 3 kW from 18:00 to 24:00. The other one takes 2 kWh at 23:00.
    hours = {hour: {"grid_in": 3, "load": 3} for hour in range(18, 23)}
    hours[23] = {"ev": 2, "grid_in": 5, "load": 5}
    # 9 kWh at 0.50 and 9 kWh at 0.30 is 7.20.
    found = find(history(7, hours), charges=week(18, 24, 18, 7.20))
    # Watched: 7.20 - 18 x 0.15 = 4.50. The other: 2 x 0.15 = 0.30.
    assert found["car_on_dear_power"].yearly == yearly(4.80)
    assert "peak_share" not in found  # the house itself bought nothing


@pytest.mark.parametrize("other", [2, 7, 11])
def test_lead_263_two_cars_in_one_hour_are_both_car_charging(other: int) -> None:
    """Both cars count as cars, also when the controlled one takes as much or more."""
    # In the hour: 7 kWh for the watched car, `other` for ours, 1 for the house.
    bought = 7 + other + 1
    rows = history(7, {18: {"ev": other, "grid_in": bought, "load": bought}})
    found = find(rows, charges=week(18, 19, 7, 3.50))
    assert found["car_on_dear_power"].yearly == yearly((7 + other) * 0.35)
    assert found["peak_share"].yearly == yearly(1 * 0.35)


def test_lead_263_control_bought_power_counts_for_one_car_only() -> None:
    """Two cars on sun and bought power cannot buy more than the house did."""
    # At 11:00 both cars take 7 kWh: 5 bought at 0.30 and 9 of sun. Each car's own
    # record can claim the same 5 kWh, because each is reckoned on its own.
    rows = history(7, {11: {"ev": 7, "grid_in": 5, "pv": 9, "load": 14}})
    charges = [replace(one, sun_kwh=2, grid_kwh=5) for one in week(11, 12, 7, 1.50)]
    found = find(rows, charges=charges)
    # 5 kWh x (0.30 - 0.15) = 0.75 a day.
    assert found["car_on_dear_power"].yearly == yearly(0.75)


def test_lead_263_bought_power_counts_for_the_car_or_the_load_only() -> None:
    """A watched car and a controlled load cannot buy more than the house did."""
    # At 11:00 the car takes 7 kWh and the load 3: 5 bought at 0.30 and 5 of sun.
    rows = history(7, {11: {"flex": 3, "grid_in": 5, "pv": 5, "load": 10}})
    charges = [replace(one, sun_kwh=2, grid_kwh=5) for one in week(11, 12, 7, 1.50)]
    found = find(rows, charges=charges)
    # 3 kWh for the load and the other 2 for the car, each 0.15 above the cheapest.
    assert found["flex_on_dear_power"].yearly == yearly(0.45)
    assert found["car_on_dear_power"].yearly == yearly(0.30)


@pytest.mark.parametrize(
    "ev",
    [
        pytest.param(7.0, id="alone"),
        pytest.param(6.9, id="measured-a-little-less"),
        pytest.param(9.0, id="with-another-car"),
    ],
)
def test_lead_263_control_hours_that_hold_the_car_count_once(ev: float) -> None:
    """In hours of 2.1.10 the watched car is in the rows, also over a long night."""
    # The house takes 0.8 kWh in every hour. Over the nine hours of the charge that
    # is 7.2 kWh, as much as the car took. The car charged from 18:00 to 19:00.
    hours = {hour: {"grid_in": 0.8, "load": 0.8} for hour in range(24)}
    hours[18] = {"ev": ev, "grid_in": ev + 0.8, "load": ev + 0.8}
    rows = history(8, hours)
    charges = [charge(day, 18, 27, 7, 3.50) for day in range(6, -1, -1)]
    alone = find(rows)
    assert alone["car_on_dear_power"].yearly == yearly(ev * 0.35)
    assert find(rows, charges=charges) == alone


def test_lead_263_control_an_hour_that_nobody_measured_proves_nothing() -> None:
    """Too little car in the rows says nothing when a part of the charge is missing."""
    rows = history(7, {20: {"ev": 3, "grid_in": 5, "load": 5}})
    # On the last day 3 of the 14 kWh were bought at 20:00, the rest after the rows.
    assert find(rows, charges=[charge(6, 20, 26, 14, 3.30)]) == find(rows)


def test_lead_263_control_the_same_evening_with_only_the_watched_car() -> None:
    """Without the other car the same charge is counted in full."""
    hours = {hour: {"grid_in": 3, "load": 3} for hour in range(18, 24)}
    found = find(history(7, hours), charges=week(18, 24, 18, 7.20))
    assert found["car_on_dear_power"].yearly == yearly(4.50)
    assert "peak_share" not in found
