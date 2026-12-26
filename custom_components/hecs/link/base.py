# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What every direct connection to an inverter has in common."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from time import monotonic
from typing import TYPE_CHECKING, Any, ClassVar, Self

from ..core.planner import CHARGE, EXPORT, SELF_USE

if TYPE_CHECKING:
    from .modbus import ModbusClient

# No home has more than this. A bigger number is a misread value.
MOST_KW = 200.0
MOST_KWH = 2000.0

ASK_AGAIN_S = 60.0  # how often to look for a battery that did not answer

ANOTHER = (
    "Another inverter answered at this address. Give each one a fixed address "
    "in your router and set it up again"
)
CANNOT = "This inverter can not be told to do this"


class LinkError(Exception):
    """The inverter did not answer, or refused. The text is shown to the owner."""


class LinkAuthError(LinkError):
    """The name or password is missing or wrong."""


@dataclass(frozen=True)
class LinkConfig:
    """How to reach one inverter. Port 0 and unit 0 mean the usual ones."""

    driver: str
    host: str
    port: int = 0
    unit: int = 0
    serial: str = ""
    name: str = ""
    user: str = ""
    password: str = field(default="", repr=False)

    def as_dict(self) -> dict[str, Any]:
        """For the saved options."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """From the saved options, which hold more than this."""
        return cls(**{k: data[k] for k in cls.__dataclass_fields__ if k in data})


@dataclass(frozen=True)
class Reading:
    """Power in kW and the charge level in percent. None means not known."""

    pv: float | None = None
    grid: float | None = None  # positive when buying
    battery: float | None = None  # positive when charging
    soc: float | None = None
    load: float | None = None


@dataclass(frozen=True)
class Found:
    """An inverter that answered."""

    config: LinkConfig
    model: str
    needs_login: bool = False
    has_solar: bool = True
    has_battery: bool = False
    capacity: float | None = None
    max_charge: float | None = None
    max_discharge: float | None = None
    modes: tuple[str, ...] = ()  # what it can be told to do; empty is read only
    note: str = ""


@dataclass(frozen=True)
class Driver:
    """One kind of inverter."""

    key: str
    name: str
    ports: tuple[int, ...]
    login: bool = False
    hint: str = ""
    units: tuple[int, ...] = (1,)
    link: type[ModbusLink] | None = None


class Link(ABC):
    """An open connection."""

    config: LinkConfig
    found: Found
    set_up_kw: float | None = None  # the most the battery could give at set-up
    had_battery = False  # whether there was a battery at set-up
    had_modes = False  # whether it could be controlled at set-up

    @abstractmethod
    async def read(self) -> Reading:
        """One reading."""

    def can(self, mode: str) -> bool:
        """Whether it can be told to do this."""
        return mode in self.found.modes

    @abstractmethod
    async def send(
        self, mode: str, kw: float, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order. It runs out by itself where the inverter allows that."""

    def kept(self) -> dict[str, int]:
        """Say what an order changed, for the way back after a restart."""
        return {}

    def restore(self, kept: Mapping[str, Any]) -> None:  # noqa: B027 - may do nothing
        """Take over what an earlier connection kept."""

    @abstractmethod
    async def close(self) -> None:
        """Let go."""


class ModbusLink(Link):
    """A connection that comes back by itself when it was lost."""

    settle: ClassVar[float] = 0.0  # what the maker needs after connecting
    keeps: ClassVar[tuple[str, ...]] = ()  # what the way back to normal needs

    def __init__(self, client: ModbusClient, config: LinkConfig) -> None:
        """Nothing is sent yet."""
        self.client = client
        self.config = config
        self.found = Found(config, "")
        self._seen: dict[str, set[int]] = {}  # which parts of a sum ever had a value
        self._busy = asyncio.Lock()
        self._asked = monotonic()  # when it last said what it is

    def kept(self) -> dict[str, int]:
        """Say what differs from a fresh start. A zero is a value, so it stays in."""
        now = {name: getattr(self, name) for name in self.keeps}
        return {
            name: value
            for name, value in now.items()
            if value is not False and value != getattr(type(self), name)
        }

    def restore(self, kept: Mapping[str, Any]) -> None:
        """Take over what an earlier connection kept."""
        for name in self.keeps:
            if isinstance(value := kept.get(name), int):
                setattr(self, name, value)

    async def start(self) -> None:
        """Connect, and log in where that is needed."""
        await self.client.connect()
        if self.settle:
            await asyncio.sleep(self.settle)
        await self.login()

    async def login(self) -> None:
        """Log in. Most inverters have no login."""

    @abstractmethod
    async def identify(self) -> Found | None:
        """Say what this is, only by reading. None means another kind of device."""

    @abstractmethod
    async def take(self) -> Reading:
        """Read the values."""

    def whole(self, name: str, *parts: float | None) -> float | None:
        """Add the parts this inverter has, such as its strings or phases.

        A part that never had a value is not there. One that had a value before and is
        silent now is not zero, so then the sum is not known.
        """
        known = {i for i, part in enumerate(parts) if part is not None}
        seen = self._seen.setdefault(name, set())
        seen |= known
        return total(*parts) if seen == known else None

    @property
    def battery_silent(self) -> bool:
        """Whether the battery of the set-up did not answer yet on this connection."""
        return self.had_battery and not self.found.has_battery

    def _lacks(self) -> bool:
        """Whether something is missing that was there at set-up."""
        return self.battery_silent or (self.had_modes and not self.found.modes)

    def _learn(self, found: Found) -> None:
        """Take over what was missing. What is known already stays as it is."""
        if self._lacks():
            self.found = replace(found, config=self.config)

    async def _look_again(self, after: float = 0.0) -> None:
        """Ask once more what it is when the battery was silent at the last look."""
        # Imported late: the client needs the errors of this module.
        from .modbus import LostError  # noqa: PLC0415

        if not self._lacks() or monotonic() < self._asked + after:
            return
        self._asked = monotonic()
        try:
            found = await self.identify()
        except LostError:
            raise
        except LinkError:
            return  # the rest of the inverter can still be read
        if found is not None:
            self._learn(found)

    async def limits(self) -> tuple[float | None, float | None]:
        """Say how fast the battery may charge and discharge, in kW.

        Most makers give one size that stays the same. A driver whose inverter gives the
        limit of the moment asks again.
        """
        return self.found.max_charge, self.found.max_discharge

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Carry out one order. Drivers that can only read leave this alone."""
        raise LinkError("This inverter can be read but not controlled")

    async def release(self, *steps: Callable[[], Awaitable[None]]) -> None:
        """Take every step back to normal, also when one of them is refused.

        The first fault is told at the end. When the connection is lost it ends at once,
        and all steps are taken again on a new one.
        """
        # Imported late: the client needs the errors of this module.
        from .modbus import LostError, SilentError  # noqa: PLC0415

        problem: LinkError | None = None
        for step in steps:
            try:
                await step()
            except (LostError, SilentError):
                raise
            except LinkError as err:
                problem = problem or err
        if problem is not None:
            raise problem

    async def read(self) -> Reading:
        """One reading."""

        async def work() -> Reading:
            await self._look_again(ASK_AGAIN_S)
            return await self.take()

        return tidy(await self._twice(work))

    async def send(
        self, mode: str, kw: float, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order."""
        if not self.can(mode) and not self._lacks():
            raise LinkError(CANNOT)
        if mode != SELF_USE and minutes <= 0:
            raise LinkError("An order needs a time it lasts")

        async def work() -> None:
            await self._look_again()
            if not self.can(mode):
                raise LinkError(CANNOT)
            most = None
            if mode in {CHARGE, EXPORT}:
                most = (await self.limits())[mode == EXPORT]
            watts = round(min(max(kw, 0.0), most or MOST_KW) * 1000)
            await self.order(mode, watts, soc_target, soc_min, minutes)

        await self._twice(work)

    async def _twice[T](self, work: Callable[[], Awaitable[T]]) -> T:
        """Do the work, once more on a new connection if the old one was lost."""
        # Imported late: the client needs the errors of this module.
        from .modbus import LostError, SilentError  # noqa: PLC0415

        async with self._busy:
            for last in (False, True):
                try:
                    if not self.client.connected:
                        await self._again()
                    return await work()
                except (LostError, SilentError):
                    self.client.drop()
                    if last:
                        raise
                except asyncio.CancelledError:
                    self.client.drop()
                    raise
        raise AssertionError  # pragma: no cover - the last round returns or raises

    async def _again(self) -> None:
        """Connect again, and make sure that it is still the same inverter.

        A router may have given the address to another one while the connection was lost.
        """
        same = False
        try:
            await self.start()
            found = await self.identify()
            if found is None:
                raise LinkError("The inverter at this address does not say what it is")
            if self.config.serial and found.config.serial not in {
                "",
                self.config.serial,
            }:
                raise LinkError(ANOTHER)
            same = True
            self._asked = monotonic()
            self._learn(found)
        finally:
            if not same:
                self.client.drop()

    async def close(self) -> None:
        """Let go."""
        await self.client.close()


def kw(watts: float | None) -> float | None:
    """Turn watts into kW, or None for what can not be true."""
    if watts is None or abs(watts) > MOST_KW * 1000:
        return None
    return watts / 1000


def percent(value: float | None) -> float | None:
    """Give a charge level, or None for what can not be true."""
    return value if value is not None and 0 <= value <= 100 else None


def some(value: float | None, most: float = MOST_KW) -> float | None:
    """Give a size such as a capacity: nothing, or more than nothing."""
    return round(value, 3) if value is not None and 0 < value <= most else None


def total(*parts: float | None) -> float | None:
    """Add what is known. None when nothing is."""
    known = [p for p in parts if p is not None]
    return sum(known) if known else None


def flip(value: float | None) -> float | None:
    """Turn the direction around."""
    return None if value is None else -value


def tidy(reading: Reading) -> Reading:
    """Round the values and drop the small negatives meters show at night."""

    def clean(value: float | None, *, below: bool) -> float | None:
        if value is None:
            return None
        return round(value if below else max(value, 0.0), 3) + 0.0

    return replace(
        reading,
        pv=clean(reading.pv, below=False),
        grid=clean(reading.grid, below=True),
        battery=clean(reading.battery, below=True),
        soc=clean(percent(reading.soc), below=False),
        load=clean(reading.load, below=False),
    )
