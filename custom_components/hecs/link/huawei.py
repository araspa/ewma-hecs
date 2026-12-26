# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Huawei SUN2000 inverters with a LUNA2000 or LG battery. Sold as iStore too.

An iStore inverter is a Huawei one with another badge, so both work the same way.

There are two ways in. The network dongle listens on port 502 without a login. The
inverter itself listens on port 6607, on its own WiFi or on the home network, and
wants the installer login before it accepts an order. Both serve only one or two
programs at a time.

Where the facts come from. Only the protocol was taken from the first one, which is
under the AGPL; no code was copied:
- https://github.com/wlcrs/huawei-solar-lib
- https://github.com/wlcrs/huawei_solar, its README: slave id 1 on a dongle, 0 on
  the inverter's own network
- https://github.com/evcc-io/evcc (MIT), huawei-sun2000-hybrid.yaml
- https://www.solarquotes.com.au/inverters/istore-review.html
- https://community.home-assistant.io/t/731997
- https://perthsolarwarehouse.com.au/istore-inverter-battery-perth

Registers used, all holding, high word first:
- 30000 model, 30015 serial number, 30073 rated power.
- 32064 solar, 32080 power at the inverter, 37100 meter state, 37113 meter (positive
  is selling), 37000 battery state, 37046 and 37048 most it can charge and discharge,
  37758 size, 37760 charge level, 37765 battery (positive is charging).
- 47000 battery make, 47087 charging from the grid allowed.
- 47077 most discharge power, 47083 minutes, 47100 forced charge or discharge, 47246
  how it ends, 47247 and 47249 forced power.
- 49999 keeps a login alive.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import replace
from functools import partial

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
from .modbus import DENIED, ModbusClient, RefusedError, s32, split32, text, u16, u32

DONGLE_PORT = 502
LOGIN_PORT = 6607

LOGIN = 0x41
ASK_CHALLENGE = 0x24
ANSWER_CHALLENGE = 0x25
# One byte gives the length of our answer: a challenge (16), a proof (32), the length of
# the name, the length of the proof, and the name itself.
LONGEST_NAME = 0xFF - 16 - 32 - 2

MOST_DISCHARGE = 47077
MINUTES = 47083
FORCE = 47100
ENDS_BY = 47246
FORCE_CHARGE_W = 47247
FORCE_DISCHARGE_W = 47249
STAY_LOGGED_IN = 49999

STOP, FORCE_CHARGE, FORCE_DISCHARGE = 0, 1, 2


def digest(password: str, challenge: bytes) -> bytes:
    """Prove to know the password without sending it."""
    key = hashlib.sha256(password.encode()).digest()
    return hmac.new(key, challenge, hashlib.sha256).digest()


async def log_in(client: ModbusClient, unit: int, user: str, password: str) -> None:
    """Log in. Both sides prove that they know the password."""
    name = user.encode()
    if len(name) > LONGEST_NAME:
        raise LinkAuthError("This name is too long for the inverter")
    try:
        asked = await client.request(unit, LOGIN, bytes([ASK_CHALLENGE, 1, 0]))
        if len(asked) < 18 or asked[0] != ASK_CHALLENGE:
            raise LinkError("The inverter did not offer a login")
        theirs = asked[2:18]
        ours = secrets.token_bytes(16)
        proof = digest(password, theirs)
        body = ours + bytes([len(name)]) + name + bytes([len(proof)]) + proof
        answer = await client.request(
            unit, LOGIN, bytes([ANSWER_CHALLENGE, len(body)]) + body
        )
    except RefusedError as err:
        raise LinkAuthError("The inverter refused this name and password") from err
    if len(answer) < 3 or answer[0] != ANSWER_CHALLENGE or answer[2] != 0:
        raise LinkAuthError("The inverter refused this name and password")
    theirs = answer[4 : 4 + answer[3]] if len(answer) > 3 else b""
    if not hmac.compare_digest(theirs, digest(password, ours)):
        raise LinkAuthError("The inverter could not prove that it knows the password")


class HuaweiLink(ModbusLink):
    """One Huawei or iStore inverter."""

    settle = 1.5  # it ignores what is sent sooner
    keeps = ("_before",)

    _logged_in = False
    _before: int | None = None  # the discharge limit to go back to

    async def login(self) -> None:
        """Log in when the owner gave a name and a password."""
        self._logged_in = False
        config = self.config
        if config.port != DONGLE_PORT and config.user and config.password:
            await log_in(self.client, config.unit, config.user, config.password)
            self._logged_in = True

    async def identify(self) -> Found | None:
        """Know it by its model name."""
        unit = self.config.unit
        locked = self.config.port == LOGIN_PORT and not self._logged_in
        try:
            regs = await self.client.read(unit, 30000, 25)
        except RefusedError as err:
            if locked and err.code == DENIED:
                return Found(self.config, "Huawei or iStore inverter", needs_login=True)
            return None
        model = text(regs[:15])
        if not model.upper().startswith(("SUN2000", "SUN5000", "IS-", "ISTORE")):
            return None
        make = await self._one(47000)
        has_battery = make in {1, 2} or (await self._one(37000)) in {1, 2, 3, 4}
        capacity = charge = discharge = None
        if has_battery:
            capacity = some(_div(await self._two(37758)), MOST_KWH)
            charge = some(_div(await self._two(37046)))
            discharge = some(_div(await self._two(37048)))
        return Found(
            config=replace(self.config, serial=text(regs[15:25])),
            model=model if model.upper().startswith("IS") else f"Huawei {model}",
            needs_login=locked,
            has_battery=has_battery,
            capacity=capacity,
            max_charge=charge,
            max_discharge=discharge,
            modes=(SELF_USE, HOLD, CHARGE, EXPORT)
            if has_battery and not locked
            else (),
            note=await self._note(has_battery=has_battery, locked=locked),
        )

    async def _note(self, *, has_battery: bool, locked: bool) -> str:
        if not has_battery:
            return "No battery answered, so this inverter is only read."
        if locked:
            return "Without the installer login it can be read but not controlled."
        notes = [
            "Charging and selling run out by themselves. Holding the battery is a "
            "saved setting that stays until we change it back."
        ]
        if await self._one(47087) == 0:
            notes.append(
                "Charging from the grid is switched off in the inverter. Switch on "
                "Charge from grid in its app, or the battery only fills from solar."
            )
        if await self._one(37100) != 1:
            notes.append(
                "No power meter answered, so what you buy and sell is not known."
            )
        return " ".join(notes)

    async def _one(self, address: int) -> int | None:
        try:
            return u16(await self.client.read(self.config.unit, address, 1))
        except RefusedError:
            return None

    async def _two(self, address: int) -> int | None:
        try:
            return u32(await self.client.read(self.config.unit, address, 2))
        except RefusedError:
            return None

    async def limits(self) -> tuple[float | None, float | None]:
        """Ask again: a cold, full or sleeping battery allows less for a while."""
        charge = some(_div(await self._two(37046)))
        discharge = some(_div(await self._two(37048)))
        return charge or self.found.max_charge, discharge or self.found.max_discharge

    async def take(self) -> Reading:
        """Read the values."""
        unit = self.config.unit
        if self._logged_in:
            try:
                await self.client.write(unit, STAY_LOGGED_IN, 1)
            except RefusedError as err:
                if err.code == DENIED:
                    await self.login()
        regs = await self.client.read(unit, 32064, 18)
        pv, inverter = kw(s32(regs, 0)), kw(s32(regs, 16))
        soc = battery = grid = None
        if self.found.has_battery:
            regs = await self.client.read(unit, 37760, 7)
            level = u16(regs, 0)
            soc = None if level is None else level / 10
            battery = kw(s32(regs, 5))
            if level == 0 and await self._one(37000) == 0:
                battery = soc = None  # it is offline, not empty
        if await self._one(37100) == 1:
            grid = flip(kw(s32(await self.client.read(unit, 37113, 2))))
        return Reading(
            pv=pv,
            grid=grid,
            battery=battery,
            soc=soc,
            load=None if inverter is None or grid is None else inverter + grid,
        )

    async def order(
        self, mode: str, watts: int, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Give an order, logging in again when the login has run out."""
        try:
            await self._order(mode, watts, minutes)
        except RefusedError as err:
            if not self.config.password:
                if err.code == DENIED:
                    raise LinkAuthError(
                        "The inverter wants the installer login before it takes orders"
                    ) from err
                raise
            await self.login()
            await self._order(mode, watts, minutes)

    async def _order(self, mode: str, watts: int, minutes: float) -> None:
        unit, client = self.config.unit, self.client
        if mode == SELF_USE:
            await self.release(
                partial(client.write, unit, FORCE, STOP),
                partial(self._limit, hold=False),
            )
            return
        if mode == HOLD:
            await client.write(unit, FORCE, STOP)
            await self._limit(hold=True)
            return
        await self._limit(hold=False)
        charging = mode == CHARGE
        power = FORCE_CHARGE_W if charging else FORCE_DISCHARGE_W
        await client.write_many(unit, power, split32(watts))
        await client.write(unit, MINUTES, min(max(round(minutes), 1), 1440))
        await client.write(unit, ENDS_BY, 0)  # by time, not by charge level
        await client.write(unit, FORCE, FORCE_CHARGE if charging else FORCE_DISCHARGE)

    async def _limit(self, *, hold: bool) -> None:
        """Stop the battery from discharging, or give it back what it had."""
        now = await self._two(MOST_DISCHARGE)
        if hold:
            if now is None:
                raise LinkError(
                    "The inverter does not say how fast its battery may discharge, so "
                    "the battery cannot be held"
                )
            if now:
                self._before = now
                await self.client.write_many(self.config.unit, MOST_DISCHARGE, [0, 0])
        elif now == 0:
            back = self._before or await self._usual()
            if not back:
                raise LinkError(
                    "The inverter does not say how fast its battery may discharge. Set "
                    "the maximum discharge power in its app"
                )
            await self.client.write_many(
                self.config.unit, MOST_DISCHARGE, split32(back)
            )

    async def _usual(self) -> int | None:
        """Say in watts what the battery could do at set-up, or more if it can now.

        What it allows now is not used on its own. A cold battery allows less for a
        while, and as a saved setting that would stay when it is warm again.
        """
        if not self.set_up_kw:
            return None
        return round(max(self.set_up_kw, (await self.limits())[1] or 0) * 1000)


def _div(value: int | None) -> float | None:
    return None if value is None else value / 1000


DRIVER = Driver(
    key="huawei",
    name="Huawei and iStore",
    ports=(DONGLE_PORT, LOGIN_PORT),
    login=True,
    units=(1, 0),  # the dongle says 1, the inverter's own network often says 0
    hint=(
        "Use the installer login of the inverter, not the login of the cloud app. "
        "Your installer chose its password when the system was set up, so ask them if "
        "you do not have it. In the FusionSolar or iStore app, connect to the "
        "inverter itself, open Settings, then Communication configuration, and allow "
        "the local connection. Only one program can be connected at a time, so close "
        "the app before you try."
    ),
    link=HuaweiLink,
)
