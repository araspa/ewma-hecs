# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Victron systems with a GX device, such as a Cerbo GX.

Where the facts come from:
- https://github.com/victronenergy/dbus_modbustcp (attributes.csv)
- https://www.victronenergy.com/live/ess:ess_mode_2_and_3
- https://github.com/evcc-io/evcc (MIT), victron-energy.yaml

Registers used, all on unit 100:
- 800 serial number, 808 to 816 solar on the AC side, 817 to 819 house, 820 to 822 grid
  (positive is buying), 840 battery voltage, 842 battery (positive is charging), 843
  charge level, 850 solar on the DC side.
- 2700 what the grid meter should show, 2702 most discharge in percent, 2704 most
  power the inverter may give to the house, 2902 kind of energy management.

Register 2702 only works while DVCC is off, and the ESS page says to use 2704 instead.
To hold the battery, both are set, so that it works with and without DVCC. 2704 counts
in steps of 10 W, so "no limit", which is -1 W inside the system, is rounded and reads as
0. That is why a zero is never taken to mean that the battery is already held.

Victron steers the grid meter, not the battery. An order for the battery is therefore
turned into a meter value from what the house and the sun do at that moment, and the
battery takes up the changes until the order is given again.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from typing import Any

from ..core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .base import Driver, Found, LinkError, ModbusLink, Reading, kw
from .modbus import RefusedError, s16, text, u16

SETPOINT, MOST_DISCHARGE, MOST_POWER, MANAGEMENT = 2700, 2702, 2704, 2902
USUAL_SETPOINT = 50  # W, as Victron ships it
FAR_OFF = 500  # W, more than anyone sets by hand
EXTERNAL = 3
NO_LIMIT = 0xFFFF  # any power below zero means that there is no limit


class VictronLink(ModbusLink):
    """One Victron system."""

    keeps = ("_before", "_sent", "_limit", "_power", "_blocked")
    _before: int | None = None  # the meter value to go back to
    _sent: int | None = None  # the meter value of the order that is on
    _limit = 100  # the discharge limit to go back to, in percent
    _power = NO_LIMIT  # the inverter power limit to go back to, as it was read
    _blocked: bool | None = None  # whether a hold set that limit to zero, if we know
    _been_away = False  # whether the owner had time to change things without us

    def restore(self, kept: Mapping[str, Any]) -> None:
        """Take over what an earlier connection kept."""
        super().restore(kept)
        self._been_away = True

    async def _get(self, address: int, count: int) -> list[int] | None:
        try:
            return await self.client.read(self.config.unit, address, count)
        except RefusedError:
            return None

    async def identify(self) -> Found | None:
        """Know it by its serial number, which is a network address."""
        regs = await self._get(800, 6)
        serial = text(regs) if regs else ""
        if not re.fullmatch(r"[0-9a-f]{12}", serial):
            return None
        battery = await self._get(840, 4)
        has_battery = battery is not None and u16(battery, 3) not in {None, 0}
        management = await self._get(MANAGEMENT, 1)
        managed = management is not None and management[0] in {1, 2}
        controlled = has_battery and managed
        if controlled:
            note = (
                "Victron steers the grid meter, so the battery power moves a little "
                "with what the house uses. This system has no time limit on orders. "
                "If Home Assistant stops during one, set the grid setpoint and the "
                "maximum inverter power back in the ESS menu."
            )
        elif management is not None and management[0] == EXTERNAL:
            note = "Another program controls this system, so it is only read."
        else:
            note = "ESS is not set up on this system, so it is only read."
        return Found(
            config=replace(self.config, serial=serial),
            model="Victron GX",
            has_battery=has_battery,
            modes=(SELF_USE, HOLD, CHARGE, EXPORT) if controlled else (),
            note=note,
        )

    async def take(self) -> Reading:
        """Read the values."""
        regs = await self.client.read(self.config.unit, 808, 15)
        battery = await self._get(840, 4)
        if battery and battery[0] == 0 and battery[3] == 0:
            battery = None  # no volts and no level: it is silent, not empty
        direct = await self._get(850, 1)
        return Reading(
            pv=self.whole(
                "pv",
                *(kw(u16(regs, at)) for at in range(9)),
                kw(u16(direct)) if direct else None,
            ),
            load=self.whole("load", *(kw(u16(regs, at)) for at in range(9, 12))),
            grid=self.whole("grid", *(kw(s16(regs, at)) for at in range(12, 15))),
            battery=kw(s16(battery, 2)) if battery else None,
            soc=u16(battery, 3) if battery else None,
        )

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order."""
        unit, client = self.config.unit, self.client
        regs = await client.read(unit, SETPOINT, 3)
        now = s16(regs) or 0
        if 0 < regs[2] <= 100:  # nothing means that the battery is held
            self._limit = regs[2]
        if self._been_away and now != self._sent and abs(now) <= FAR_OFF:
            self._before = None  # somebody set the meter value while we were away
        self._been_away = False
        if mode == SELF_USE:
            await self.release(
                partial(self._free_meter, now),
                self._free_power,
                partial(client.write, unit, MOST_DISCHARGE, self._limit),
            )
            return
        if mode == HOLD:
            await self._free_meter(now)
            await self._block_power()
            await client.write(unit, MOST_DISCHARGE, 0)
            return
        reading = await self.take()
        if reading.load is None:
            raise LinkError("The system does not say what the house uses")
        beyond = reading.load - (reading.pv or 0.0)
        if reading.pv is None and self._seen["pv"]:
            # Silent panels may still give power. What the house takes beyond the sun is
            # also what the grid and the battery give together.
            if reading.grid is None or reading.battery is None:
                raise LinkError("The system does not say what its solar panels give")
            beyond = reading.grid - reading.battery
        wanted = round(beyond * 1000) + (watts if mode == CHARGE else -watts)
        if self._before is None and abs(now) <= FAR_OFF:
            self._before = now
        await self._free_power()
        await client.write(unit, MOST_DISCHARGE, self._limit)
        self._sent = min(max(wanted, -32000), 32000)
        await client.write(unit, SETPOINT, self._sent)

    async def _free_meter(self, now: int) -> None:
        """Give back the meter value that an order changed."""
        if self._before is not None or abs(now) > FAR_OFF:
            back = USUAL_SETPOINT if self._before is None else self._before
            await self.client.write(self.config.unit, SETPOINT, back)
            self._before = self._sent = None

    async def _block_power(self) -> None:
        """Stop the inverter feeding the house from the battery, also with DVCC on."""
        now = await self._get(MOST_POWER, 1)
        if now is None:
            return  # an older GX device without this register
        if self._blocked and now[0] == 0:
            return
        # Noted before the write: its answer may get lost.
        earlier = self._blocked, self._power
        self._blocked, self._power = True, now[0] or self._power
        try:
            await self.client.write(self.config.unit, MOST_POWER, 0)
        except RefusedError:
            self._blocked, self._power = earlier

    async def _free_power(self) -> None:
        """Give back the inverter power limit that a hold took away.

        Zero reads the same for "stopped" and for "no limit", so the first order after
        a start also clears a zero that an earlier run may have left behind.
        """
        if self._blocked is False:
            return
        now = await self._get(MOST_POWER, 1)
        if (now is None and not self._blocked) or (now is not None and now[0]):
            # An older GX device without it, or somebody already gave a limit back.
            self._blocked, self._power = False, NO_LIMIT
            return
        try:
            await self.client.write(self.config.unit, MOST_POWER, self._power)
        except RefusedError:
            if self._blocked:  # the battery is still held, so say so and try again
                raise
            return  # only a guess: some systems read zero and take no limit at all
        self._blocked, self._power = False, NO_LIMIT


DRIVER = Driver(
    key="victron",
    name="Victron GX",
    ports=(502,),
    units=(100,),
    hint=(
        "On the GX device, open Settings, then Services or Integrations, and switch on "
        "Modbus TCP. No name or password is needed."
    ),
    link=VictronLink,
)
