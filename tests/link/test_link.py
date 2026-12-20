# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The connection itself, and looking around on the network."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from dataclasses import replace
from ipaddress import IPv4Network

import pytest

from custom_components.hecs.core.planner import CHARGE, SELF_USE
from custom_components.hecs.link import (
    DRIVERS,
    LinkConfig,
    LinkError,
    Reading,
    modbus,
    probe,
    scan,
)
from custom_components.hecs.link.base import tidy
from custom_components.hecs.link.modbus import (
    LostError,
    ModbusClient,
    RefusedError,
    SilentError,
)

from . import brands
from .conftest import Start
from .fake import Fake, Unit, real, words
from .helpers import connect, say, to


def test_config_keeps_the_password_out_of_sight() -> None:
    config = LinkConfig("huawei", "192.0.2.1", 6607, 1, user="a", password="hidden")
    assert "hidden" not in repr(config)
    saved = {**config.as_dict(), "model": "x", "modes": ["hold"]}
    assert LinkConfig.from_dict(saved) == config
    assert LinkConfig.from_dict({"driver": "solax", "host": "192.0.2.1"}).port == 0


def test_values_that_mean_nothing() -> None:
    assert modbus.u16([0xFFFF]) is None
    assert modbus.s16([0x7FFF]) is None
    assert modbus.s16([0x8000]) is None
    assert modbus.s16([0xFFFF]) == -1
    for raw in ([0x7FFF, 0xFFFF], [0x8000, 0]):
        assert modbus.s32(raw) is None
        assert modbus.u32(raw) is None
    assert modbus.u32([0xFFFF, 0xFFFF]) is None
    assert modbus.s32([0xFFFF, 0xFFFE]) == -2
    assert modbus.s32([0xFFFE, 0xFFFF], low_first=True) == -2
    assert modbus.f32(real(math.nan)) is None
    assert modbus.f32(real(math.inf)) is None
    assert modbus.f32(real(1.5, low_first=True), low_first=True) == 1.5
    assert modbus.text([0x4142, 0x0043]) == "AB"
    assert modbus.split32(-2) == [0xFFFF, 0xFFFE]


def test_tidy() -> None:
    assert tidy(Reading(pv=-0.01, grid=-0.12345, battery=-0.0, soc=130, load=-0.2)) == (
        Reading(pv=0.0, grid=-0.123, battery=0.0, soc=None, load=0.0)
    )


async def test_insane_values_are_not_believed(start: Start) -> None:
    fake = brands.sungrow()
    fake.units[1].input.put(5016, 0, 100).put(13022, 5000)
    link = await connect(await start(fake))
    values = await link.read()
    assert values.pv is None
    assert values.soc is None
    assert values.load == 1.2
    await link.close()


async def test_dropped_connection_comes_back(start: Start) -> None:
    fake = await start(brands.solax())
    link = await connect(fake)
    first = await link.read()
    fake.drop_next = 1
    assert await link.read() == first
    fake.hang_up()
    await asyncio.sleep(0.02)
    await say(link, SELF_USE)
    assert len(fake.orders) == 1
    fake.drop_next = 2
    with pytest.raises(LinkError):
        await link.read()
    assert await link.read() == first
    await link.close()
    await asyncio.sleep(0.02)
    assert fake.open == 0


async def test_inverter_that_goes_away(start: Start) -> None:
    fake = await start(brands.solax())
    link = await connect(fake)
    await fake.stop()
    with pytest.raises(LinkError, match="connect"):
        await link.read()
    with pytest.raises(LinkError):
        await connect(fake, "solax")
    await fake.start(port=fake.port)
    assert (await link.read()).soc == 64
    await link.close()


async def test_silence_is_an_error_and_then_over(start: Start) -> None:
    fake = await start(brands.solax())
    link = await connect(fake)
    fake.mute_next = 1
    assert (await link.read()).soc == 64  # asked again on a new connection
    fake.mute_next = 2
    with pytest.raises(SilentError, match="in time"):
        await link.read()
    assert (await link.read()).soc == 64
    await link.close()


async def test_giving_up_half_way_leaves_nothing_behind(start: Start) -> None:
    fake = await start(brands.solax())
    link = await connect(fake)
    fake.mute_next = 1
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await link.read()
    assert (await link.read()).soc == 64
    await link.close()


async def test_busy_and_late_answers(start: Start) -> None:
    fake = await start(brands.huawei())
    link = await connect(fake)
    fake.units[1].busy = 2
    assert (await link.read()).soc == 55.5
    fake.late_next = 1
    assert (await link.read()).soc == 55.5
    assert fake.connections == 1
    fake.units[1].busy = 3
    with pytest.raises(RefusedError, match="busy"):
        await link.read()
    await link.close()


async def test_orders_and_readings_do_not_mix(start: Start) -> None:
    fake = await start(brands.huawei())
    link = await connect(fake)
    fake.log.clear()
    await asyncio.gather(link.read(), say(link, CHARGE, 1), link.read())
    kinds = [code for _, code, _ in fake.log]
    first = next(i for i, c in enumerate(kinds) if c != 3)
    assert kinds[first : first + 4] == [16, 6, 6, 6]
    await link.close()


async def test_something_that_is_not_modbus() -> None:
    async def web_page(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await reader.read(20)
        writer.write(b"HTTP/1.1 400 Bad Request\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(web_page, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    client = ModbusClient("127.0.0.1", port, 0.5)
    with pytest.raises(LostError, match="no connection"):
        await client.read(1, 0, 1)
    await client.connect()
    with pytest.raises(LostError):
        await client.read(1, 0, 1)
    assert not client.connected
    await client.close()
    with pytest.raises(LinkError):
        await probe(LinkConfig("auto", "127.0.0.1", port))
    server.close()


async def test_probe_says_what_is_wrong(start: Start) -> None:
    fake = await start(Fake({}))
    with pytest.raises(LinkError, match="not an inverter we know"):
        await probe(to(fake))
    with pytest.raises(LinkError, match="not supported"):
        await probe(to(fake, "nothing"))
    await fake.stop()
    with pytest.raises(LinkError, match="Could not connect"):
        await probe(to(fake))


@pytest.mark.parametrize("others", ["refuse", "silent", "drop"])
@pytest.mark.parametrize(
    "make", [brands.victron, brands.sma, brands.goodwe, brands.sigenergy]
)
async def test_units_that_are_not_there(
    start: Start, make: Callable[[], Fake], others: str
) -> None:
    fake = make()
    fake.others = others
    found = await probe(to(await start(fake)))
    assert found.model


async def test_another_inverter_at_the_same_address(start: Start) -> None:
    fake = await start(brands.solax())
    link = await connect(fake, serial="H34A00TEST0001")
    await link.close()
    with pytest.raises(LinkError, match="Another inverter"):
        await connect(fake, serial="H34A00TEST0002")
    await asyncio.sleep(0.02)
    assert fake.open == 0


# ---- Looking around ------------------------------------------------------------------

NETWORK = IPv4Network("127.0.0.0/28")


@pytest.fixture
def ports(monkeypatch: pytest.MonkeyPatch) -> tuple[int, int]:
    """Use two high ports in place of the real ones."""
    for key, driver in list(DRIVERS.items()):
        new = (25020, 25021) if key in {"huawei", "sunspec"} else (25020,)
        monkeypatch.setitem(DRIVERS, key, replace(driver, ports=new))
    return 25020, 25021


async def test_scan_finds_several(start: Start, ports: tuple[int, int]) -> None:
    a, b = ports
    solax = await start(brands.solax(), "127.0.0.2", a)
    istore = await start(brands.huawei(), "127.0.0.3", b)
    twice = await start(brands.huawei(), "127.0.0.3", a)
    edge = await start(brands.solaredge(), "127.0.0.4", b)
    gx = brands.victron()
    gx.others = "silent"
    await start(gx, "127.0.0.5", a)
    other = Unit(gaps=None)
    other.holding.put(0, words("A HEAT PUMP", 10))
    pump = await start(Fake({1: other}), "127.0.0.6", a)
    mute = await start(Fake({}, others="silent"), "127.0.0.7", a)
    shares: list[float] = []

    found = await scan([NETWORK], shares.append)

    assert {(f.config.host, f.config.driver) for f in found} == {
        ("127.0.0.2", "solax"),
        ("127.0.0.3", "huawei"),
        ("127.0.0.4", "sunspec"),
        ("127.0.0.5", "victron"),
    }
    assert len(found) == 4
    assert all(f.config.port in ports and f.config.unit for f in found)
    assert shares[0] == 0
    assert shares[-1] == 1
    assert shares == sorted(shares)
    await asyncio.sleep(0.05)
    for fake in (solax, istore, edge, gx, twice, pump, mute):
        assert not fake.writes
        assert not fake.logins
        assert fake.open == 0
        assert fake.connections <= 2  # one knock, one talk


async def test_scan_of_an_empty_network(ports: tuple[int, int]) -> None:
    assert await scan([NETWORK]) == []
    assert await scan([]) == []


@pytest.mark.parametrize("network", ["8.8.8.0/24", "192.0.2.0/24", "100.64.0.0/24"])
async def test_scan_stays_at_home(network: str) -> None:
    with pytest.raises(LinkError, match="home network"):
        await scan([IPv4Network(network)])


async def test_scan_has_a_limit() -> None:
    with pytest.raises(LinkError, match="too large"):
        await scan([IPv4Network("10.0.0.0/21")])


async def test_scan_can_be_stopped(start: Start, ports: tuple[int, int]) -> None:
    fake = await start(Fake({}, others="silent"), "127.0.0.2", ports[0])
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.3):
            await scan([NETWORK])
    await asyncio.sleep(0.05)
    assert fake.open == 0
