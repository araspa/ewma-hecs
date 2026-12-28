# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A Fronius battery that falls silent and leaves zeros in its registers."""

from __future__ import annotations

import pytest

from custom_components.hecs.link import Reading
from custom_components.hecs.links import Links

from . import brands
from .conftest import Start
from .helpers import reading
from .test_battery_silent_at_connect import keep, set_up, store


# In the first look a greatest power of 0, or none, means that there is no battery. The
# inverter gives 3.7 kW and the house buys 0.3, so it uses 4.0. The sun gives 3.0.
@pytest.mark.parametrize(
    ("greatest", "expected"),
    [
        pytest.param(0, reading(3.0, 0.3, None, None, 4.0), id="none"),
        pytest.param(0xFFFF, reading(3.0, 0.3, None, None, 4.0), id="not_given"),
        pytest.param(5120, reading(3.0, 0.3, 0.0, 0.0, 4.0), id="control-empty"),
    ],
)
async def test_a_silent_fronius_battery_is_unknown_not_empty(
    start: Start, greatest: int, expected: Reading
) -> None:
    """A battery that is gone gives no level and no power. An empty one gives 0."""
    fake = await start(brands.fronius())
    house = Links({"links": [await set_up(fake, "sunspec")]})
    good = await house.async_read()
    assert good == reading(3.0, 0.3, -0.8, 60.0, 4.0)
    wake = keep(fake)
    holding, at = fake.units[1].holding, store(fake)
    holding.put(at + 2, greatest).put(at + 8, 0)  # the greatest power, the level
    place = 40002
    while holding[place] != 160:  # the inputs, where "StDis" gave 0.8 kW
        place += holding[place + 1] + 2
    holding.put(place + 81, 0)
    assert await house.async_read() == expected
    wake()
    assert await house.async_read() == good  # and it is back at once
    assert fake.orders == []
    await house.async_close()
