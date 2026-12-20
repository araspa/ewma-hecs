# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who is feeding whom right now.

Meters say how much the sun makes, how much the house uses and what crosses the grid
and the battery. They do not say which power went where. This shares it out the way
an inverter does: the sun feeds the house first, then the battery, then the grid. The
battery feeds the house before it sells. The grid covers what is left.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Flows:
    """Seven flows in kW. None of them is ever negative."""

    solar_house: float = 0.0
    solar_battery: float = 0.0
    solar_grid: float = 0.0
    grid_house: float = 0.0
    grid_battery: float = 0.0
    battery_house: float = 0.0
    battery_grid: float = 0.0


def split(
    *,
    pv: float | None,
    load: float | None,
    grid_in: float | None,
    grid_out: float | None,
    batt_in: float | None,
    batt_out: float | None,
) -> Flows | None:
    """Share the readings out. None when the house or the grid did not answer.

    A house without panels or without a battery passes None or 0 for those.
    """
    if load is None or grid_in is None or grid_out is None:
        return None
    # 0.0 goes first: max(-0.0, 0.0) is -0.0, and a card would show that as -0.00 kW.
    sun, use = max(0.0, pv or 0.0), max(0.0, load)
    buying, selling = max(0.0, grid_in), max(0.0, grid_out)
    filling, emptying = max(0.0, batt_in or 0.0), max(0.0, batt_out or 0.0)

    solar_house = min(sun, use)
    solar_battery = max(0.0, min(sun - solar_house, filling))
    solar_grid = max(0.0, min(sun - solar_house - solar_battery, selling))
    battery_house = max(0.0, min(emptying, use - solar_house))
    battery_grid = max(0.0, min(emptying - battery_house, selling - solar_grid))
    grid_house = max(0.0, min(buying, use - solar_house - battery_house))
    grid_battery = max(0.0, min(filling - solar_battery, buying - grid_house))
    return Flows(
        solar_house=solar_house,
        solar_battery=solar_battery,
        solar_grid=solar_grid,
        grid_house=grid_house,
        grid_battery=grid_battery,
        battery_house=battery_house,
        battery_grid=battery_grid,
    )
