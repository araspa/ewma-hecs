# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""How full several batteries are when one gives no level, or was added later."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs.link import LinkError, Reading
from custom_components.hecs.links import Links

from .test_links import SAVED, Pretend

HALL = {**SAVED, "model": "Test hall"}  # 10 kWh
ASKS_SIZE = "type the size of all your batteries together"


def _house(others: list[dict[str, Any]], typed: float | None = None) -> Links:
    """The 10 kWh battery in the hall, and the others."""
    saved = [
        {**SAVED, "host": f"10.0.0.{21 + n}", **other} for n, other in enumerate(others)
    ]
    options: dict[str, Any] = {"links": [HALL, *saved]}
    if typed is not None:
        options["capacity"] = typed
    return Links(options)


async def _read(house: Links, *answers: Reading | Exception | float) -> Reading:
    """One round. A number is the level of a battery at rest."""
    house.links = []
    for answer in answers:
        link = Pretend()
        level = isinstance(answer, float)
        link.reading = Reading(battery=0.0, soc=answer) if level else answer
        house.links.append(link)
    reading = await house.async_read()
    assert reading is not None
    return reading


# ------------------------------------------------------- a battery without a level

# Only its power was read when it was connected. The second one was silent then, but it
# can be controlled, so it has a battery.
POWER_ONLY = {"model": "Test shed", "capacity": 20.0, "reads": ["pv", "battery"]}
SILENT_THEN = {"model": "Test shed", "capacity": 20.0, "reads": ["pv"]}


@pytest.mark.parametrize(
    "saved",
    [
        pytest.param({**POWER_ONLY, "modes": []}, id="read-only"),
        pytest.param(SILENT_THEN, id="can-be-controlled"),
    ],
)
async def test_lead_231_a_battery_that_never_gave_a_level_makes_it_unknown(
    saved: dict[str, Any],
) -> None:
    """The level of one battery is not the level of all, and the message says why."""
    house = _house([saved])
    # 10 kWh are full. The 20 kWh can be empty or full: 33 % or 100 % together.
    reading = await _read(house, 100.0, Reading(pv=1.0, battery=0.5))
    assert reading.soc is None
    assert "battery level from: Test shed." in house.problem
    # Control: once it gives one, (10 x 100 + 20 x 40) / 30 = 60 %.
    reading = await _read(house, 100.0, 40.0)
    assert reading.soc == pytest.approx(60.0)
    assert house.problem == ""


async def test_lead_231_the_same_when_that_battery_does_not_answer() -> None:
    """A battery that is away is not as full as the one that answers."""
    house = _house([{**POWER_ONLY, "modes": []}])
    reading = await _read(house, 100.0, LinkError("nobody there"))
    assert reading.soc is None
    assert house.problem == "Test shed did not answer: nobody there"


async def test_lead_231_a_missing_level_is_told_before_a_wide_gap() -> None:
    """Levels that come closer do not help while another battery gives none."""
    unsized = {"capacity": None}
    house = _house([{**POWER_ONLY, "modes": []}, unsized, unsized], typed=50.0)
    reading = await _read(house, 100.0, Reading(battery=0.0), 80.0, 20.0)
    assert reading.soc is None
    assert "battery level from: Test shed." in house.problem


async def test_lead_231_an_inverter_without_a_battery_is_no_battery() -> None:
    """Control: solar panels have no level, awake or asleep."""
    roof = {"model": "Test roof", "capacity": None, "reads": ["pv"], "modes": []}
    house = _house([roof])
    reading = await _read(house, 100.0, Reading(pv=2.0))
    assert reading.soc == 100.0
    assert house.problem == ""
    reading = await _read(house, 100.0, LinkError("asleep"))
    assert reading.soc == 100.0


async def test_lead_231_one_battery_without_a_level_asks_for_nothing() -> None:
    """Control: with no other level to mix it with, there is nothing to explain."""
    house = Links({"links": [{**SAVED, **POWER_ONLY}]})
    reading = await _read(house, Reading(pv=1.0, battery=0.5))
    assert reading.soc is None
    assert house.problem == ""


# ----------------------------------------------- a battery that was added afterwards

# Connected when it had solar panels only.
ADDED = {"model": "Test shed", "capacity": None, "reads": ["pv"], "modes": []}


async def test_lead_231_the_typed_size_counts_for_a_battery_added_later() -> None:
    """The owner types the size of all, as asked, and the level is known."""
    house = _house([ADDED], typed=30.0)
    # 30 - 10 leaves 20 kWh for the new one: (10 x 100 + 20 x 40) / 30 = 60 %.
    reading = await _read(house, 100.0, 40.0)
    assert reading.soc == pytest.approx(60.0)
    assert house.problem == ""


async def test_lead_231_a_battery_added_later_shares_what_is_left() -> None:
    """Two without a size have the 20 kWh together, and not each of them."""
    silent = {"model": "Test garage", "capacity": None}
    house = _house([ADDED, silent], typed=30.0)
    # Whatever each one is: (10 x 100 + 20 x 40) / 30 = 60 %.
    reading = await _read(house, 100.0, 40.0, 40.0)
    assert reading.soc == pytest.approx(60.0)
    assert house.problem == ""
    # 80 and 20 % in unknown parts of 20 kWh: nobody can say.
    reading = await _read(house, 100.0, 80.0, 20.0)
    assert reading.soc is None
    assert "until they are closer" in house.problem


@pytest.mark.parametrize(
    "answer",
    [Reading(pv=1.0), LinkError("nobody there")],
    ids=["no-level", "no-answer"],
)
async def test_lead_231_a_battery_added_later_is_not_forgotten(
    answer: Reading | Exception,
) -> None:
    """Once it was seen, its silence makes level and power unknown, as with others."""
    house = _house([ADDED], typed=30.0)
    await _read(house, 100.0, 40.0)
    reading = await _read(house, Reading(battery=2.0, soc=100.0), answer)
    assert (reading.battery, reading.soc) == (None, None)
    reading = await _read(house, 100.0, 40.0)  # and back again
    assert (reading.battery, reading.soc) == (0.0, pytest.approx(60.0))


@pytest.mark.parametrize("typed", [None, 10.0], ids=["not typed", "too small"])
async def test_lead_231_without_the_size_of_all_it_is_still_asked(
    typed: float | None,
) -> None:
    """Control: with no size for the new battery the size is what is missing."""
    house = _house([ADDED], typed=typed)
    reading = await _read(house, 100.0, 40.0)
    assert reading.soc is None
    assert ASKS_SIZE in house.problem
