# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit batch ai4_a: what the AI is told about a car that HECS only watches."""

from __future__ import annotations

import pytest

from custom_components.hecs.core.hindsight import Hindsight
from custom_components.hecs.second_opinion import build_review

from .common import FLAT, House, at, part
from .test_cars import CAR, Charger

DAY = "2026-06-10"
WATCHED = {"switch": "", "current": ""}
NO_READINGS = {"tracker": "", "power": "", "plugged": "", "soc": ""}
OTHER = {**WATCHED, **NO_READINGS, "name": "Other car"}


@pytest.fixture
async def charger(house: House) -> Charger:
    """A charger in the house."""
    result = Charger(house)
    await result.add()
    return result


@pytest.mark.parametrize(
    ("cars", "said"),
    [
        # By hand: 1 kWh of house and 32 A x 230 V = 7.36 kWh of car, 8.36 together.
        # HECS keeps no share for this car, so it may not give one.
        pytest.param(
            [WATCHED],
            "house and any watched car together 8.4, other cars 0.0",
            id="watched",
        ),
        # Controls: a car HECS can switch has a share of its own, and keeps it in a
        # home that also has a watched car. A home without a car reads as before.
        pytest.param([{}], "house 1.0, car 7.4", id="switched"),
        pytest.param(
            [{}, OTHER],
            "house and any watched car together 1.0, other cars 7.4",
            id="both",
        ),
        pytest.param([], "house 1.0, car 0.0", id="no_car"),
    ],
)
async def test_lead_149_the_day_review_does_not_say_a_watched_car_used_nothing(
    house: House, charger: Charger, cars: list[dict[str, str]], said: str
) -> None:
    """A watched car is house use to HECS, so the AI is told it is in that figure."""
    house.load = 1.0
    charger.plugged = bool(cars)
    charger.stuck_on = True  # started at the car, not by HECS
    house.freezer.move_to(at("2026-06-10T10:59:40"))
    parts = [
        part("car", f"car{n}", data.get("name", "Test car"), {**CAR, **data})
        for n, data in enumerate(cars)
    ]
    await house.start({"plan": FLAT}, parts)
    await house.minutes(62)
    hub = house.hub
    hub.hindsight = [Hindsight(DAY, 4.2, 3.0, 5.0, 0.4, 0.2)]
    hub.review = {"day": DAY}
    text = build_review(hub)
    assert text is not None
    (hour,) = [line for line in text.splitlines() if line.startswith("11: sun")]
    assert f", {said}, bought" in hour
    assert "Other car" not in text  # no name goes out
    assert house.written() == []
