# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Inverters HECS talks to itself, without another integration in between."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import fields, replace
from ipaddress import IPv4Network, ip_interface
from math import isfinite
from typing import Any

from homeassistant.components import network
from homeassistant.core import HomeAssistant

from .const import CONF_CAPACITY, CONF_LINKS
from .core.planner import SELF_USE
from .link import Found, Link, LinkConfig, LinkError, Reading, open_link
from .link.finder import HOME_NETWORKS

_LOGGER = logging.getLogger(__name__)
READ_WITHIN_S = 12
SMALLEST_SCAN = 24  # bits: look at 254 addresses around Home Assistant, not more
SMALLEST_KWH = 1  # less than this is a rounded number, not another battery
CLOSE_LEVELS = 10  # percent: so close, a plain average is at most 10 off for any sizes
QUANTITIES = tuple(f.name for f in fields(Reading))


async def home_networks(hass: HomeAssistant) -> list[IPv4Network]:
    """The private networks Home Assistant is on, cut to a sensible size."""
    nets: set[IPv4Network] = set()
    for adapter in await network.async_get_adapters(hass):
        if not adapter["enabled"]:
            continue
        for ip in adapter["ipv4"]:
            bits = max(ip["network_prefix"], SMALLEST_SCAN)
            net = ip_interface(f"{ip['address']}/{bits}").network
            if (
                isinstance(net, IPv4Network)
                and not net.is_loopback
                and any(net.subnet_of(home) for home in HOME_NETWORKS)
            ):
                nets.add(net)
    return sorted(nets)


async def try_out(config: LinkConfig) -> Reading:
    """Connect, take one reading and let go again."""
    async with asyncio.timeout(READ_WITHIN_S * 2):
        link = await open_link(config)
        try:
            return await link.read()
        finally:
            await link.close()


def to_option(found: Found, reading: Reading) -> dict[str, Any]:
    """What to remember about a connected inverter."""
    unseen = set() if found.has_solar else {"pv"}
    if not found.has_battery:
        unseen |= {"battery", "soc"}
    return {
        **found.config.as_dict(),
        "model": found.model,
        "note": found.note,
        "modes": list(found.modes),
        "capacity": found.capacity,
        "max_charge": found.max_charge,
        "max_discharge": found.max_discharge,
        "reads": [
            q for q in QUANTITIES if getattr(reading, q) is not None and q not in unseen
        ],
    }


def same_place(one: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
    """Whether two saved connections go to the same address."""
    return all(one.get(key) == other.get(key) for key in ("host", "port", "unit"))


def inverters(options: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The saved connections, with every inverter once.

    One inverter can answer at two addresses, or get a new one from the router. Its
    serial number tells. The connection that was made last is the one to use, but one
    that can only read does not take the place of one that can control the battery.
    """
    saved = list(options.get(CONF_LINKS) or ())
    use: dict[str, int] = {}
    for i, s in enumerate(saved):
        if serial := s.get("serial"):
            before = use.get(serial, i)
            use[serial] = (
                i if s.get("modes") or not saved[before].get("modes") else before
            )
    return [s for i, s in enumerate(saved) if use.get(s.get("serial"), i) == i]


def covered(options: Mapping[str, Any]) -> set[str]:
    """What the direct connections read, so the owner need not pick a sensor."""
    return {q for saved in inverters(options) for q in saved["reads"]}


def controllable(options: Mapping[str, Any]) -> bool:
    """Whether a direct connection can control a battery."""
    return any(saved.get("modes") for saved in inverters(options))


def has_battery(saved: Mapping[str, Any]) -> bool:
    """Whether this inverter had a battery when it was connected."""
    return bool(saved.get("modes")) or not {"battery", "soc"}.isdisjoint(saved["reads"])


def limits(options: Mapping[str, Any]) -> dict[str, float]:
    """Battery size and power as the inverters report them, added up.

    A figure that one of the batteries does not give is left out: the sum of the
    others is not the figure of all of them.
    """
    sums: dict[str, float] = {}
    batteries = [s for s in inverters(options) if has_battery(s)]
    for key in ("capacity", "max_charge", "max_discharge"):
        known = [s[key] for s in batteries if s.get(key)]
        if known and len(known) == len(batteries):
            sums[key] = round(sum(known), 2)
    return sums


def battery_sizes(
    options: Mapping[str, Any], added: Collection[int] = ()
) -> list[float | None]:
    """The battery size of each inverter in kWh, or None when it is not known.

    The owner types one size for all batteries together. When only one battery does not
    say how big it is, it has what the others leave over. `added` names the inverters
    that got their battery after they were connected.
    """
    saved = inverters(options)
    sizes = [float(s["capacity"]) if s.get("capacity") else None for s in saved]
    silent = [
        i
        for i, s in enumerate(saved)
        if sizes[i] is None and (i in added or has_battery(s))
    ]
    known = sum(size for size in sizes if size is not None)
    rest = float(options.get(CONF_CAPACITY) or 0) - known
    if len(silent) == 1 and rest >= SMALLEST_KWH:
        sizes[silent[0]] = rest
    return sizes


def combine(readings: Iterable[tuple[Reading, float]]) -> Reading:
    """Add up several inverters. The second number is the battery size in kWh."""
    rows = list(readings)

    def total(name: str) -> float | None:
        values = [getattr(r, name) for r, _ in rows]
        known = [v for v in values if v is not None]
        return sum(known) if known else None

    def first(name: str) -> float | None:
        return next((v for r, _ in rows if (v := getattr(r, name)) is not None), None)

    levels = [(r.soc, size) for r, size in rows if r.soc is not None]
    weight = sum(size for _, size in levels)
    soc = sum(level * size for level, size in levels) / weight if weight else None
    return Reading(
        pv=total("pv"),
        grid=first("grid"),  # there is only one grid meter
        battery=total("battery"),
        soc=soc,
        load=None if len(rows) > 1 else first("load"),
    )


def _no_level(names: Iterable[str]) -> str:
    """Say which batteries keep the level of all of them from being known."""
    return (
        f"No battery level from: {', '.join(names)}. Without it, how full your "
        "batteries are together is not known"
    )


class Links:
    """Every direct connection of one house."""

    def __init__(self, options: Mapping[str, Any]) -> None:
        """Nothing is opened until the first reading."""
        self.saved = inverters(options)
        # What each one should read. A battery has a level, even when it gave none at
        # set-up: without it, how full all of them are is not known.
        self.reads = [
            {*s["reads"], "soc"} if has_battery(s) else set(s["reads"])
            for s in self.saved
        ]
        self.options = options
        self.added: set[int] = set()  # got a battery after they were connected
        self._share()
        self.links: list[Link | None] = [None] * len(self.saved)
        self.reading: Reading | None = None
        self.problem = ""
        self._kept: dict[str, dict[str, Any]] = {}

    def _share(self) -> None:
        """Work out how big each battery is."""
        self.sizes = battery_sizes(self.options, self.added)
        # The typed size that no battery accounts for, shared out evenly over those
        # that do not say how big they are. Only good enough for levels close together.
        self.silent = sum(
            size is None and (i in self.added or has_battery(s))
            for i, (s, size) in enumerate(zip(self.saved, self.sizes, strict=True))
        )
        known = sum(size for size in self.sizes if size is not None)
        rest = float(self.options.get(CONF_CAPACITY) or 0) - known
        share = self.silent and rest >= SMALLEST_KWH
        self.even = rest / self.silent if share else None

    def _notice_added(self, answers: Iterable[Reading | BaseException]) -> None:
        """Count a battery that was not there yet when its inverter was connected."""
        for i, answer in enumerate(answers):
            if has_battery(self.saved[i]) or not isinstance(answer, Reading):
                continue
            if answer.soc is None or i in self.added:
                continue
            # From now on its silence is that of a battery, as with the others.
            self.reads[i] |= {"battery", "soc"}
            self.added.add(i)
            self._share()

    def __bool__(self) -> bool:
        """Whether there is a direct connection."""
        return bool(self.saved)

    def _place(self, index: int) -> str:
        # With the make, because each one counts its limits in its own steps.
        place = ("driver", "host", "port", "unit")
        return ":".join(str(self.saved[index].get(key)) for key in place)

    def kept(self) -> dict[str, dict[str, Any]]:
        """What the owner had set before an order changed it. To save with the rest.

        Without it a hold that is cut off by a crash could not be undone: the inverter
        only shows what the order wrote.
        """
        for i, link in enumerate(self.links):
            if link is not None:
                self._kept[self._place(i)] = link.kept()
        return {place: dict(values) for place, values in self._kept.items() if values}

    def restore(self, saved: Any) -> None:
        """Take over what was kept before a restart, before the first connection."""
        if not isinstance(saved, Mapping):
            return
        for i in range(len(self.saved)):
            if isinstance(values := saved.get(self._place(i)), Mapping):
                self._kept[self._place(i)] = dict(values)

    async def _link(self, index: int) -> Link:
        link = self.links[index]
        if link is None:
            link = await open_link(LinkConfig.from_dict(self.saved[index]))
            link.restore(self._kept.get(self._place(index), {}))
            link.set_up_kw = self.saved[index].get("max_discharge")
            link.had_battery = has_battery(self.saved[index])
            link.had_modes = bool(self.saved[index].get("modes"))
            self.links[index] = link
        return link

    async def _read_one(self, index: int) -> Reading:
        async with asyncio.timeout(READ_WITHIN_S):
            return await (await self._link(index)).read()

    async def async_read(self) -> Reading | None:
        """Read every inverter. What a silent one should have read is not known.

        A solar inverter that sleeps at night must not hide the battery of another one.
        """
        if not self.saved:
            return None
        self.reading = None
        answers = await asyncio.gather(
            *(self._read_one(i) for i in range(len(self.saved))),
            return_exceptions=True,
        )
        self._notice_added(answers)
        good: list[tuple[Reading, float]] = []
        levels: list[float | None] = []  # the sizes of the batteries with a level
        charge: list[float] = []  # and how full each of them is
        blank: list[str] = []  # batteries that show neither a size nor a level
        never: list[str] = []  # batteries without a level since they were connected
        problem = ""
        unknown: set[str] = set()
        for saved, reads, size, answer in zip(
            self.saved, self.reads, self.sizes, answers, strict=True
        ):
            name = str(saved.get("model") or saved.get("driver"))
            if isinstance(answer, Reading):
                # Partial replies must not let a single working pack stand
                # in for all the packs in a sum or weighted charge level.
                for quantity in QUANTITIES:
                    value = getattr(answer, quantity)
                    if (value is None and quantity in reads) or (
                        value is not None and not isfinite(value)
                    ):
                        unknown.add(quantity)
                good.append((answer, size or self.even or 1))
                if answer.soc is not None:
                    levels.append(size)
                    charge.append(answer.soc)
                elif "soc" in reads:
                    if size is None:
                        blank.append(name)
                    if "soc" not in saved["reads"]:
                        never.append(name)
            elif isinstance(answer, LinkError | TimeoutError | OSError):
                problem = f"{name} did not answer: {str(answer) or 'it took too long'}"
                unknown |= reads
            elif isinstance(answer, Exception):
                # Never let one odd answer stop the rest of the house.
                problem = f"{name} gave an unexpected answer ({type(answer).__name__})"
                unknown |= reads
                if problem != self.problem:
                    _LOGGER.warning("%s", problem, exc_info=answer)
            elif isinstance(answer, BaseException):
                raise answer
        unsized = [
            soc for size, soc in zip(levels, charge, strict=True) if size is None
        ]
        shared = self.even is not None and len(unsized) == self.silent
        if unsized and any(levels) and not shared:
            # Sizes that are known and one that is not: how full the batteries are
            # together cannot be worked out.
            unknown.add("soc")
            if self.even is not None and blank:  # the size of all is typed already
                problem = problem or _no_level(blank)
            problem = problem or (
                "One battery does not say how big it is. In the battery settings, type "
                "the size of all your batteries together"
            )
        elif never and charge:  # the others alone do not say how full all of them are
            problem = problem or _no_level(never)
        elif unsized and max(unsized) - min(unsized) > CLOSE_LEVELS:
            unknown.add("soc")
            problem = problem or (
                "Some batteries do not say how big they are, and one of them is much "
                "fuller than another. How full your batteries are together is not "
                "known until they are closer"
            )
        if problem and problem != self.problem:
            _LOGGER.warning("%s", problem)
        self.problem = problem
        if good:
            lost = dict.fromkeys(unknown & set(QUANTITIES))
            self.reading = replace(combine(good), **lost)
            if len(self.saved) > 1:
                self.reading = replace(self.reading, load=None)
        return self.reading

    def _controllable(self) -> list[int]:
        return [i for i, s in enumerate(self.saved) if s.get("modes")]

    def can(self, mode: str) -> bool:
        """Whether every battery can do this, and can be put back to normal."""
        usable = self._controllable()
        return bool(usable) and all(
            mode in self.saved[i]["modes"] and SELF_USE in self.saved[i]["modes"]
            for i in usable
        )

    async def async_send(
        self, mode: str, kw: float, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Send an order. Power is shared out by battery size."""
        usable = self._controllable()
        if not usable:
            raise LinkError("This inverter can be read but not controlled")
        sizes = {i: size for i in usable if (size := self.sizes[i])}
        if len(sizes) < len(usable):  # do not mix real sizes with a guess
            sizes = dict.fromkeys(usable, 1.0)

        async def send(i: int) -> None:
            share = kw * sizes[i] / sum(sizes.values())
            async with asyncio.timeout(READ_WITHIN_S):
                link = await self._link(i)
                await link.send(mode, share, soc_target, soc_min, minutes)

        # All at once: the wait for a silent inverter must not use up the time in which
        # the other batteries could get their order.
        answers = await asyncio.gather(*map(send, usable), return_exceptions=True)
        failed: LinkError | None = None
        for err in answers:
            if isinstance(err, LinkError):
                failed = failed or err
            elif isinstance(err, TimeoutError | OSError):
                failed = failed or LinkError(str(err) or "it took too long")
            elif isinstance(err, Exception):  # the other batteries got their order
                failed = failed or LinkError(
                    f"The inverter gave an unexpected answer ({type(err).__name__})"
                )
            elif isinstance(err, BaseException):
                raise err
        if failed:
            raise failed

    async def async_close(self) -> None:
        """Let go of every inverter, so other programs can connect."""
        self.kept()  # what is still to be given back is saved after this
        for i, link in enumerate(self.links):
            self.links[i] = None
            if link is not None:
                try:
                    await link.close()
                except (LinkError, OSError) as err:
                    _LOGGER.debug("Closing a connection failed: %s", err)
