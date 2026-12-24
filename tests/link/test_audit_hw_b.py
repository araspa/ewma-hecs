# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Findings of the hardware audit that concern the direct links to inverters."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from custom_components.hecs.core.planner import CHARGE, HOLD, SELF_USE
from custom_components.hecs.link import LinkError

from . import brands
from .conftest import Start
from .fake import Fake, near, wide
from .helpers import connect, say

NO_VALUE = 0xFFFF  # how makers mark a value that is not there

# ---- hardware-06: one refused step must not keep the others from being undone ---------
# Every case: the inverter, the order it is under, the first step back that it refuses,
# and the steps that are left. The values are what the inverter had before the order.
Case = tuple[Callable[[], Fake], str, int, list[tuple[int, list[int]]]]
STEPS_BACK: dict[str, Case] = {
    "huawei": (brands.huawei, HOLD, 47100, [(47077, wide(4000))]),
    "sungrow": (brands.sungrow, HOLD, 13050, [(13049, [0]), (33047, [660])]),
    "sigenergy": (brands.sigenergy, HOLD, 40031, [(40029, [0])]),
    "goodwe": (brands.goodwe, CHARGE, 47512, [(47511, [1])]),
}


@pytest.mark.parametrize("brand", list(STEPS_BACK))
async def test_hardware_06_every_step_back_is_tried(start: Start, brand: str) -> None:
    """Going back to normal undoes all it can, and still says what went wrong."""
    build, mode, refused, rest = STEPS_BACK[brand]
    fake = await start(build())
    link = await connect(fake)
    await say(link, mode, 3)
    fake.writes.clear()
    unit = fake.units[link.config.unit]
    unit.no_write[refused] = 4
    with pytest.raises(LinkError, match="refused"):
        await say(link, SELF_USE)
    assert fake.orders == rest
    # Control: once the inverter takes the step, the way back is complete.
    unit.no_write.clear()
    await say(link, SELF_USE)
    assert refused in {address for address, _ in fake.orders}
    await link.close()


async def test_hardware_06_victron_gives_the_inverter_back(start: Start) -> None:
    """A refused meter value must not leave the battery blocked."""
    fake = await start(brands.victron())
    system = fake.units[100]
    # What a stopped program can leave: a far off meter value and a blocked battery.
    system.holding.put(2700, 5700).put(2702, 0).put(2704, 0)
    system.no_write[2700] = 4
    link = await connect(fake)
    with pytest.raises(LinkError, match="refused"):
        await say(link, SELF_USE)
    assert fake.orders == [(2704, [0xFFFF]), (2702, [100])]
    await link.close()


async def test_hardware_06_fronius_switches_the_limit_off(start: Start) -> None:
    """The switch that holds the battery goes off also when a rate is refused."""
    fake = await start(brands.fronius())
    link = await connect(fake)
    at = brands.fronius_storage_at(fake)
    await say(link, HOLD)
    fake.writes.clear()
    fake.units[1].no_write[at + 13] = 4
    with pytest.raises(LinkError, match="refused"):
        await say(link, SELF_USE)
    assert fake.orders == [(at + 12, [10000]), (at + 5, [0])]
    await link.close()


@pytest.mark.parametrize(
    ("place", "value", "rates"),
    [
        (2, NO_VALUE, [(13, [10000]), (12, [10000])]),  # the most power is not known
        (2, 0, [(13, [10000]), (12, [10000])]),
        (25, 0x8000, []),  # the scale of the rates is not known, so no rate is sent
        (25, near(-3), []),  # 100 percent would not fit in one register
    ],
)
async def test_hardware_06_fronius_needs_no_rating_to_go_back(
    start: Start, place: int, value: int, rates: list[tuple[int, list[int]]]
) -> None:
    """There is always a way back to normal, also when a value is missing."""
    fake = await start(brands.fronius())
    link = await connect(fake)
    at = brands.fronius_storage_at(fake)
    await say(link, HOLD)
    fake.writes.clear()
    fake.units[1].holding.put(at + place, value)
    await say(link, SELF_USE)
    # Switch 5 at zero ends both limits, whatever the rates are.
    assert fake.orders == [(at + p, v) for p, v in [*rates, (5, [0])]]
    # Control: an order that needs the value is still refused, and writes nothing.
    fake.writes.clear()
    with pytest.raises(LinkError, match="how fast"):
        await say(link, HOLD)
    assert fake.orders == []
    await link.close()
