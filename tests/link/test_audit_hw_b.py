# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Findings of the hardware audit that concern the direct links to inverters."""

from __future__ import annotations

from collections.abc import Callable

import pytest

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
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


# ---- hardware-07: a limit of one moment must not last ---------------------------------


@pytest.mark.parametrize(
    ("first", "later", "asked", "sent"),
    [
        (20, 250, 4.0, 4000),  # 200 V x 2 A = 0.4 kW, later 200 V x 25 A = 5 kW
        (250, 20, 4.0, 400),  # the other way around: now it may only do 0.4 kW
        (250, 250, 9.0, 5000),  # control: no change, never more than 5 kW
        (250, 0, 4.0, 4000),  # control: no value now, so the known 5 kW stays
    ],
)
async def test_hardware_07_solax_uses_the_limit_of_now(
    start: Start, first: int, later: int, asked: float, sent: int
) -> None:
    """The battery of a SolaX says what it can take now, and that changes all day."""
    fake = brands.solax()
    fake.units[1].input.put(0x24, first)
    await start(fake)
    link = await connect(fake)
    fake.units[1].input.put(0x24, later)
    await say(link, CHARGE, asked)
    [(_, values)] = fake.orders
    assert values[-2:] == wide(-sent, low_first=True)
    await link.close()


@pytest.mark.parametrize(
    ("mode", "limit", "power"), [(CHARGE, 37046, 47247), (EXPORT, 37048, 47249)]
)
@pytest.mark.parametrize(
    ("first", "later", "sent"),
    [
        (600, 5000, 3000),
        (5000, 600, 600),
        (2000, 2000, 2000),  # control
    ],
)
async def test_hardware_07_huawei_uses_the_limit_of_now(
    start: Start, mode: str, limit: int, power: int, first: int, later: int, sent: int
) -> None:
    """A cold battery in the morning must not slow down the whole day."""
    fake = brands.huawei()
    fake.units[1].holding.put(limit, wide(first))
    await start(fake)
    link = await connect(fake)
    fake.units[1].holding.put(limit, wide(later))
    await say(link, mode, 3)
    assert dict(fake.orders)[power] == wide(sent)
    await link.close()
