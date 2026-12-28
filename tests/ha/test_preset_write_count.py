# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How often a preset writes to each entity when one order lasts a whole day."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.planner import SELF_USE

from .test_inverters import CASES, ORDER, Wires

# An order that lasts is sent again every 10 minutes: 24 x 6 = 144 times a day.
RENEWALS = 144


@pytest.fixture
def home(hass: HomeAssistant) -> Wires:
    """Entities that write down what they are told."""
    return Wires(hass)


def show(home: Wires) -> None:
    """The inverter is read again and shows what it was told."""
    for entity_id, value in home.heard:
        before = home.hass.states.get(entity_id)
        if before is not None:
            home.hass.states.async_set(entity_id, f"{value}", before.attributes)


def may_repeat(home: Wires, target: str) -> bool:
    """A power, a time, a button and an action are part of an order that can run out.

    A switch, an option and a battery level stay until somebody changes them.
    """
    state = home.hass.states.get(target)
    if state is None:
        return True  # an action of the integration, not an entity
    if target.partition(".")[0] in ("select", "input_select", "switch"):
        return False
    return state.attributes.get("unit_of_measurement") != "%"


@pytest.mark.parametrize(
    ("key", "mode"), [case for case in CASES if case[1] != SELF_USE]
)
async def test_hardware_i10_writes_of_an_order_that_lasts_all_day(
    home: Wires, key: str, mode: str
) -> None:
    """A lasting setting is written once a day, and a power once for each renewal."""
    inverter = home.build(key)
    count: Counter[str] = Counter()
    for _ in range(RENEWALS):
        home.heard.clear()
        await inverter.send(replace(ORDER, mode=mode))
        count.update(target for target, _ in home.heard)
        show(home)
    expected: dict[str, Any] = {
        target: RENEWALS if may_repeat(home, target) else 1 for target in count
    }
    assert count
    assert dict(count) == expected
