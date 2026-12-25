# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Loads and cars: half a start, a shared switch, a watched car, an empty house."""

from __future__ import annotations

from typing import Any

import pytest


from .common import FLAT, House, at
from .test_audit_ev_b import Wallbox
from .test_loads import add_pump, pump


@pytest.fixture
async def box(house: House) -> Wallbox:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Wallbox(house)
    house.soc = 100
    await charger.add()
    return charger


# ----------------------------------------------------------------------- lead-69


@pytest.mark.parametrize(
    ("hours", "household", "text"),
    [
        ({}, "away", "Not needed while the house is empty"),
        # Control: at noon these hours really are over, and somebody is at home.
        ({"from": "22:00", "to": "06:00"}, "normal", "Outside its allowed hours"),
    ],
    ids=["away", "hours_control"],
)
async def test_lead_69_hot_water_says_the_house_is_empty(
    house: House, sky: Any, hours: dict[str, str], household: str, text: str
) -> None:
    """In Away the status does not blame allowed hours that nobody set."""
    await add_pump(house)
    house.freezer.move_to(at("2026-06-10T12:00:10"))
    house.pv, house.soc = 6.0, 100
    await house.start({"plan": FLAT}, [pump(kind="hot_water", **hours)])
    await house.control()
    await house.call(
        "select.select_option", house.entity("select", "household"), option=household
    )
    await house.minutes(5)
    assert house.state("sensor", "pump_load_status") == text
    assert house.sent() == []
