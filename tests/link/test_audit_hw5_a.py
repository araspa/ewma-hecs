# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery that falls silent after its inverter was connected well."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from custom_components.hecs.link import Reading
from custom_components.hecs.links import Links

from . import brands
from .conftest import Start
from .fake import Fake, Map, wide
from .helpers import reading
from .test_audit_hw3_a import keep, set_up

Values = Callable[[Fake], Any]


def _inputs(unit: int = 1) -> Callable[[Fake], Map]:
    return lambda fake: fake.units[unit].input


def _holding(unit: int = 1) -> Callable[[Fake], Map]:
    return lambda fake: fake.units[unit].holding


# For each make: its registers, an empty battery at rest that still answers (0 % and
# 0 kW), what is gone as well once it is silent, and the reading of each. The sums come
# from the notes in brands.py. "gone" is what the first connect takes for no battery.
MAKES: dict[
    str, tuple[Callable[[], Fake], Callable[[Fake], Map], Values, Values, Reading, Any]
] = {
    "solax": (
        brands.solax,
        _inputs(),
        lambda m: m.put(0x16, 0).put(0x1C, 0),
        lambda m: m.put(0x14, 0),  # no volts
        reading(3.0, 0.5, 0.0, 0.0, 1.4),  # the house: 0.9 + 0.5
        reading(3.0, 0.5, None, None, 1.4),
    ),
    "huawei": (
        brands.huawei,
        _holding(),
        lambda m: m.put(37760, 0).put(37765, wide(0)).put(37000, 1),
        lambda m: m.put(37000, 0),  # offline
        reading(4.0, -1.2, 0.0, 0.0, 1.2),  # the house: 2.4 - 1.2
        reading(4.0, -1.2, None, None, 1.2),
    ),
    "sunspec": (
        brands.solaredge,
        _holding(),
        lambda m: m.put(0xE174, wide(0)).put(0xE184, wide(0)),
        lambda m: m.put(0xE142, [0] * 6),  # no size
        reading(2.5, -0.7, 0.0, 0.0, 1.7),  # the house: 2.4 - 0.7
        reading(None, -0.7, None, None, 1.7),  # solar needs the battery power
    ),
    "sungrow": (
        brands.sungrow,
        _inputs(),
        lambda m: m.put(13000, 0).put(13021, 0, 0),
        lambda m: m.put(5638, 0),  # no size
        reading(4.2, -1.0, 0.0, 0.0, 1.2),
        reading(4.2, -1.0, None, None, 1.2),
    ),
    "sigenergy": (
        brands.sigenergy,
        _inputs(247),
        lambda m: m.put(30014, 0).put(30037, wide(0)),
        lambda m: m.put(30083, wide(0)),  # no size
        reading(6.0, 0.4, 0.0, 0.0, 3.4),
        reading(6.0, 0.4, None, None, 3.4),
    ),
    "victron": (
        brands.victron,
        _holding(100),
        lambda m: m.put(841, 0, 0, 0),
        lambda m: m.put(840, 0),  # no volts
        reading(1.5, 0.2, 0.0, 0.0, 2.7),
        reading(1.5, 0.2, None, None, 2.7),
    ),
    "goodwe": (
        brands.goodwe,
        _holding(247),
        lambda m: m.put(35182, wide(0), 1).put(37007, 0),
        lambda m: m.put(35184, 0),  # no battery
        reading(2.2, -0.6, 0.0, 0.0, 1.6),  # the house: 2.2 - 0.6 - 0
        reading(2.2, -0.6, None, None, None),  # the house needs the battery power
    ),
}


@pytest.mark.parametrize("driver", MAKES)
async def test_lead_102_a_battery_that_falls_silent_is_unknown(
    start: Start, driver: str
) -> None:
    """A battery that is gone gives no level and no power, not 0 % and 0 kW."""
    build, table, empty, gone, _, expected = MAKES[driver]
    fake = await start(build())
    house = Links({"links": [await set_up(fake, driver)]})
    good = await house.async_read()
    wake = keep(fake)
    empty(table(fake))
    gone(table(fake))
    assert await house.async_read() == expected
    wake()
    assert await house.async_read() == good  # and it is back at once
    assert fake.orders == []
    await house.async_close()


@pytest.mark.parametrize("driver", MAKES)
async def test_lead_102_an_empty_battery_still_reads_zero(
    start: Start, driver: str
) -> None:
    """An empty battery at rest that answers is at 0 % and 0 kW. That is known."""
    build, table, empty, _, expected, _ = MAKES[driver]
    fake = await start(build())
    house = Links({"links": [await set_up(fake, driver)]})
    empty(table(fake))
    assert await house.async_read() == expected
    assert fake.orders == []
    await house.async_close()


async def test_lead_102_one_of_two_solax_batteries_is_not_both(start: Start) -> None:
    """The second battery of a SolaX does not stand in for a silent first one."""
    fake = await start(brands.solax("H35A00TEST0001"))
    values = fake.units[1].input.put(0x12D, 50, 57)  # the second one, and both
    house = Links({"links": [await set_up(fake, "solax")]})
    now = await house.async_read()
    assert now is not None
    assert (now.battery, now.soc) == (2.5, 57.0)  # charging with 2 and 0.5 kW
    values.put(0x14, 0, 0, 0).put(0x1C, 0).put(0x12E, 50)
    now = await house.async_read()
    assert now is not None
    assert (now.battery, now.soc) == (None, None)
    await house.async_close()
