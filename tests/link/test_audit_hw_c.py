# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the owner had set in the inverter comes back, whatever happens in between."""

from __future__ import annotations

import json
from typing import Any

import pytest

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.link import LinkConfig, LinkError
from custom_components.hecs.links import Links

from . import brands
from .conftest import Start
from .fake import Fake, near, wide
from .helpers import connect, say

NO_LIMIT = [0xFFFF]


def options(fake: Fake, driver: str, unit: int = 1, **more: Any) -> dict[str, Any]:
    """The saved options of a house with this one inverter."""
    place = LinkConfig(driver, fake.host, fake.port, unit)
    modes = [SELF_USE, HOLD, CHARGE, EXPORT]
    return {"links": [{**place.as_dict(), "modes": modes, "reads": [], **more}]}


async def order(house: Links, mode: str, kw: float = 0.0) -> None:
    """Give an order to the whole house."""
    await house.async_send(mode, kw, 100, 10, 20)


def after_a_crash(house: Links, saved: dict[str, Any]) -> Links:
    """Start again with only what was written to the disk. Nothing was closed."""
    again = Links(saved)
    if hasattr(house, "kept"):  # a version without it keeps nothing
        again.restore(json.loads(json.dumps(house.kept())))
    return again


# ---- hardware-03: the owner's own values outlast a crash ------------------------------


async def test_hardware_03_sungrow_limit_outlasts_a_crash(start: Start) -> None:
    """The discharge limit of the owner comes back, not the most the battery can do."""
    fake = brands.sungrow()
    fake.units[1].holding.put(33047, 300)  # 3 kW, and the battery can do 6.6 kW
    saved = options(await start(fake), "sungrow")
    house = Links(saved)
    await order(house, HOLD)
    assert fake.units[1].holding[33047] == 1
    again = after_a_crash(house, saved)
    await order(again, HOLD)  # the hold goes on, and does not take 1 for the old limit
    again = after_a_crash(again, saved)
    await order(again, SELF_USE)
    assert fake.units[1].holding[33047] == 300
    await again.async_close()
    await house.async_close()


async def test_hardware_03_huawei_limit_outlasts_a_crash(start: Start) -> None:
    """The lasting discharge limit of the owner comes back."""
    fake = brands.huawei()
    fake.units[1].holding.put(47077, wide(2000))  # the battery can do 4500 W
    saved = options(await start(fake), "huawei")
    house = Links(saved)
    await order(house, HOLD)
    again = after_a_crash(house, saved)
    await order(again, SELF_USE)
    assert fake.orders[-1] == (47077, wide(2000))
    await again.async_close()
    await house.async_close()


async def test_hardware_03_victron_limits_outlast_a_crash(start: Start) -> None:
    """Both limits that a hold takes away come back as they were."""
    fake = brands.victron()
    fake.units[100].holding.put(2702, 60).put(2704, 300)  # 60 percent and 3 kW
    saved = options(await start(fake), "victron", 100)
    house = Links(saved)
    await order(house, HOLD)
    again = after_a_crash(house, saved)
    await order(again, HOLD)
    again = after_a_crash(again, saved)
    fake.writes.clear()
    await order(again, SELF_USE)
    assert fake.orders == [(2704, [300]), (2702, [60])]
    await again.async_close()
    await house.async_close()


@pytest.mark.parametrize(
    ("mode", "kw", "sent"),
    [
        (CHARGE, 3, 4200),  # the house uses 1.2 kW more than the sun: 1.2 + 3 = 4.2
        (EXPORT, 1, 200),  # 1.2 - 1 = 0.2: near enough to be a value set by hand
    ],
)
async def test_hardware_03_victron_meter_value_outlasts_a_crash(
    start: Start, mode: str, kw: float, sent: int
) -> None:
    """The grid setpoint of the owner comes back after an order that was cut off."""
    fake = brands.victron()
    fake.units[100].holding.put(2700, near(-100))
    saved = options(await start(fake), "victron", 100)
    house = Links(saved)
    await order(house, mode, kw)
    assert fake.units[100].holding[2700] == sent
    again = after_a_crash(house, saved)
    await order(again, SELF_USE)
    assert fake.units[100].holding[2700] == near(-100)
    await again.async_close()
    await house.async_close()


async def test_hardware_03_fronius_permission_outlasts_a_crash(start: Start) -> None:
    """Charging from the grid, which the owner does not allow, is switched off again."""
    fake = brands.fronius()
    allowed = brands.fronius_storage_at(fake) + 17
    saved = options(await start(fake), "sunspec")
    house = Links(saved)
    await order(house, CHARGE, 2)
    assert fake.units[1].holding[allowed] == 1
    again = after_a_crash(house, saved)
    await order(again, SELF_USE)
    assert fake.units[1].holding[allowed] == 0
    await again.async_close()
    await house.async_close()


async def test_hardware_03_what_the_owner_did_meanwhile_stays(start: Start) -> None:
    """Values that somebody set while HECS was away are not replaced by older ones."""
    fake = brands.victron()
    h = fake.units[100].holding
    h.put(2700, near(-100)).put(2702, 60).put(2704, 300)
    saved = options(await start(fake), "victron", 100)
    house = Links(saved)
    await order(house, HOLD)
    again = after_a_crash(house, saved)
    h.put(2702, 80).put(2704, 400)
    fake.writes.clear()
    await order(again, SELF_USE)
    assert fake.orders == [(2702, [80])]
    # The same for the meter value, after a charge that was cut off.
    await order(again, CHARGE, 3)
    third = after_a_crash(again, saved)
    h.put(2700, 30)
    await order(third, SELF_USE)
    assert h[2700] == 30
    for each in (house, again, third):
        await each.async_close()


async def test_hardware_03_what_is_kept_is_small_and_safe(start: Start) -> None:
    """Values are kept for one make at one address, and only until they are given back."""
    fake = brands.victron()
    saved = options(await start(fake), "victron", 100)
    place = f"victron:127.0.0.1:{fake.port}:100"
    house = Links(saved)
    assert house.kept() == {}
    await order(house, HOLD)
    first = house.kept()
    assert set(first) == {place}
    await house.async_close()
    assert house.kept() == first, "the last save comes after the connection is closed"
    unopened = after_a_crash(house, saved)
    assert unopened.kept() == first, "a save before the first contact loses nothing"
    await order(unopened, SELF_USE)
    assert unopened.kept() == {}
    # A damaged file, or one of a house that has moved on, does no harm.
    for odd in (None, [], {place: 5}, {place: {"_power": "x"}}, {"other": {"_x": 1}}):
        clean = Links(saved)
        clean.restore(odd)
        await order(clean, HOLD)
        fake.writes.clear()
        await order(clean, SELF_USE)
        assert fake.orders == [(2704, [500]), (2702, [100])]
        await clean.async_close()
    await unopened.async_close()


async def test_hardware_03_an_answer_that_gets_lost(start: Start) -> None:
    """The owner's limit is noted before it is changed, not when the answer comes."""
    fake = brands.victron()
    fake.units[100].holding.put(2704, 300)
    link = await connect(await start(fake))

    def cut(address: int, values: list[int]) -> None:
        if address == 2704:  # done, but the answer never arrives
            fake.on_write = None
            fake.hang_up()

    fake.on_write = cut
    await say(link, HOLD)
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(2704, [300]), (2702, [100])]
    await link.close()


# ---- lead-30: a refused step back is told, and tried again ----------------------------


@pytest.mark.parametrize("mode", [SELF_USE, EXPORT])
async def test_lead_30_victron_tells_that_the_battery_is_still_held(
    start: Start, mode: str
) -> None:
    """A power limit that does not come back is a fault, and the next try undoes it."""
    fake = brands.victron()
    fake.units[100].holding.put(2704, 300)
    link = await connect(await start(fake))
    await say(link, HOLD)
    fake.writes.clear()
    fake.units[100].no_write[2704] = 4
    with pytest.raises(LinkError, match="refused"):
        await say(link, mode, 1)
    assert fake.units[100].holding[2704] == 0
    fake.units[100].no_write.clear()
    await say(link, mode, 1)
    assert (2704, [300]) in fake.orders
    assert fake.units[100].holding[2704] == 300
    # Given back once: what the owner sets later stays.
    fake.units[100].holding.put(2704, 700)
    await say(link, SELF_USE)
    assert fake.units[100].holding[2704] == 700
    await link.close()


async def test_lead_30_victron_without_a_limit_to_write(start: Start) -> None:
    """A system that never takes this limit has nothing to undo and works as before."""
    fake = brands.victron()
    fake.units[100].holding.put(2704, 0)  # "no limit" reads as zero
    fake.units[100].no_write[2704] = 4
    link = await connect(await start(fake))
    await say(link, CHARGE, 3)
    await say(link, HOLD)
    await say(link, SELF_USE)
    # Charge: 1.2 kW for the house + 3 kW. Hold: the meter back, no discharge. Normal.
    assert fake.orders == [
        (2702, [100]),
        (2700, [4200]),
        (2700, [50]),
        (2702, [0]),
        (2702, [100]),
    ]
    # An earlier run may have left the zero, so it is cleared once the system lets us.
    fake.units[100].no_write.clear()
    fake.writes.clear()
    await say(link, SELF_USE)
    assert fake.orders == [(2704, NO_LIMIT), (2702, [100])]
    await link.close()


# ---- lead-31: a limit of the moment does not become the lasting one -------------------


async def test_lead_31_huawei_limit_of_now_does_not_become_lasting(
    start: Start,
) -> None:
    """When nobody knows the old limit, the owner is told and none is made up."""
    fake = brands.huawei()
    # A hold was cut off, and a cold battery allows 600 W for now.
    fake.units[1].holding.put(47077, wide(0)).put(37048, wide(600))
    link = await connect(await start(fake))
    problem = None
    try:
        await say(link, SELF_USE)
    except LinkError as err:
        problem = str(err)
    assert fake.orders == [(47100, [0])]
    assert problem is not None
    assert "maximum discharge power in its app" in problem
    # Control: once the owner has set it, it is left alone and all is well.
    fake.units[1].holding.put(47077, wide(3500))
    await say(link, SELF_USE)
    assert fake.units[1].holding[47078] == 3500
    await link.close()


@pytest.mark.parametrize(
    ("found", "now", "back"),
    [
        (5.0, 600, 5000),  # set up on a warm day, cold now
        (0.6, 5000, 5000),  # the other way around
        (5.0, 0, 5000),  # asleep
    ],
)
async def test_lead_31_huawei_uses_what_it_could_do_at_set_up(
    start: Start, found: float, now: int, back: int
) -> None:
    """Without the old limit, the battery may do again what it is known to do."""
    fake = brands.huawei()
    fake.units[1].holding.put(47077, wide(0)).put(37048, wide(now))
    house = Links(options(await start(fake), "huawei", max_discharge=found))
    await order(house, SELF_USE)
    assert fake.orders == [(47100, [0]), (47077, wide(back))]
    await house.async_close()
