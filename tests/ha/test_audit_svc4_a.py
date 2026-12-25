# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS says when it cannot tell how full several batteries are together."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.link import Reading
from custom_components.hecs.links import Links

from .test_links import SAVED, Pretend

ASKS_SIZE = "type the size of all your batteries together"


async def _three(typed: float | None, *levels: float | None) -> Links:
    """Read a 10 kWh battery, and two that do not say how big they are."""
    options: dict[str, Any] = {
        "links": [
            {**SAVED, "model": "Test hall"},
            {**SAVED, "model": "Test shed", "host": "10.0.0.21", "capacity": None},
            {**SAVED, "model": "Test garage", "host": "10.0.0.22", "capacity": None},
        ]
    }
    if typed is not None:
        options["capacity"] = typed
    house = Links(options)
    house.links = [Pretend(Reading(battery=0.0, soc=level)) for level in levels]
    assert await house.async_read() is not None
    return house


@pytest.mark.parametrize(
    ("levels", "silent"),
    [
        pytest.param((100.0, 40.0, None), "Test garage", id="the-last"),
        pytest.param((100.0, None, 40.0), "Test shed", id="the-second"),
    ],
)
async def test_lead_177_with_a_typed_size_the_missing_level_is_named(
    levels: tuple[float | None, ...], silent: str
) -> None:
    """The message names the battery without a level, and asks for no size again."""
    house = await _three(30.0, *levels)
    assert house.reading is not None
    assert house.reading.soc is None  # that battery can be 1 kWh or 19 kWh
    assert ASKS_SIZE not in house.problem
    assert "battery level" in house.problem
    named = [n for n in ("Test hall", "Test shed", "Test garage") if n in house.problem]
    assert named == [silent]


@pytest.mark.parametrize("typed", [None, 10.0], ids=["not typed", "too small"])
async def test_lead_177_without_a_size_for_them_the_size_is_asked_first(
    typed: float | None,
) -> None:
    """Control: with no size left for the two batteries, the size is what is missing."""
    house = await _three(typed, 100.0, 40.0, None)
    assert house.reading is not None
    assert house.reading.soc is None
    assert ASKS_SIZE in house.problem


async def test_lead_177_the_message_goes_when_the_level_is_there() -> None:
    """Control: 10 kWh at 100 % and 20 kWh at 40 % are (10 + 8) / 30 = 60 % full."""
    house = await _three(30.0, 100.0, 40.0, 40.0)
    assert house.reading is not None
    assert house.reading.soc == pytest.approx(60.0)
    assert house.problem == ""
