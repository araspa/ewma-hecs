# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Inverters that follow the SunSpec standard: Fronius, SolarEdge, SMA and others.

The standard says how an inverter lists its own registers, so one driver reads many
makes. Only Fronius GEN24 hybrids are controlled: they are the ones whose storage
model is known to behave, and whose orders can run out by themselves.

Where the facts come from:
- https://sunspec.org/specifications/ (models 1, 101 to 113, 120, 124, 160, 201 to 214)
- https://github.com/evcc-io/evcc (MIT), fronius-gen24.yaml, solaredge-hybrid.yaml and
  sunspec-hybrid.yaml
- https://github.com/redpomodoro/fronius_modbus
- https://github.com/knackerbrot/fronius-modbus-control
- https://gist.github.com/mharizanov/7c4ffc87fa015fc8cd55be382637f2dc

Differences that matter:
- A Fronius meter has its own unit number, 200 or 240. Positive is buying.
- A SolarEdge meter sits in the inverter's own list. Positive is selling. Its battery
  is outside the standard, at 0xE140 and on, as floats with the low word first, and
  its solar value is what is left after the battery took its share.
- SMA answers as unit 126.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from functools import partial

from ..core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .base import (
    MOST_KWH,
    Driver,
    Found,
    LinkError,
    ModbusLink,
    Reading,
    flip,
    kw,
    percent,
    some,
    total,
)
from .modbus import RefusedError, SilentError, f32, s16, text, u16

MARK = [0x5375, 0x6E53]  # "SunS"
STARTS = (40000, 50000, 0)
MOST_MODELS = 60
LAST_HEAD = 0xFFFE  # the last address where the two registers before a model fit
METER_UNITS = (200, 240)
STRINGS = 160  # as long as there are direct current inputs

# Places inside the storage model, counted from its first register.
WCHAMAX, STORCTL, CHASTATE, OUT_RATE, IN_RATE, REVERT, GRID_OK = 2, 5, 8, 12, 13, 15, 17
RATE_SCALE = 25
LIMIT_CHARGE, LIMIT_DISCHARGE = 1, 2

Models = dict[int, tuple[int, int]]  # model number: address, length


def scaled(value: int | None, scale: int | None) -> float | None:
    """Apply a power of ten the inverter gives along with the value."""
    if value is None or scale is None or not -10 <= scale <= 10:
        return None
    return float(value * 10.0**scale)


class SunspecLink(ModbusLink):
    """One inverter that follows the standard."""

    keeps = ("_opened",)
    _models: Models
    _meter_unit: int | None = None
    _meter: Models
    _make: str = ""
    _revert: bool = True
    _opened: bool = False  # whether an order of ours allowed charging from the grid

    async def _walk(self, unit: int) -> Models | None:
        """List the models a unit has. None when it does not follow the standard."""
        for start in STARTS:
            try:
                if await self.client.read(unit, start, 2) != MARK:
                    continue
                at, models = start + 2, Models()
                for _ in range(MOST_MODELS):
                    number, length = await self.client.read(unit, at, 2)
                    if number == 0xFFFF or not length:
                        break
                    models.setdefault(number, (at, length))
                    at += length + 2
                    if at > LAST_HEAD:
                        break  # the lengths are nonsense: there are no more registers
            except RefusedError:
                continue
            return models
        return None

    async def _model(
        self, number: int, count: int, *, meter: bool = False
    ) -> list[int]:
        """Read the first registers of a model."""
        models = self._meter if meter else self._models
        unit = self._meter_unit if meter else self.config.unit
        at, length = models[number]
        if count > length + 2 and number != STRINGS:
            raise LinkError("The inverter describes itself in a way we do not know")
        return await self.client.read(unit or 0, at, min(count, length + 2))

    def _is(self, make: str) -> bool:
        return self._make.lower().startswith(make)

    @staticmethod
    def _first(models: Models, numbers: Sequence[int]) -> int | None:
        return next((n for n in numbers if n in models), None)

    async def identify(self) -> Found | None:
        """Know it by the mark the standard asks for."""
        models = await self._walk(self.config.unit)
        if not models or 1 not in models:
            return None
        if self._first(models, (101, 102, 103, 111, 112, 113)) is None:
            return None  # a meter or a battery on its own
        self._models = models
        regs = await self._model(1, 66)
        self._make = text(regs[2:18])
        model = text(regs[18:34])
        await self._find_meter()
        battery = await self._battery_facts()
        controlled = 124 in models and self._is("fronius") and battery[0]
        return Found(
            config=replace(self.config, serial=text(regs[50:66])),
            model=model
            if model.lower().startswith(self._make.lower().split(" ")[0] or "?")
            else f"{self._make} {model}".strip(),
            has_battery=battery[0],
            capacity=battery[1],
            max_charge=battery[2],
            max_discharge=battery[3],
            modes=(SELF_USE, HOLD, CHARGE, EXPORT) if controlled else (),
            note=self._note(has_battery=battery[0], controlled=controlled),
        )

    def _note(self, *, has_battery: bool, controlled: bool) -> str:
        notes = []
        if controlled:
            notes.append(
                "Every order runs out by itself."
                if self._revert
                else "This inverter has no time limit on orders, so one stays until we "
                "change it."
            )
            notes.append(
                "Allow control by Modbus and charging from the grid in the "
                "inverter's own web page first."
            )
        elif has_battery:
            notes.append("The battery of this make can be read but not controlled.")
        if self._meter_unit is None:
            notes.append(
                "No power meter answered, so what you buy and sell is not known."
            )
        return " ".join(notes)

    async def _find_meter(self) -> None:
        meters = (201, 202, 203, 204, 211, 212, 213, 214)
        if self._meter_unit is None:  # one that was found before is only silent now
            self._meter = {}
        if self._first(self._models, meters):
            self._meter, self._meter_unit = self._models, self.config.unit
            return
        if not self._is("fronius"):
            return
        for unit in METER_UNITS:
            try:
                found = await self._walk(unit)
            except SilentError:
                continue
            if found and self._first(found, meters):
                self._meter, self._meter_unit = found, unit
                return

    async def _battery_facts(
        self,
    ) -> tuple[bool, float | None, float | None, float | None]:
        """Say whether there is a battery, its size, and how fast it can go."""
        if self._is("solaredge"):
            try:
                regs = await self.client.read(self.config.unit, 0xE142, 6)
            except RefusedError:
                return False, None, None, None
            size, charge, discharge = (
                f32(regs, at, low_first=True) for at in (0, 2, 4)
            )
            if not size or size <= 0:
                return False, None, None, None
            return (
                True,
                some(size / 1000, MOST_KWH),
                some(kw(charge)),
                some(kw(discharge)),
            )
        if 124 not in self._models:
            return False, None, None, None
        regs = await self._model(124, 26)
        most = kw(scaled(u16(regs, WCHAMAX), s16(regs, 18)))
        level = scaled(u16(regs, CHASTATE), s16(regs, 22))
        there = bool(most) and level is not None
        if there:  # a silent battery does not say whether orders have a time limit
            self._revert = u16(regs, REVERT) is not None
        size = None
        if there and 120 in self._models:
            rating = await self._model(120, 28)
            size = kw(scaled(u16(rating, 19), s16(rating, 20)))
        return there, some(size, MOST_KWH), some(most), some(most)

    async def take(self) -> Reading:
        """Read the values."""
        output, direct = await self._inverter()
        grid = await self._grid()
        pv, battery, soc = output if direct is None else direct, None, None
        if self._is("solaredge") and self.found.has_battery:
            regs = await self.client.read(self.config.unit, 0xE174, 18)
            battery = kw(f32(regs, 0, low_first=True))
            soc = f32(regs, 16, low_first=True)
            if soc == 0 and not (await self._battery_facts())[0]:
                battery = soc = None  # it has no size any more: silent, not empty
            pv = None if direct is None or battery is None else direct + battery
        elif self.found.has_battery:
            pv, battery = await self._strings()
            regs = await self._model(124, 26)
            soc = scaled(u16(regs, CHASTATE), s16(regs, 22))
            if not scaled(u16(regs, WCHAMAX), s16(regs, 18)):
                battery = soc = None  # no greatest power any more: silent, not empty
        elif self.battery_silent and self._is("solaredge"):
            pv = None  # its solar value is what the battery left over
        elif self.battery_silent or (self._is("fronius") and 124 in self._models):
            # The direct current also holds what a battery gives without a word.
            solar, flow = await self._strings()
            if self.battery_silent or flow:
                pv = solar
        return Reading(
            pv=pv,
            grid=grid,
            battery=battery,
            soc=percent(soc),
            load=None if output is None or grid is None else output + grid,
        )

    async def _inverter(self) -> tuple[float | None, float | None]:
        """Read the power at the inverter and its direct current side."""
        whole = self._first(self._models, (101, 102, 103))
        if whole:
            regs = await self._model(whole, 34)
            return (
                kw(scaled(s16(regs, 14), s16(regs, 15))),
                kw(scaled(s16(regs, 31), s16(regs, 32))),
            )
        regs = await self._model(self._first(self._models, (111, 112, 113)) or 111, 40)
        return kw(f32(regs, 22)), kw(f32(regs, 38))

    async def _grid(self) -> float | None:
        if self._meter_unit is None:
            return None
        whole = self._first(self._meter, (201, 202, 203, 204))
        if whole:
            regs = await self._model(whole, 24, meter=True)
            power = kw(scaled(s16(regs, 18), s16(regs, 22)))
        else:
            number = self._first(self._meter, (211, 212, 213, 214)) or 211
            power = kw(f32(await self._model(number, 30, meter=True), 28))
        return flip(power) if self._is("solaredge") else power

    async def _strings(self) -> tuple[float | None, float | None]:
        """Read solar and battery from the list of direct current inputs."""
        if STRINGS not in self._models:
            return None, None
        regs = await self._model(STRINGS, 110)
        scale = s16(regs, 4)
        solar: list[float | None] = []
        flows: list[float | None] = []  # of the battery, positive when charging
        for at in range(10, len(regs) - 19, 20):
            name = text(regs[at + 1 : at + 9]).lower()
            power = kw(scaled(u16(regs, at + 11), scale))
            if "stcha" in name:
                flows.append(power)
            elif "stdis" in name:
                flows.append(flip(power))
            else:
                solar.append(power)
        battery = None if None in flows else total(*flows)
        return self.whole("pv", *solar), battery

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order: the limits first, the switch that uses them last."""
        regs = await self._model(124, 26)
        at = self._models[124][0]
        scale = s16(regs, RATE_SCALE)
        most = scaled(u16(regs, WCHAMAX), s16(regs, 18))
        # A rate is one signed 16 bit register, so 100 percent must fit in 32767. With a
        # scale below -2 it would not, and the write would wrap into a wrong rate.
        full = 100 * 10**-scale if scale is not None and -2 <= scale <= 0 else None
        if u16(regs, GRID_OK) == 0:
            self._opened = mode == CHARGE  # only this order opens it, just below
        if mode == SELF_USE:
            # The switch alone ends both limits, so an unknown rate or a refused one must
            # not keep the battery from being given back.
            back = [(STORCTL, 0)]
            if full is not None:
                back = [(IN_RATE, full), (OUT_RATE, full), *back]
            if self._opened:
                back.append((GRID_OK, 0))
            await self.release(
                *(
                    partial(self.client.write, self.config.unit, at + p, v)
                    for p, v in back
                )
            )
            self._opened = False
            return
        if full is None or not most:
            raise LinkError("The inverter does not say how fast its battery may go")
        part = round(min(watts / most, 1) * full)
        # Rates are in percent of the most the battery can do. A limit below nothing
        # on one direction forces the other one.
        rate_in, rate_out, control = {
            HOLD: (full, 0, LIMIT_DISCHARGE),
            CHARGE: (full, -part, LIMIT_DISCHARGE),
            EXPORT: (-part, full, LIMIT_CHARGE),
        }[mode]
        steps = [(IN_RATE, rate_in), (OUT_RATE, rate_out)]
        if mode == EXPORT:
            steps.reverse()
        if mode == CHARGE:
            steps.insert(0, (GRID_OK, 1))
        if self._revert:
            steps.append((REVERT, min(max(round(minutes * 60), 60), 0xFFFE)))
        for place, value in [*steps, (STORCTL, control)]:
            await self.client.write(self.config.unit, at + place, value)


DRIVER = Driver(
    key="sunspec",
    name="Fronius, SolarEdge, SMA and other SunSpec inverters",
    ports=(502, 1502),
    units=(1, 126),
    hint=(
        "Modbus is switched on in the settings of the inverter. Fronius: open the web "
        "page of the inverter, then Communication, Modbus, choose TCP as server, and "
        "allow inverter control. SolarEdge: your installer switches on Modbus TCP in "
        "the SetApp app. SMA: switch on the Modbus TCP server in the web page of the "
        "inverter. No name or password is needed for Modbus itself."
    ),
    link=SunspecLink,
)
