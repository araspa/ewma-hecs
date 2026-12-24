# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery that does not answer at the moment HECS connects to its inverter."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from custom_components.hecs.core.planner import CHARGE, SELF_USE
from custom_components.hecs.link import LinkError, Reading, base, open_link
from custom_components.hecs.link.finder import DRIVERS
from custom_components.hecs.links import Links, to_option

from . import brands
from .conftest import Start
from .fake import Fake, Map, near, wide
from .helpers import connect, reading, say, to

Orders = list[tuple[int, list[int]]]


def store(fake: Fake) -> int:
    return brands.fronius_storage_at(fake)


# What each make says when its battery sleeps: how to make it silent, what the battery
# does when it is awake (kW and percent, from the notes in brands.py), and every write
# that belongs to "back to self consumption" on an inverter without an order.
MAKES: dict[
    str,
    tuple[Callable[[], Fake], Callable[[Fake], Any], float, float, Orders],
] = {
    "solax": (
        brands.solax,
        lambda f: f.units[1].input.put(0x14, 0, 0, 0).put(0x1C, 0),
        2.0,
        64,
        [(0x7C, [0] * 13)],
    ),
    "huawei": (
        brands.huawei,
        lambda f: f.units[1].holding.put(47000, 0).put(37000, 0),
        1.5,
        55.5,
        [(47100, [0])],
    ),
    "sunspec": (
        brands.fronius,
        lambda f: f.units[1].holding.put(store(f) + 2, 0xFFFF).put(store(f) + 8, 65535),
        -0.8,
        60,
        [(13, [10000]), (12, [10000]), (5, [0])],  # places in the storage model
    ),
    "sungrow": (
        brands.sungrow,
        lambda f: f.units[1].input.put(5638, 0),
        2.0,
        45.5,
        [(13050, [0xCC]), (13049, [0])],
    ),
    "sigenergy": (
        brands.sigenergy,
        lambda f: f.units[247].input.put(30083, wide(0)),
        3.0,
        72,
        [(40031, [2]), (40029, [0])],
    ),
    "victron": (
        brands.victron,
        lambda f: f.units[100].holding.put(2902, 0),  # its battery service is not up
        -1.0,
        70,
        [(2702, [100])],
    ),
    "goodwe": (
        brands.goodwe,
        lambda f: f.units[247].holding.put(35184, 0),
        -0.9,
        48,
        [(47512, [0]), (47511, [1])],
    ),
}


async def set_up(fake: Fake, driver: str) -> dict[str, Any]:
    """Save the connection the way the wizard does, while the battery is awake."""
    link = await open_link(to(fake, driver))
    saved = to_option(link.found, await link.read())
    await link.close()
    assert "soc" in saved["reads"]
    return saved


def keep(fake: Fake) -> Callable[[], None]:
    """Remember all registers, to wake the battery up later."""
    old = [(u, dict(u.holding), dict(u.input)) for u in fake.units.values()]

    def wake() -> None:
        for unit, holding, inputs in old:
            unit.holding, unit.input = Map(holding), Map(inputs)

    return wake


@pytest.mark.parametrize("lost", [False, True], ids=["same_connection", "reconnect"])
@pytest.mark.parametrize("driver", MAKES)
async def test_gaplink_01_a_battery_that_wakes_up_is_read_and_controlled(
    start: Start, monkeypatch: pytest.MonkeyPatch, driver: str, lost: bool
) -> None:
    """Once the battery answers again, HECS reads and controls it without a reload."""
    build, silence, power, level, back = MAKES[driver]
    if not lost:  # do not wait a minute; after a lost connection it asks at once
        monkeypatch.setattr(base, "ASK_AGAIN_S", 0.0, raising=False)
    fake = await start(build())
    saved = await set_up(fake, driver)
    wake = keep(fake)
    silence(fake)
    house = Links({"links": [saved]})
    asleep = await house.async_read()
    assert asleep is not None
    if driver != "victron":  # it gives the values of the battery itself all the time
        assert (asleep.battery, asleep.soc) == (None, None)
    with pytest.raises(LinkError):
        await house.async_send(SELF_USE, 0, 100, 10, 20)
    assert fake.orders == []

    wake()
    if lost:
        fake.hang_up()
    awake = await house.async_read()
    assert awake is not None
    assert (awake.battery, awake.soc) == (power, level)
    await house.async_send(SELF_USE, 0, 100, 10, 20)
    first = store(fake) if driver == "sunspec" else 0
    assert [(at - first, values) for at, values in fake.orders] == back
    await house.async_close()


async def test_gaplink_01_an_order_does_not_wait_for_the_next_look(
    start: Start,
) -> None:
    """An order asks for the battery at once, so giving it back is not a minute late."""
    fake = await start(brands.goodwe())
    saved = await set_up(fake, "goodwe")
    wake = keep(fake)
    fake.units[247].holding.put(35184, 0)
    house = Links({"links": [saved]})
    await house.async_read()
    wake()
    await house.async_send(SELF_USE, 0, 100, 10, 20)
    assert fake.orders == [(47512, [0]), (47511, [1])]
    await house.async_close()


def night(fake: Fake, discharge: int) -> None:
    """No sun. All direct current comes from the battery, in tens of watts."""
    holding = fake.units[1].holding
    at = 40002
    while holding[at] != 0xFFFF:
        if holding[at] == 103:
            holding.put(at + 31, discharge)  # its scale is 10 W
        if holding[at] == 160:  # its scale is 0.1 W
            holding.put(at + 21, 0).put(at + 41, 0).put(at + 61, 0)
            holding.put(at + 81, discharge * 100)
        at += holding[at + 1] + 2


@pytest.mark.parametrize("known", [True, False], ids=["set_up", "never_seen"])
async def test_gaplink_01_a_silent_fronius_battery_is_not_the_sun(
    start: Start, known: bool
) -> None:
    """What the battery gives is never shown as solar, also when it does not say so.

    At night the battery gives 3 kW: 300 times 10 W of direct current, all of it from
    the input called "StDis". Both solar strings give 0 W.
    """
    fake = await start(brands.fronius())
    saved = await set_up(fake, "sunspec")
    if not known:
        saved |= {"modes": [], "reads": ["pv", "grid", "load"]}
    night(fake, 300)
    MAKES["sunspec"][1](fake)
    house = Links({"links": [saved]})
    now = await house.async_read()
    # The inverter still gives 3.7 kW and the meter says 0.3 kW: the house uses 4 kW.
    assert now == reading(0.0, 0.3, None, None, 4.0)
    await house.async_close()


async def test_gaplink_01_a_fronius_without_a_battery_reads_as_before(
    start: Start,
) -> None:
    """Without a battery all direct current is solar, 3.8 kW here."""
    fake = await start(brands.fronius())
    MAKES["sunspec"][1](fake)
    holding, at = fake.units[1].holding, 40002
    while holding[at] != 160:
        at += holding[at + 1] + 2
    holding.put(at + 61, 0xFFFF).put(at + 81, 0xFFFF)  # nothing on the battery inputs
    link = await connect(fake)
    assert (await link.read()).pv == 3.8
    await link.close()


async def test_gaplink_01_solaredge_does_not_guess_the_sun(
    start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SolarEdge gives what the battery leaves over, so without it solar is unknown."""
    monkeypatch.setattr(base, "ASK_AGAIN_S", 0.0, raising=False)
    fake = await start(brands.solaredge())
    saved = await set_up(fake, "sunspec")
    wake = keep(fake)
    fake.units[1].holding.put(0xE142, [0] * 6)
    house = Links({"links": [saved]})
    now = await house.async_read()
    assert now is not None
    assert (now.pv, now.battery, now.soc) == (None, None, None)
    wake()
    now = await house.async_read()
    assert now is not None
    assert (now.pv, now.battery, now.soc) == (3.5, 1.0, 81.5)  # 2.5 + 1.0
    await house.async_close()


async def test_gaplink_01_the_house_is_not_worked_out_without_the_battery(
    start: Start,
) -> None:
    """GoodWe and Sigenergy need the battery to know what the house uses."""
    goodwe = await start(brands.goodwe())
    # Sun 2.2, selling 0.6, the battery gives 0.9: the house uses 2.5, not 1.6.
    saved = await set_up(goodwe, "goodwe")
    MAKES["goodwe"][1](goodwe)
    house = Links({"links": [saved]})
    assert await house.async_read() == reading(2.2, -0.6, None, None, None)
    await house.async_close()

    sigen = brands.sigenergy()
    values = sigen.units[247].input
    del values[30284], values[30285]  # it does not say itself what the house uses
    await start(sigen)
    # Sun 5 and 1, buying 0.4, charging 3: the house uses 3.4.
    link = await connect(sigen, "sigenergy")
    assert (await link.read()).load == 3.4
    await link.close()
    saved = await set_up(sigen, "sigenergy")
    MAKES["sigenergy"][1](sigen)
    values.put(30037, wide(0))
    house = Links({"links": [saved]})
    assert await house.async_read() == reading(6.0, 0.4, None, None, None)
    await house.async_close()


async def test_gaplink_01_a_silent_battery_is_not_asked_for_all_the_time(
    start: Start,
) -> None:
    """Within a minute a reading only asks for the values, one request for SolaX."""
    fake = await start(brands.solax())
    saved = await set_up(fake, "solax")
    MAKES["solax"][1](fake)
    house = Links({"links": [saved]})
    await house.async_read()
    fake.log.clear()
    await house.async_read()
    assert fake.log == [(1, 4, 0x00)]
    await house.async_close()


async def test_gaplink_01_without_a_battery_nothing_waits_for_one(
    start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inverter that never had a battery is read as it was, without more questions."""
    monkeypatch.setattr(base, "ASK_AGAIN_S", 0.0, raising=False)
    fake = await start(brands.goodwe(battery=False))
    link = await open_link(to(fake, "goodwe"))
    saved = to_option(link.found, await link.read())
    await link.close()
    house = Links({"links": [saved]})
    # Sun 2.2 and selling 0.6 leaves 1.6 for the house.
    assert await house.async_read() == Reading(pv=2.2, grid=-0.6, load=1.6)
    fake.log.clear()
    await house.async_read()
    assert fake.log == [(247, 3, at) for at in (35105, 36017)]
    await house.async_close()


async def test_gaplink_01_a_silent_moment_does_not_take_away_the_time_limit(
    start: Start,
) -> None:
    """A Fronius order still runs out by itself after a reconnect without the battery."""
    fake = await start(brands.fronius())
    link = await connect(fake)
    at, holding = store(fake), fake.units[1].holding
    wake = keep(fake)
    holding.update(dict.fromkeys(range(at + 2, at + 26), 0xFFFF))
    fake.hang_up()
    await link.read()
    wake()
    await say(link, CHARGE, 2.56, 20)
    # 2560 W of 5120 W is half, 5000 of 10000, and below zero it forces charging.
    # 20 minutes are 1200 seconds.
    assert [(place - at, values) for place, values in fake.orders] == [
        (17, [1]),
        (13, [10000]),
        (12, [near(-5000)]),
        (15, [1200]),
        (5, [2]),
    ]
    await link.close()


def test_every_make_is_here() -> None:
    """A new make must say how its battery falls silent."""
    assert set(MAKES) == set(DRIVERS)
