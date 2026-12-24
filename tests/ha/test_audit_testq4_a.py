# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Watch only and "nothing was written", checked in every way HECS can write."""

from __future__ import annotations

from typing import Any

from custom_components.hecs.core.planner import CHARGE

from .common import CHARGING, MODE, NORMAL, House, at


def mode_action(option: str) -> list[dict[str, Any]]:
    """The owner's own action that sets the inverter to a mode."""
    return [
        {
            "action": "input_select.select_option",
            "target": {"entity_id": MODE},
            "data": {"option": option},
        }
    ]


async def test_tests_04_watch_only_runs_none_of_the_owners_actions(
    house: House,
) -> None:
    """Watch only never runs the owner's own inverter actions, whatever the plan."""
    house.freezer.move_to(at("2026-06-10T05:00"))
    house.soc, house.load = 15, 2.0
    await house.add_inverter()
    actions = {"self_use": mode_action(NORMAL), "charge": mode_action(CHARGING)}
    options = {"inverter": "custom", "inverter_actions": actions, "has_solar": False}
    await house.start({**options, "watch_only": True})
    await house.minutes(30)
    assert house.hub.data.action == CHARGE, "nothing to hold back proves nothing"
    assert house.sent() == []
    assert house.mode == NORMAL
