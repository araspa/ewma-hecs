# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Findings of the hardware audit that concern the direct links to inverters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from ipaddress import IPv4Network

import pytest

from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from custom_components.hecs.link import LinkError, finder, probe, scan

from . import brands
from .conftest import Start
from .fake import Fake, near, wide, words
from .helpers import connect, say, to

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


# ---- hardware-09: a part that is silent is not zero -----------------------------------


async def test_hardware_09_fronius_parts(start: Start) -> None:
    """A solar input or battery side without a value makes the sum unknown."""
    fake = await start(brands.fronius())
    link = await connect(fake)
    h = fake.units[1].holding
    at = next(a for a in range(40002, 41000) if h[a] == 160 and h[a + 1] == 88)
    first = await link.read()
    assert (first.pv, first.battery) == (3.0, -0.8)
    h[at + 10 + 60 + 11] = NO_VALUE  # what the battery gives
    assert (await link.read()).battery is None
    # The input has a name, so also a new connection knows that a value is missing.
    other = await connect(fake)
    assert (await other.read()).battery is None
    await other.close()
    h[at + 10 + 60 + 11] = 8000
    h[at + 10 + 11] = NO_VALUE  # the first solar input: 2 of the 3 kW
    now = await link.read()
    assert (now.pv, now.battery) == (None, -0.8)
    h[at + 10 + 11] = 20000
    assert (await link.read()).pv == 3.0
    await link.close()


async def test_hardware_09_solaredge_solar(start: Start) -> None:
    """Solar is the direct current plus the battery: without one it is not known."""
    fake = await start(brands.solaredge())
    link = await connect(fake)
    assert (await link.read()).pv == 3.5
    h = fake.units[1].holding
    at = next(a for a in range(40002, 41000) if h[a] == 103 and h[a + 1] == 50)
    h[at + 31] = 0x8000
    now = await link.read()
    assert (now.pv, now.battery) == (None, 1.0)
    await link.close()


async def test_hardware_09_goodwe_house(start: Start) -> None:
    """The house is worked out from solar, so it is unknown without solar."""
    fake = await start(brands.goodwe())
    link = await connect(fake)
    first = await link.read()
    assert (first.pv, first.load) == (2.2, 2.5)  # 2.2 - 0.6 + 0.9
    h = fake.units[247].holding
    h.put(35105, [NO_VALUE] * 2)  # the first input: 1.2 of the 2.2 kW
    now = await link.read()
    assert (now.pv, now.load) == (None, None)
    h.put(35109, [NO_VALUE] * 2)  # and the second one
    now = await link.read()
    assert (now.pv, now.load) == (None, None)
    await link.close()


async def test_hardware_09_goodwe_that_never_gave_solar(start: Start) -> None:
    """Also at the first reading a house without its solar is not known."""
    fake = brands.goodwe()
    fake.units[247].holding.put(35105, [NO_VALUE] * 14)
    await start(fake)
    link = await connect(fake)
    now = await link.read()
    assert (now.pv, now.load) == (None, None)
    await link.close()


@pytest.mark.parametrize(
    ("address", "value", "name"),
    [
        (817, NO_VALUE, "load"),
        (820, 0x8000, "grid"),
        (850, NO_VALUE, "pv"),
        (808, NO_VALUE, "pv"),
    ],
)
async def test_hardware_09_victron_parts(
    start: Start, address: int, value: int, name: str
) -> None:
    """A phase that spoke before and is silent now is not a phase without power."""
    fake = await start(brands.victron())
    link = await connect(fake)
    first = (
        await link.read()
    )  # phases 2 and 3 of the solar were never there: that is fine
    assert (first.pv, first.load, first.grid) == (1.5, 2.7, 0.2)
    fake.units[100].holding.put(address, value)
    assert getattr(await link.read(), name) is None
    await link.close()


async def test_hardware_09_victron_order_without_solar(start: Start) -> None:
    """An order must not be worked out as if silent panels gave nothing."""
    fake = await start(brands.victron())
    link = await connect(fake)
    await link.read()
    fake.units[100].holding.put(850, NO_VALUE)  # 1 of the 1.5 kW is not seen any more
    await say(link, CHARGE, 3)
    # What the house takes beyond the sun is what the grid and the battery give:
    # 0.2 + 1.0 = 1.2 kW. Charging with 3 kW needs 4.2 kW from the grid.
    assert dict(fake.orders)[2700] == [4200]
    await link.close()


async def test_hardware_09_solax_strings(start: Start) -> None:
    """One silent string makes the solar power unknown."""
    fake = await start(brands.solax())
    link = await connect(fake)
    assert (await link.read()).pv == 3.0
    fake.units[1].input.put(0x0A, NO_VALUE)
    assert (await link.read()).pv is None
    await link.close()


async def test_hardware_09_sigenergy_other_solar(start: Start) -> None:
    """Solar of another make that goes silent makes the solar power unknown."""
    fake = await start(brands.sigenergy())
    link = await connect(fake)
    assert (await link.read()).pv == 6.0
    fake.units[247].input.put(30194, 0x7FFF, 0xFFFF)
    assert (await link.read()).pv is None
    await link.close()


# ---- hardware-10: leave the permission to charge from the grid as it was --------------


async def test_hardware_10_fronius_takes_back_grid_charging(start: Start) -> None:
    """Charging from the grid that HECS allowed ends with the order."""
    fake = await start(brands.fronius())
    link = await connect(fake)
    at = brands.fronius_storage_at(fake)
    allowed = at + 17
    assert fake.units[1].holding[allowed] == 0  # the owner does not allow it
    await say(link, CHARGE, 2)
    await say(link, CHARGE, 2)  # renewing the order does not forget it
    assert fake.units[1].holding[allowed] == 1
    await say(link, SELF_USE)
    assert fake.units[1].holding[allowed] == 0
    # It is given back once: later the owner may allow it.
    fake.units[1].holding.put(allowed, 1)
    await say(link, SELF_USE)
    assert fake.units[1].holding[allowed] == 1
    await link.close()


async def test_hardware_10_fronius_keeps_what_the_owner_allows(start: Start) -> None:
    """Only turn off what HECS turned on."""
    fake = brands.fronius()
    at = brands.fronius_storage_at(fake)
    fake.units[1].holding.put(at + 17, 1)
    await start(fake)
    link = await connect(fake)
    await say(link, CHARGE, 2)
    await say(link, SELF_USE)
    assert (at + 17, [0]) not in fake.orders
    assert fake.units[1].holding[at + 17] == 1
    await link.close()


# ---- hardware-11: another inverter at the same address --------------------------------


async def test_hardware_11_another_inverter_gets_no_order(start: Start) -> None:
    """After a lost connection an order only goes to the inverter that was set up."""
    ours = await start(brands.sungrow())
    link = await connect(ours, serial="TEST000003")
    port = ours.port
    await ours.stop()
    other = brands.sungrow()
    other.units[1].input.put(4989, words("OTHER00099", 10))
    await start(other, port=port)
    for _ in range(2):
        with pytest.raises(LinkError, match="Another inverter"):
            await say(link, CHARGE, 3)
        with pytest.raises(LinkError, match="Another inverter"):
            await link.read()
    assert other.orders == []
    await other.stop()
    # Control: when ours is back, it takes orders again.
    again = await start(brands.sungrow(), port=port)
    await say(link, CHARGE, 3)
    assert (13050, [0xAA]) in again.orders
    await link.close()


async def test_hardware_11_something_else_gets_no_order(start: Start) -> None:
    """A device that is no inverter of this kind gets no order either."""
    ours = await start(brands.sungrow())
    link = await connect(ours, serial="TEST000003")
    port = ours.port
    await ours.stop()
    other = await start(brands.goodwe(), port=port)
    other.units[1] = other.units[247]  # it answers to every unit number
    with pytest.raises(LinkError):
        await say(link, CHARGE, 3)
    assert other.orders == []
    await link.close()


async def test_hardware_11_a_quiet_meter_is_not_forgotten(start: Start) -> None:
    """Asking again who is there must not lose the meter that was found before."""
    fake = await start(brands.fronius())
    link = await connect(fake)
    assert (await link.read()).grid == 0.3
    meter = fake.units.pop(200)
    fake.hang_up()
    with pytest.raises(LinkError):  # not known, and never taken for "no grid power"
        await link.read()
    fake.units[200] = meter
    assert (await link.read()).grid == 0.3
    await link.close()


# ---- hardware-12: a list of models that runs off the end ------------------------------


def _broken_list() -> Fake:
    """A device that says its first model is longer than all registers together."""
    fake = brands.sma()
    fake.units[126].holding.clear()
    fake.units[126].holding.put(40000, 0x5375, 0x6E53, 1, 65000)
    return fake


async def test_hardware_12_a_broken_list_is_not_an_inverter(start: Start) -> None:
    """Nonsense from a device is told in plain words and is not a crash."""
    fake = await start(_broken_list())
    with pytest.raises(LinkError, match="not an inverter we know"):
        await probe(to(fake))


async def test_hardware_12_a_broken_list_does_not_end_the_search(
    start: Start, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One strange device at home must not hide the inverter next to it."""
    good = await start(brands.sma(), "127.0.0.2")
    await start(_broken_list(), "127.0.0.3", good.port)
    sunspec = replace(finder.DRIVERS["sunspec"], ports=(good.port,))
    monkeypatch.setattr(finder, "DRIVERS", {"sunspec": sunspec})
    found = await scan([IPv4Network("127.0.0.0/29")])
    assert [f.config.host for f in found] == ["127.0.0.2"]
