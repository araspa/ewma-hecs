# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""SolaX hybrid and battery inverters.

Reading works from the X1 and X3 hybrids of the third generation on. Control uses
the remote control registers of the fourth generation and later: they live in the
memory of the inverter, not in its flash, and every order runs out by itself.

Where the facts come from:
- https://kb.solaxpower.com/solution/detail/828080819a0a88fa019a0a941afc01e7
- https://github.com/wills106/homeassistant-solax-modbus (Apache-2.0)
- https://homeassistant-solax-modbus.readthedocs.io
- https://github.com/evcc-io/evcc (MIT), templates/definition/meter/solax.yaml

Registers used:
- holding 0x0000 serial number and 0x0007 name of the maker, 7 registers each.
- input 0x02 power at the inverter, 0x0A and 0x0B solar, 0x14 battery voltage, 0x16
  battery (positive is charging), 0x1C charge level, 0x24 to 0x27 battery limits and
  size, 0x3A installed size, 0x46 meter (positive is selling), 0x54 lock, 0x6C 0x70
  0x74 power per phase, 0x124 third solar input, 0x129 second battery, 0x12D charge
  level of the second battery, 0x12E charge level of both.
- holding 0x7C to 0x8A one order, always written in one go.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import ClassVar

from ..core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .base import (
    MOST_KWH,
    Driver,
    Found,
    LinkAuthError,
    LinkError,
    ModbusLink,
    Reading,
    flip,
    kw,
    some,
)
from .modbus import INPUT, RefusedError, s16, s32, split32, text, u16, u32

SERIAL = 0x0000
MAKER = 0x0007
ORDER = 0x7C
LOCK = 0x54

LONGEST = 28800  # seconds, the most other programs ask for
MODE_PUSH = 4  # a fixed battery power, positive is discharging
MODE_HOLD = 7  # the house uses solar and the grid, the battery only charges


@dataclass(frozen=True)
class Kind:
    """What the first letters of the serial number say."""

    generation: int
    phases: int
    solar: bool = True


def _kinds() -> dict[str, Kind]:
    table = {
        Kind(3, 1): "H1E H1I HCC HUE HUI XRE",
        Kind(3, 3): "H3D H3E H3LE H3PE H3UE",
        Kind(4, 1): "63130 63150 63160 H43 H44 H450 H460 H475 H3VC83",
        Kind(4, 1, solar=False): "F43 F450 F460 F475 PRE",
        Kind(4, 3): "63110 H31 H34 N34",
        Kind(4, 3, solar=False): "F34",
        Kind(5, 1): "H53 H55 H56 H58",
        Kind(5, 3): "H35A P35A H35F P35G H3BC H3BD H3BF H3BG H3BH1 8021",
        Kind(6, 1): "10M",
        Kind(6, 3): "10K",
    }
    return {p: kind for kind, starts in table.items() for p in starts.split()}


KINDS = _kinds()
UNKNOWN = Kind(0, 1)  # newer than the list above, so it is only read


def kind_of(serial: str) -> Kind | None:
    """Look up the longest start that is known."""
    for length in range(6, 2, -1):
        if kind := KINDS.get(serial[:length]):
            return kind
    return None


class SolaxLink(ModbusLink):
    """One SolaX inverter."""

    kind: Kind = Kind(4, 1)
    _second: ClassVar[int] = 0x129

    async def identify(self) -> Found | None:
        """Know it by its serial number."""
        unit = self.config.unit
        try:
            serial = text(await self.client.read(unit, SERIAL, 7))
        except RefusedError:
            return None
        if len(serial) < 10:
            return None
        kind = kind_of(serial)
        if kind is None and not await self._made_by_solax():
            return None
        regs = await self.client.read(unit, 0x00, 0x28, INPUT)
        if kind is None:
            volts, soc = s16(regs, 0x14), u16(regs, 0x1C)
            # The solar-only models keep other things at these addresses.
            if not volts or not 400 <= volts <= 10000 or soc is None or soc > 100:
                return None
            kind = UNKNOWN
        self.kind = kind
        has_battery = self._battery_there(regs)
        capacity = None
        limits: tuple[float | None, float | None] = (None, None)
        if has_battery:
            capacity = await self._capacity(regs)
            limits = self._limits(regs)
        return Found(
            config=replace(self.config, serial=serial),
            model="SolaX (new series)"
            if kind is UNKNOWN
            else f"SolaX X{kind.phases} {'hybrid' if kind.solar else 'AC'} "
            f"(generation {kind.generation})",
            has_solar=kind.solar,
            has_battery=has_battery,
            capacity=capacity,
            max_charge=limits[0],
            max_discharge=limits[1],
            modes=(SELF_USE, HOLD, CHARGE, EXPORT)
            if has_battery and kind.generation >= 4
            else (),
            note=self._note(serial),
        )

    @staticmethod
    def _battery_there(regs: list[int]) -> bool:
        """Whether a battery answers: it has a voltage or a charge level."""
        volts = s16(regs, 0x14)
        return bool(volts and volts > 0) or bool(u16(regs, 0x1C))

    def _note(self, serial: str) -> str:
        if self.kind is UNKNOWN:
            return (
                "This series is newer than the ones we know, so it is only read. Check "
                "the numbers, and please tell the project that the serial number "
                f"starts with {serial[:6]}."
            )
        if self.kind.generation >= 4:
            return (
                "Every order runs out by itself, so the inverter goes back to its own "
                "work mode if it stops hearing from us."
            )
        return (
            "This generation can only be read. Its settings would have to be stored in "
            "the inverter for every change, which wears it out."
        )

    async def _made_by_solax(self) -> bool:
        try:
            name = text(await self.client.read(self.config.unit, MAKER, 7))
        except RefusedError:
            return False
        return "solax" in name.lower()

    async def _capacity(self, regs: list[int]) -> float | None:
        size = 0
        if self.kind.generation >= 4:
            try:
                installed = await self.client.read(self.config.unit, 0x3A, 2, INPUT)
                size = u32(installed, low_first=True) or 0
            except RefusedError:
                size = 0
        if size < 100:  # Wh; older firmware leaves nonsense here
            size = u32(regs, 0x26, low_first=True) or 0
        return some(size / 1000, MOST_KWH) if size >= 100 else None

    @staticmethod
    def _limits(regs: list[int]) -> tuple[float | None, float | None]:
        """Work out kW from the battery voltage and the currents it allows."""
        volts = s16(regs, 0x14)
        if not volts or volts < 400:  # tenths of a volt
            return None, None
        return (
            some(volts / 10 * regs[0x24] / 10 / 1000),
            some(volts / 10 * regs[0x25] / 10 / 1000),
        )

    async def limits(self) -> tuple[float | None, float | None]:
        """Ask again: a cold, full or sleeping battery allows less for a while."""
        try:
            regs = await self.client.read(self.config.unit, 0x00, 0x28, INPUT)
        except RefusedError:
            return await super().limits()
        charge, discharge = self._limits(regs)
        return charge or self.found.max_charge, discharge or self.found.max_discharge

    async def take(self) -> Reading:
        """Read the values."""
        unit, kind = self.config.unit, self.kind
        regs = await self.client.read(unit, 0x00, 0x48, INPUT)
        inverter = kw(s16(regs, 0x02))
        battery = kw(s16(regs, 0x16))
        third = None
        level = u16(regs, 0x1C)
        if kind.generation >= 5:
            if kind.phases == 3:
                power = await self.client.read(unit, 0x6C, 9, INPUT)
                phases = (kw(s16(power, at)) for at in (0, 4, 8))
                inverter = self.whole("inverter", *phases)
            third, second = await self._extras()
            battery = self.whole("battery", battery, second)
            level = await self._level(level)
        pv = self.whole("pv", kw(u16(regs, 0x0A)), kw(u16(regs, 0x0B)), third)
        grid = flip(kw(s32(regs, 0x46, low_first=True)))
        if kind is UNKNOWN:
            inverter = None  # where this series keeps it is not known
        known = self.found.has_battery and self._battery_there(regs)
        return Reading(
            pv=pv if kind.solar else None,
            grid=grid,
            battery=battery if known else None,
            soc=level if known else None,
            load=None if inverter is None or grid is None else inverter + grid,
        )

    async def _extras(self) -> tuple[float | None, float | None]:
        """Read the third solar input and the second battery, where there are any."""
        try:
            regs = await self.client.read(self.config.unit, 0x124, 6, INPUT)
        except RefusedError:
            return None, None
        return kw(u16(regs, 0)), kw(s16(regs, self._second - 0x124))

    async def _level(self, first: int | None) -> int | None:
        """Give the charge level of all batteries, not only of the first.

        The inverter keeps a level for the second battery and one for both. Use the
        one for both when it has one. Without it, use the lower of the two, so that a
        full first battery never hides an empty second one. A single battery, or an
        inverter that does not know these registers, keeps the plain level.
        """
        try:
            regs = await self.client.read(self.config.unit, 0x12D, 2, INPUT)
        except RefusedError:
            return first
        second, both = u16(regs, 0), u16(regs, 1)
        if both is not None and 0 < both <= 99:
            return both
        if first and second:
            return min(first, second)
        return first

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Write one order in one go."""
        try:
            await self._write(mode, watts, minutes)
        except RefusedError as err:
            if not await self._locked():
                raise
            code = self.config.password
            if not code:
                raise LinkAuthError(
                    "The inverter is locked. Enter the code your installer uses for "
                    "its advanced settings"
                ) from err
            if not code.isdigit() or int(code) > 0xFFFF:
                raise LinkAuthError("The code of the inverter is a number") from err
            await self.client.write(self.config.unit, SERIAL, int(code))
            if await self._locked():
                raise LinkAuthError("The inverter did not accept this code") from err
            await self._write(mode, watts, minutes)

    async def _write(self, mode: str, watts: int, minutes: float) -> None:
        if mode == SELF_USE:
            await self.client.write_many(self.config.unit, ORDER, [0] * 13)
            return
        seconds = min(max(round(minutes * 60), 60), LONGEST)
        push = {CHARGE: -watts, EXPORT: watts, HOLD: 0}.get(mode)
        if push is None:
            raise LinkError("This inverter can not be told to do this")
        order = [
            MODE_HOLD if mode == HOLD else MODE_PUSH,
            1,  # the values that follow are new
            *[0] * 10,  # grid power, reactive power and energy targets: not used
            seconds,
            *split32(push, low_first=True),
        ]
        await self.client.write_many(self.config.unit, ORDER, order)

    async def _locked(self) -> bool:
        try:
            state = await self.client.read(self.config.unit, LOCK, 1, INPUT)
        except RefusedError:
            return False
        return state[0] == 0


DRIVER = Driver(
    key="solax",
    name="SolaX",
    ports=(502,),
    hint=(
        "This needs a SolaX Pocket WiFi 3.0 or newer with its latest firmware, or a "
        "network adapter wired to the RS485 port of the inverter. Most SolaX "
        "inverters need no name or password. If yours is locked, leave the name "
        "empty and enter the code your installer uses for the advanced settings. "
        "Give the inverter a fixed address in your router, because the dongle may "
        "get a new one after the night."
    ),
    link=SolaxLink,
)
