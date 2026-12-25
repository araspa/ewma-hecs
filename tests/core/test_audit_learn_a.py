# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit of what HECS learned: sun advice, room scores, the test run, solar storage."""

from __future__ import annotations

import json

import pytest

from custom_components.hecs.core.solar import SolarModel

# ------------------------------------------------------------- solar storage


@pytest.mark.parametrize(
    "damage",
    [
        {"skills": [1]},
        {"skills": "x"},
        {"skills": 5},
        {"shade": 5},
        {"shade": True},
        {"shade": {"1": 2}},
        {"skills": [1], "shade": 5},
    ],
)
def test_gaplearn_04_a_damaged_solar_part_is_empty(damage) -> None:
    """A saved part with the wrong shape is empty, and the other parts still load."""
    old = SolarModel()
    old.skill("one").ratio.update(0.8)
    old.shade.hours[8].update(0.5)
    old.day_error.update(0.3)
    model = SolarModel()
    model.load({**json.loads(json.dumps(old.dump())), **damage})
    assert model.day_error.value == 0.3
    kept = {name: skill.ratio.value for name, skill in model.skills.items()}
    assert kept == ({} if "skills" in damage else {"one": 0.8})
    assert model.shade.hours[8].value == (None if "shade" in damage else 0.5)
