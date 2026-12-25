# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit batch cards6_a: the energy of switched loads in the AI's day review."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.core.hindsight import Hindsight
from custom_components.hecs.second_opinion import build_review

from .common import FLAT, House, at, part

DAY = "2026-06-10"
PUMP = "input_boolean.test_pump"
COOLER = "input_boolean.test_cooler"
POOL = {"name": "Test pump", "kind": "pool", "entity": PUMP, "kw": 2.0}
COOL = {"name": "Test cooler", "kind": "ac", "entity": COOLER, "kw": 1.0}


async def begin(house: House, *loads: dict[str, Any]) -> None:
    """Start in Watch only just before 11:00, with loads switched on by hand."""
    for load in loads:
        house.hass.states.async_set(load["entity"], "on")
    house.freezer.move_to(at("2026-06-10T10:59"))
    parts = [part("load", f"load{n}", x["name"], x) for n, x in enumerate(loads)]
    await house.start({"plan": FLAT}, parts)


def reviewed(house: House) -> str:
    """What the AI is told about the day."""
    hub = house.hub
    hub.hindsight = [Hindsight(DAY, 4.2, 3.0, 5.0, 0.4, 0.2)]
    hub.review = {"day": DAY}
    text = build_review(hub)
    assert text is not None
    return text


@pytest.mark.parametrize(
    ("loads", "use", "said"),
    [
        # By hand: 1 kW of house and a 2 kW pump for one hour, 3 kWh from the grid.
        pytest.param(
            [POOL], 3.0, "house 1.0, car 0.0, loads HECS can switch 2.0", id="pump"
        ),
        # HECS counts air conditioning as house use: 1 kWh of house and 1 kWh of it.
        pytest.param(
            [POOL, COOL],
            4.0,
            "house 2.0, car 0.0, loads HECS can switch 2.0",
            id="pump_and_cooler",
        ),
        # Control: without such a load the hour reads as before.
        pytest.param([COOL], 3.0, "house 3.0, car 0.0", id="cooler"),
    ],
)
async def test_lead_184_the_day_review_names_the_energy_of_switched_loads(
    house: House, loads: list[dict[str, Any]], use: float, said: str
) -> None:
    """The uses the AI is told of add up to the energy that was there to use."""
    house.battery, house.load = 0.0, use
    await begin(house, *loads)
    await house.tick(32, seconds=120)
    text = reviewed(house)
    (line,) = [x for x in text.splitlines() if x.startswith("11: sun")]
    assert line == f"11: sun 0.0, {said}, bought {use:.1f}, sold 0.0, battery 50%"
    # The AI is also told where the energy of the cooler is.
    note = "House use holds air conditioning and any load HECS only watches."
    assert (note in text) == (POOL in loads)
    assert "Test " not in text  # no name goes out
    assert house.written() == []


async def test_lead_184_an_hour_with_sun_and_battery_adds_up_too(house: House) -> None:
    """Sun and battery feed the same uses, and a load at rest used 0.0.

    By hand, 11:00: 4 kWh of sun, 2 of it into the battery, leave 2 for 1 kWh of
    house and 2 kWh of pump, so 1 kWh was bought. 12:00: the pump is off and the
    battery gives 1 kWh for the house, so nothing was bought.
    """
    house.pv, house.battery, house.load = 4.0, 2.0, 3.0
    await begin(house, POOL)
    await house.tick(30, seconds=120)
    house.hass.states.async_set(PUMP, "off")
    house.pv, house.battery, house.load = 0.0, -1.0, 1.0
    await house.tick(32, seconds=120)
    lines = reviewed(house).splitlines()
    first, second = (x for x in lines if x.startswith(("11: sun", "12: sun")))
    said = "house 1.0, car 0.0, loads HECS can switch"
    assert first.startswith(f"11: sun 4.0, {said} 2.0, bought 1.0, sold 0.0")
    assert second.startswith(f"12: sun 0.0, {said} 0.0, bought 0.0, sold 0.0")
    assert house.written() == []
