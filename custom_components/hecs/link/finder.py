# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Find inverters on the home network, and open connections to them.

Looking around is gentle on purpose. Only home networks are searched, an address is
first only connected to, and one that answers is then asked what it is by reading a few
values. Nothing is ever written while looking, and no login is tried that the owner did
not type.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from ipaddress import IPv4Address, IPv4Network

from . import goodwe, huawei, sigenergy, solax, sungrow, sunspec, victron
from .base import Driver, Found, Link, LinkAuthError, LinkConfig, LinkError, ModbusLink
from .modbus import LostError, ModbusClient, SilentError

AUTO = "auto"

DRIVERS: dict[str, Driver] = {
    m.DRIVER.key: m.DRIVER
    for m in (solax, huawei, sungrow, sigenergy, goodwe, victron, sunspec)
}

HOME_NETWORKS = tuple(
    IPv4Network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8")
)
WIDEST = 22  # about a thousand addresses
KNOCKS = 100  # addresses tried at the same time
TALKS = 8  # devices asked at the same time
KNOCK_S = 0.8
SCAN_S = 1.5  # how long a device may take to answer while looking around
OPEN_S = 3.0
PATIENCE = 2  # unanswered questions before a unit counts as not there


def _candidates(config: LinkConfig) -> Sequence[Driver]:
    if config.driver in {AUTO, ""}:
        return tuple(DRIVERS.values())
    driver = DRIVERS.get(config.driver)
    if driver is None:
        raise LinkError("This kind of inverter is not supported")
    return (driver,)


def _ports(config: LinkConfig, drivers: Sequence[Driver]) -> list[int]:
    if config.port:
        return [config.port]
    ports = list(dict.fromkeys(p for d in drivers for p in d.ports))
    if config.password:  # the port that asks for a login comes first
        ports.sort(key=lambda p: p != huawei.LOGIN_PORT)
    return ports


def _tries(
    config: LinkConfig, port: int, drivers: Sequence[Driver]
) -> Iterator[tuple[Driver, LinkConfig]]:
    """List what may live at a port."""
    for driver in drivers:
        if not config.port and port not in driver.ports:
            continue
        for unit in (config.unit,) if config.unit else driver.units:
            yield driver, replace(config, driver=driver.key, port=port, unit=unit)


async def _ask(
    client: ModbusClient, config: LinkConfig, drivers: Sequence[Driver]
) -> ModbusLink | None:
    """Ask one port what it is, on one connection at a time."""
    quiet: dict[int, int] = {}
    settled = False
    for driver, attempt in _tries(config, client.port, drivers):
        if driver.link is None or quiet.get(attempt.unit, 0) >= PATIENCE:
            continue
        link = driver.link(client, attempt)
        try:
            if not client.connected:
                await link.start()
                settled = bool(link.settle)
            else:
                if link.settle and not settled:
                    await asyncio.sleep(link.settle)
                    settled = True
                await link.login()
            found = await link.identify()
        except SilentError:
            quiet[attempt.unit] = quiet.get(attempt.unit, 0) + 1
            continue
        except LinkAuthError:
            raise
        except LinkError:
            continue  # it hung up or talks nonsense: not this kind
        if found is not None:
            link.found = replace(found, config=_settled(found, config))
            link.config = link.found.config
            return link
    return None


def _settled(found: Found, asked: LinkConfig) -> LinkConfig:
    """Keep what the owner named, and name the rest after what answered."""
    return replace(found.config, name=asked.name or found.model)


async def _find(config: LinkConfig) -> ModbusLink:
    """Connect to an inverter whose address is known. The caller closes it."""
    drivers = _candidates(config)
    problem: LinkError | None = None
    for port in _ports(config, drivers):
        client = ModbusClient(config.host, port, OPEN_S)
        link = None
        try:
            await client.connect()
            link = await _ask(client, config, drivers)
            if link is not None:
                return link
            problem = LinkError(
                "Something answered at this address, but not an inverter we know. "
                "Check that Modbus is switched on and that no other program is "
                "connected"
            )
        except LostError as err:
            problem = problem or err
        finally:
            if link is None:
                client.drop()
    raise problem or LinkError("Nothing answered at this address")


async def probe(config: LinkConfig) -> Found:
    """Ask one address what it is, logging in when a password was given."""
    link = await _find(config)
    await link.close()
    return link.found


async def open_link(config: LinkConfig) -> Link:
    """Connect to an inverter that was set up before."""
    link = await _find(config)
    if config.serial and link.config.serial not in {"", config.serial}:
        await link.close()
        raise LinkError(
            "Another inverter answered at this address. Give each one a fixed address "
            "in your router and set it up again"
        )
    return link


def _hosts(networks: Sequence[IPv4Network]) -> list[IPv4Address]:
    for network in networks:
        if not any(network.subnet_of(home) for home in HOME_NETWORKS):
            raise LinkError(f"{network} is not a home network, so it is not searched")
        if network.prefixlen < WIDEST:
            raise LinkError(f"{network} is too large to search")
    return list(dict.fromkeys(h for n in networks for h in n.hosts()))


async def scan(
    networks: Sequence[IPv4Network],
    progress: Callable[[float], None] | None = None,
) -> list[Found]:
    """Look for inverters on home networks. Progress runs from 0 to 1."""
    hosts = _hosts(networks)
    drivers = tuple(DRIVERS.values())
    ports = tuple(dict.fromkeys(p for d in drivers for p in d.ports))
    knocks, talks = asyncio.Semaphore(KNOCKS), asyncio.Semaphore(TALKS)
    done = 0

    def tell(share: float) -> None:
        if progress is not None:
            progress(min(share, 1.0))

    async def knock(host: IPv4Address, port: int) -> tuple[IPv4Address, int] | None:
        nonlocal done
        async with knocks:
            client = ModbusClient(str(host), port, KNOCK_S)
            try:
                await client.connect()
            except LostError:
                return None
            else:
                return host, port
            finally:
                client.drop()
                done += 1
                if done % 50 == 0:
                    tell(0.8 * done / (len(hosts) * len(ports)))

    async def talk(host: IPv4Address, open_ports: Sequence[int]) -> Found | None:
        nonlocal done
        async with talks:
            found = None
            for port in open_ports:
                found = found or await _identify(str(host), port, drivers)
            done += 1
            tell(0.8 + 0.2 * done / len(answered))
            return found

    tell(0.0)
    knocked = await asyncio.gather(*(knock(h, p) for h in hosts for p in ports))
    answered: dict[IPv4Address, list[int]] = {}
    for hit in knocked:
        if hit is not None:
            answered.setdefault(hit[0], []).append(hit[1])
    done = 0
    results = await asyncio.gather(*(talk(h, p) for h, p in answered.items()))
    tell(1.0)
    return _once(r for r in results if r is not None)


async def _identify(host: str, port: int, drivers: Sequence[Driver]) -> Found | None:
    client = ModbusClient(host, port, SCAN_S)
    try:
        await client.connect()
        link = await _ask(client, LinkConfig(AUTO, host), drivers)
    except LinkError:
        return None
    finally:
        with contextlib.suppress(OSError):
            await client.close()
    return link.found if link else None


def _once(found: Iterator[Found]) -> list[Found]:
    """Name every inverter once, also when it answers at two addresses."""
    seen: dict[str, Found] = {}
    for item in found:
        config = item.config
        seen.setdefault(config.serial or f"{config.host}:{config.port}", item)
    return list(seen.values())
