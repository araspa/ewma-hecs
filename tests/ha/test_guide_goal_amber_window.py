# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the guide says about a battery goal while Amber's demand window is unknown."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.hecs.coordinator import DEMAND_UNKNOWN

from .common import CHARGING, NORMAL, House
from .test_amber_demand_window_silent import modes
from .test_amber_silent_battery import silent_sensor
from .test_prices import DEMAND

DOCS = Path(__file__).parents[2] / "docs"


def _flat(name: str, start: str, end: str) -> str:
    """One part of a guide, with single spaces."""
    text = (DOCS / name).read_text(encoding="utf-8")
    return " ".join(text.split(start)[1].split(end)[0].split())


async def test_a_battery_goal_buys_nothing_and_the_guide_says_so(
    hass: HomeAssistant, house: House, sky: Any
) -> None:
    """HECS does not buy for a goal while the window is unknown, and says that."""
    await silent_sensor(hass, house, sky, "off")
    assert modes(house) == [CHARGING, NORMAL]
    await house.call(
        "number.set_value", house.entity("number", "battery_goal"), value=80
    )
    await house.minutes(5)
    # The house is at 40 %, below the 80 % asked for. No charge starts.
    assert modes(house) == [CHARGING, NORMAL]
    assert house.state("sensor", "why") == DEMAND_UNKNOWN
    # Control: with an answer the charge goes on.
    hass.states.async_set(DEMAND, "off")
    await house.minutes(2)
    assert modes(house) == [CHARGING, NORMAL, CHARGING]

    guide = _flat("power-plans.md", "- If the demand window sensor stops", "\n- ")
    goes_on = next(part for part in guide.split(". ") if part.endswith(" go on"))
    assert "storm watch" in goes_on
    assert "goal" not in goes_on
    assert "does not buy for it until the sensor answers" in guide
    help_text = _flat(
        "troubleshooting.md", "### ... does not say whether the demand window", "\n### "
    )
    assert "does not buy" in help_text
