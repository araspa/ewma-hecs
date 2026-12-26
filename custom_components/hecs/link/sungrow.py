# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sungrow SH hybrid inverters.

Where the facts come from:
- https://github.com/mkaiser/Sungrow-SHx-Inverter-Modbus-Home-Assistant (MIT)
- https://github.com/evcc-io/evcc (MIT), sungrow-hybrid.yaml

Registers used, as sent on the wire, the low word of a pair first:
- input 4989 serial number, 4999 type, 5000 rated power, 5016 solar, 5627 most the
  battery side can do, 5638 battery size, 12999 to 13023 the running values. 13000 is
  what the power flows do: bit 1 the battery charges, bit 2 it discharges. 13009 is
  the meter, positive is selling.
- holding 13049 energy mode, 13050 command, 13051 forced power, 33046 and 33047 most
  charge and discharge power in steps of 10 W.

The two sources disagree on the sign of the battery power, and old firmware gives none,
so only its size is used and the direction comes from register 13000.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial

from ..core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .base import MOST_KWH, Driver, Found, ModbusLink, Reading, flip, kw, some
from .modbus import INPUT, RefusedError, s16, s32, text, u16, u32

MODELS = {
    0x0D03: "SH5K-V13",
    0x0D06: "SH3K6",
    0x0D07: "SH4K6",
    0x0D09: "SH5K-20",
    0x0D0A: "SH3K6-30",
    0x0D0B: "SH4K6-30",
    0x0D0C: "SH5K-30",
    0x0D0D: "SH3.6RS",
    0x0D0F: "SH5.0RS",
    0x0D10: "SH6.0RS",
    0x0D17: "SH3.0RS",
    0x0D18: "SH4.0RS",
    0x0D1A: "SH8.0RS",
    0x0D1B: "SH10RS",
    0x0D27: "MG5RL",
    0x0D28: "MG6RL",
    **{
        start + i: f"SH{size}RT{more}"
        for start, more in (
            (0x0E00, ""),
            (0x0E10, "-20"),
            (0x0E0C, "-V112"),
            (0x0E08, "-V122"),
        )
        for i, size in enumerate(("5.0", "6.0", "8.0", "10"))
    },
    0x0E20: "SH5T",
    0x0E21: "SH6T",
    0x0E22: "SH8T",
    0x0E23: "SH10T",
    0x0E24: "SH12T",
    0x0E25: "SH15T",
    0x0E26: "SH20T",
    0x0E28: "SH25T",
}

ENERGY_MODE, COMMAND, FORCED_W = 13049, 13050, 13051
MOST_DISCHARGE = 33047
OWN_WORK, FORCED = 0, 2
DO_CHARGE, DO_DISCHARGE, DO_STOP = 0xAA, 0xBB, 0xCC
LEAST = 1  # 10 W, the smallest limit it takes
WAYS = {0x2: 1, 0x4: -1}  # what the two battery bits of 13000 mean, one at a time
REST_W = 50  # a battery at rest can show a few watts and no direction


class SungrowLink(ModbusLink):
    """One Sungrow hybrid inverter."""

    keeps = ("_before",)
    _before: int | None = None  # the discharge limit to go back to

    async def identify(self) -> Found | None:
        """Know it by its type number."""
        unit = self.config.unit
        try:
            regs = await self.client.read(unit, 4989, 12, INPUT)
        except RefusedError:
            return None
        model = MODELS.get(regs[10])
        if model is None:
            return None
        rated = some((u16(regs, 11) or 0) / 10)
        size = await self._input(5638)
        most = await self._input(5627)
        has_battery = bool(size)
        limit = some(most / 10) if most else rated
        return Found(
            config=replace(self.config, serial=text(regs[:10])),
            model=f"Sungrow {model}",
            has_battery=has_battery,
            capacity=some(size / 100, MOST_KWH) if size else None,
            max_charge=limit if has_battery else None,
            max_discharge=limit if has_battery else None,
            modes=(SELF_USE, HOLD, CHARGE, EXPORT) if has_battery else (),
            note="This inverter has no time limit on orders. If Home Assistant stops "
            "during one, the order stays until you choose self consumption in the "
            "iSolarCloud app."
            if has_battery
            else "No battery answered, so this inverter is only read.",
        )

    async def _input(self, address: int) -> int | None:
        try:
            return u16(await self.client.read(self.config.unit, address, 1, INPUT))
        except RefusedError:
            return None

    async def take(self) -> Reading:
        """Read the values."""
        unit = self.config.unit
        pv = kw(u32(await self.client.read(unit, 5016, 2, INPUT), low_first=True))
        regs = await self.client.read(unit, 13000, 24, INPUT)
        battery = soc = None
        if self.found.has_battery:
            power = s16(regs, 21)
            level = u16(regs, 22)
            soc = None if level is None else level / 10
            if power is not None:
                way = WAYS.get(regs[0] & 0x6)
                if way is not None:
                    battery = kw(abs(power) * way)
                elif abs(power) <= REST_W:
                    battery = 0.0  # more than this without a direction is unknown
            if level == 0 and await self._input(5638) == 0:
                battery = soc = None  # it has no size any more: silent, not empty
        return Reading(
            pv=pv,
            grid=flip(kw(s32(regs, 9, low_first=True))),
            battery=battery,
            soc=soc,
            load=kw(s32(regs, 7, low_first=True)),
        )

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order."""
        unit, client = self.config.unit, self.client
        if mode == SELF_USE:  # stop first: a limit it refuses must not keep it going
            await self.release(
                partial(client.write, unit, COMMAND, DO_STOP),
                partial(client.write, unit, ENERGY_MODE, OWN_WORK),
                partial(self._limit, hold=False),
            )
            return
        await self._limit(hold=mode == HOLD)
        if mode == HOLD:
            await client.write(unit, COMMAND, DO_STOP)
            await client.write(unit, ENERGY_MODE, OWN_WORK)
            return
        await client.write(unit, FORCED_W, min(watts, 0xFFFF))
        command = DO_CHARGE if mode == CHARGE else DO_DISCHARGE
        await client.write(unit, COMMAND, command)
        await client.write(unit, ENERGY_MODE, FORCED)

    async def _limit(self, *, hold: bool) -> None:
        """Stop the battery from discharging, or give it back what it had."""
        unit = self.config.unit
        try:
            now = (await self.client.read(unit, MOST_DISCHARGE, 1))[0]
        except RefusedError:
            if hold:
                raise
            return  # it has no such limit, so there is nothing to give back
        if hold:
            if now > LEAST:
                self._before = now
                await self.client.write(unit, MOST_DISCHARGE, LEAST)
        elif now <= LEAST:
            most = round((self.found.max_discharge or 5) * 100)
            await self.client.write(unit, MOST_DISCHARGE, self._before or most)


DRIVER = Driver(
    key="sungrow",
    name="Sungrow hybrid",
    ports=(502,),
    hint=(
        "Connect the network port of the inverter, or a WiNet dongle with its latest "
        "firmware, to your home network. Modbus is on by default. If nothing answers, "
        "ask your installer to switch on Modbus TCP and to remove any limit on which "
        "devices may connect. No name or password is needed."
    ),
    link=SungrowLink,
)
