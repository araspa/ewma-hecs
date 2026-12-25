# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sigenergy SigenStor systems.

Where the facts come from:
- https://pdf.tritec.info/pdf/produkte/Sigenergy_Modbus_Protocol_20240409_EN.pdf
- https://github.com/TypQxQ/Sigenergy-Local-Modbus (MIT)
- https://github.com/evcc-io/evcc (MIT), sigenergy.yaml

Registers used, high word first. The whole system answers as unit 247 and the first
inverter as unit 1:
- unit 247: 30004 meter present (0 is no meter), 30005 meter (positive is buying), 30014 charge level, 30035 solar, 30037
  battery (positive is charging), 30068 and 30070 rated charge and discharge, 30083
  size, 30194 solar of another make, 30284 house.
- unit 1: 30500 model, 30515 serial number.
- unit 247, to steer: 40029 take over, 40031 what to do, 40032 and 40034 most charge
  and discharge power.

The maker lists the values as input registers while other programs read them as holding
registers, so both are tried.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial

from ..core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .base import MOST_KWH, Driver, Found, ModbusLink, Reading, kw, some, total
from .modbus import (
    HOLDING,
    INPUT,
    RefusedError,
    SilentError,
    s32,
    split32,
    text,
    u16,
    u32,
)

INVERTER = 1

TAKE_OVER, WHAT_TO_DO, CHARGE_W, DISCHARGE_W = 40029, 40031, 40032, 40034
STANDBY, OWN_WORK, CHARGE_FROM_GRID, DISCHARGE_BATTERY = 1, 2, 3, 6


class SigenergyLink(ModbusLink):
    """One Sigenergy system."""

    _kind = INPUT

    async def _get(self, address: int, count: int, unit: int = 0) -> list[int]:
        unit = unit or self.config.unit
        try:
            return await self.client.read(unit, address, count, self._kind)
        except RefusedError:
            other = HOLDING if self._kind == INPUT else INPUT
            regs = await self.client.read(unit, address, count, other)
            self._kind = other
            return regs

    async def _maybe(self, address: int) -> int | None:
        try:
            return s32(await self._get(address, 2))
        except RefusedError:
            return None

    async def identify(self) -> Found | None:
        """Know it by its model name, or by values only this make has."""
        try:
            regs = await self._get(30003, 12)
            rated = await self._get(30068, 4)
        except RefusedError:
            return None
        charge, discharge = u32(rated, 0), u32(rated, 2)
        if regs[0] > 9 or regs[11] > 1000 or charge is None or discharge is None:
            return None
        model = serial = ""
        try:
            names = await self._get(30500, 25, INVERTER)
            model, serial = text(names[:15]), text(names[15:])
        except (RefusedError, SilentError):
            pass  # the inverter has another unit number; the system is enough
        if "sigen" not in model.lower() and not 100 <= charge <= 1_000_000:
            return None
        size = u32(await self._get(30083, 2))
        has_battery = charge > 0 and bool(size)
        if not model.lower().startswith("sigen"):
            model = f"Sigenergy {model}".strip()
        return Found(
            config=replace(self.config, serial=serial),
            model=model,
            has_battery=has_battery,
            capacity=some(size / 100, MOST_KWH) if size else None,
            max_charge=some(charge / 1000) if has_battery else None,
            max_discharge=some(discharge / 1000) if has_battery else None,
            modes=(SELF_USE, HOLD, CHARGE, EXPORT) if has_battery else (),
            note="This system has no time limit on orders. If Home Assistant stops "
            "during one, the order stays until you switch off remote control in the "
            "mySigen app. While the battery is held, spare solar goes to the grid "
            "instead of the battery."
            if has_battery
            else "No battery answered, so this system is only read.",
        )

    async def take(self) -> Reading:
        """Read the values."""
        # Start at 30004, the grid sensor status: 0 means no meter is connected, and the
        # value at 30005 is then not a measurement (vendor protocol V2.10, table 5-1).
        regs = await self._get(30004, 35)
        level = u16(regs, 10)
        solar = kw(s32(regs, 31))
        known = self.found.has_battery
        metered = u16(regs, 0) != 0
        grid = kw(s32(regs, 1)) if metered else None
        battery = kw(s32(regs, 33))
        if known and level == 0 and u32(await self._get(30083, 2)) == 0:
            known, battery = False, None  # it has no size any more: silent, not empty
        other = kw(await self._maybe(30194))
        load = kw(await self._maybe(30284))
        pv = self.whole("pv", solar, other)
        if load is None and not self.battery_silent and None not in {pv, grid, battery}:
            load = total(pv, grid, -(battery or 0.0))
        return Reading(
            pv=pv,
            grid=grid,
            battery=battery if known else None,
            soc=level / 10 if known and level is not None else None,
            load=load,
        )

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order: the power first, then what to do, then take over."""
        unit, client = self.config.unit, self.client
        if mode == SELF_USE:
            await self.release(
                partial(client.write, unit, WHAT_TO_DO, OWN_WORK),
                partial(client.write, unit, TAKE_OVER, 0),
            )
            return
        if mode == CHARGE:
            await client.write_many(unit, CHARGE_W, split32(watts))
        elif mode == EXPORT:
            await client.write_many(unit, DISCHARGE_W, split32(watts))
        what = {
            HOLD: STANDBY,
            CHARGE: CHARGE_FROM_GRID,
            EXPORT: DISCHARGE_BATTERY,
        }[mode]
        await client.write(unit, WHAT_TO_DO, what)
        await client.write(unit, TAKE_OVER, 1)


DRIVER = Driver(
    key="sigenergy",
    name="Sigenergy",
    ports=(502,),
    units=(247,),
    hint=(
        "Your installer switches on the Modbus TCP server for this system in the "
        "mySigen app. Ask them to do that if nothing answers. No name or password is "
        "needed."
    ),
    link=SigenergyLink,
)
