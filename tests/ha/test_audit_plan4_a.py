# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery goal while the battery level is not known."""

from __future__ import annotations

import pytest

from .common import House, at

PANEL = "sensor.test_panel_level"


@pytest.mark.parametrize(
    ("level", "text", "known"),
    [
        ("unavailable", "Not planned yet: 80% by 17:00", False),
        ("unknown", "Not planned yet: 80% by 17:00", False),
        pytest.param("70", "On track: 80% by 17:00", True, id="control-known"),
    ],
)
async def test_cardsplan_01_no_goal_is_promised_from_an_unknown_level(
    house: House, level: str, text: str, known: bool
) -> None:
    """Without a battery level HECS does not say whether a goal will be met."""
    house.freezer.move_to(at("2026-06-10T09:00:10"))
    house.pv = 3.0
    house.hass.states.async_set(
        PANEL, level, {"unit_of_measurement": "%", "device_class": "battery"}
    )
    await house.start({"battery_soc": PANEL})
    await house.call(
        "number.set_value", house.entity("number", "battery_goal"), value=80
    )
    await house.tick(4)
    assert (house.hub.data.meters.soc is not None) is known
    assert house.hub.data.plan.slots  # there is a plan, if only from a guessed level
    assert house.state("sensor", "battery_goal_status") == text
    planned = house.attributes("sensor", "battery_goal_status")["planned_level"]
    assert (planned is not None) is known
