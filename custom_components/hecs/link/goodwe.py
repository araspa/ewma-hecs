# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""GoodWe hybrid inverters of the ET, EH, BT and BH families.

Where the facts come from:
- https://github.com/marcelblijleven/goodwe (MIT), et.py
- https://github.com/evcc-io/evcc (MIT), goodwe-hybrid.yaml

Registers used, all holding on unit 247, high word first:
- 35001 rated power, 35003 serial number, 35011 model, 35105 35109 35113 35117 solar,
  35182 battery (positive is discharging), 35184 battery mode, 36025 meter (positive is
  selling), 37007 charge level. The house is what is left of these.
- 47511 energy mode, 47512 its power.

Both sources agree that mode 2 charges with solar and up to the set power from the grid,
and that a set power of nothing holds the battery. Only one of them sells from the
battery, so that is not offered.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial

from ..core.planner import CHARGE, HOLD, SELF_USE
from .base import Driver, Found, ModbusLink, Reading, flip, kw, some, total
from .modbus import RefusedError, s32, text, u16, u32

ENERGY_MODE, ENERGY_W = 47511, 47512
OWN_WORK, DO_CHARGE = 1, 2
MOST_W = 10000


class GoodweLink(ModbusLink):
    """One GoodWe hybrid inverter."""

    async def _get(self, address: int, count: int) -> list[int] | None:
        try:
            return await self.client.read(self.config.unit, address, count)
        except RefusedError:
            return None

    async def identify(self) -> Found | None:
        """Know it by its serial number and its model name."""
        regs = await self._get(35001, 15)
        if regs is None:
            return None
        serial, model = text(regs[2:10]), text(regs[10:15])
        if (
            len(serial) < 14
            or not serial.isalnum()
            or not model.upper().startswith("GW")
        ):
            return None
        battery = await self._get(35184, 1)
        has_battery = battery is not None and battery[0] not in {0, 0xFFFF}
        rated = u16(regs, 0)
        limit = some(min(rated, MOST_W) / 1000) if rated and has_battery else None
        return Found(
            config=replace(self.config, serial=serial),
            model=f"GoodWe {model}",
            has_battery=has_battery,
            max_charge=limit,
            max_discharge=limit,
            modes=(SELF_USE, HOLD, CHARGE) if has_battery else (),
            note="Selling from the battery is not offered for this make. The inverter "
            "has no time limit on orders. If Home Assistant stops during one, choose "
            "the general mode in the SolarGo app."
            if has_battery
            else "No battery answered, so this inverter is only read.",
        )

    async def take(self) -> Reading:
        """Read the values."""
        unit, client = self.config.unit, self.client
        regs = await client.read(unit, 35105, 14)
        pv = self.whole("pv", *(kw(u32(regs, at)) for at in (0, 4, 8, 12)))
        meter = await self._get(36017, 10)
        grid = flip(kw(s32(meter, 8))) if meter else None
        battery = soc = None
        if self.found.has_battery:
            power = await client.read(unit, 35182, 3)
            level = await self._get(37007, 1)
            if power[2] not in {0, 0xFFFF}:  # else it is gone, not empty
                battery = flip(kw(s32(power)))
                soc = u16(level) if level else None
        load = None
        if None not in {pv, grid} and (
            battery is not None or not (self.found.has_battery or self.battery_silent)
        ):
            load = total(pv, grid, -(battery or 0.0))
        return Reading(pv=pv, grid=grid, battery=battery, soc=soc, load=load)

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order: the power first, so the mode never starts with an old one."""
        unit, client = self.config.unit, self.client
        if mode == SELF_USE:
            await self.release(
                partial(client.write_many, unit, ENERGY_W, [0]),
                partial(client.write, unit, ENERGY_MODE, OWN_WORK),
            )
            return
        power = min(watts, MOST_W) if mode == CHARGE else 0
        await client.write_many(unit, ENERGY_W, [power])
        await client.write(unit, ENERGY_MODE, DO_CHARGE)


DRIVER = Driver(
    key="goodwe",
    name="GoodWe hybrid",
    ports=(502,),
    units=(247,),
    hint=(
        "This needs a GoodWe network kit that speaks Modbus TCP, such as the WiFi and "
        "LAN kit of the second generation. Switch on Modbus TCP in the SolarGo app. "
        "No name or password is needed."
    ),
    link=GoodweLink,
)
