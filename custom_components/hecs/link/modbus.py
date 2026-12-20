# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A small Modbus TCP client: just what reading and steering an inverter needs."""

from __future__ import annotations

import asyncio
import contextlib
import math
import struct
from collections.abc import Sequence

from .base import LinkError

HOLDING = 3
INPUT = 4
WRITE_ONE = 6
WRITE_MANY = 16

# What a device says when it is busy for a moment rather than unwilling.
BUSY_CODES = frozenset({4, 5, 6})
DENIED = 0x80  # not a standard code: some makers use it for "log in first"

_REASONS = {
    1: "it does not know this request",
    2: "it does not have this value",
    3: "it did not accept this value",
    4: "it could not do this",
    5: "it is still working on it",
    6: "it is busy",
    10: "the adapter could not reach the inverter",
    11: "the inverter behind the adapter did not answer",
    DENIED: "it wants a login first",
}


class RefusedError(LinkError):
    """The device answered, and the answer was no."""

    def __init__(self, code: int) -> None:
        """Remember the code."""
        self.code = code
        reason = _REASONS.get(code, f"error {code}")
        super().__init__(f"The inverter refused: {reason}")


class SilentError(LinkError):
    """The device did not answer in time."""


class LostError(LinkError):
    """The connection is gone, or could not be made."""


class ModbusClient:
    """One connection. Requests are sent one at a time."""

    def __init__(self, host: str, port: int, timeout: float = 3.0) -> None:
        """Nothing is opened yet."""
        self.host = host
        self.port = port
        self.timeout = timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._number = 0
        self._lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        """Whether there is a connection that has not failed yet."""
        return (
            self._writer is not None
            and not self._writer.is_closing()
            and self._reader is not None
            and not self._reader.at_eof()
        )

    async def connect(self) -> None:
        """Open the connection, closing any earlier one."""
        await self.close()
        try:
            async with asyncio.timeout(self.timeout):
                self._reader, self._writer = await asyncio.open_connection(
                    self.host, self.port
                )
        except TimeoutError as err:
            raise LostError("Nothing answered at this address") from err
        except (OSError, UnicodeError) as err:  # the name may not even be a name
            raise LostError("Could not connect to this address") from err

    def drop(self) -> None:
        """Let go of the connection at once."""
        writer, self._reader, self._writer = self._writer, None, None
        if writer is not None:
            writer.close()

    async def close(self) -> None:
        """Let go of the connection and wait until it is closed."""
        writer = self._writer
        self.drop()
        if writer is not None:
            with contextlib.suppress(OSError, TimeoutError):
                async with asyncio.timeout(1):
                    await writer.wait_closed()

    async def request(
        self, unit: int, function: int, payload: bytes, *, wait: float | None = None
    ) -> bytes:
        """Send one request and return what follows the function code."""
        async with self._lock:
            reader, writer = self._reader, self._writer
            if reader is None or writer is None:
                raise LostError("There is no connection to the inverter")
            self._number = self._number % 0xFFFF + 1
            number = self._number
            head = struct.pack(
                ">HHHBB", number, 0, len(payload) + 2, unit & 0xFF, function
            )
            try:
                async with asyncio.timeout(wait or self.timeout):
                    writer.write(head + payload)
                    await writer.drain()
                    while True:
                        answer = await self._frame(reader)
                        if answer[0] == number:
                            break  # anything else is a late answer to an old request
            except TimeoutError as err:
                raise SilentError("The inverter did not answer in time") from err
            except (OSError, EOFError) as err:
                self.drop()
                raise LostError("The inverter closed the connection") from err
            body = answer[1]
        if body[0] == function | 0x80 and len(body) > 1:
            raise RefusedError(body[1])
        if body[0] != function:
            raise LinkError("The inverter gave an answer that makes no sense")
        return body[1:]

    async def _frame(self, reader: asyncio.StreamReader) -> tuple[int, bytes]:
        head = await reader.readexactly(6)
        try:
            number, protocol, length = struct.unpack(">HHH", head)
            if protocol != 0 or not 3 <= length <= 260:
                raise OSError("not Modbus")  # noqa: TRY301 - handled just below
            return number, (await reader.readexactly(length))[1:]
        except BaseException:  # stopped half way: what follows cannot be trusted
            self.drop()
            raise

    async def read(
        self, unit: int, address: int, count: int, kind: int = HOLDING
    ) -> list[int]:
        """Read registers. A device that is busy is asked again shortly."""
        for pause in (0.2, 0.5, None):
            try:
                data = await self.request(
                    unit, kind, struct.pack(">HH", address, count)
                )
            except RefusedError as err:
                if pause is None or err.code not in BUSY_CODES:
                    raise
                await asyncio.sleep(pause)
                continue
            if len(data) != 1 + 2 * count or data[0] != 2 * count:
                raise LinkError("The inverter gave an answer that makes no sense")
            return list(struct.unpack(f">{count}H", data[1:]))
        raise AssertionError  # pragma: no cover - the last round returns or raises

    async def write(self, unit: int, address: int, value: int) -> None:
        """Write one register."""
        payload = struct.pack(">HH", address, value & 0xFFFF)
        await self.request(unit, WRITE_ONE, payload)

    async def write_many(self, unit: int, address: int, values: Sequence[int]) -> None:
        """Write several registers in one go."""
        payload = struct.pack(
            f">HHB{len(values)}H",
            address,
            len(values),
            2 * len(values),
            *(v & 0xFFFF for v in values),
        )
        await self.request(unit, WRITE_MANY, payload)


# ---- What registers mean -----------------------------------------------------
# Every maker marks "there is nothing here" with the extreme values of a type.


def u16(regs: Sequence[int], at: int = 0) -> int | None:
    """Give an unsigned value of one register."""
    return None if regs[at] == 0xFFFF else regs[at]


def s16(regs: Sequence[int], at: int = 0) -> int | None:
    """Give a signed value of one register."""
    value = regs[at]
    if value in {0x7FFF, 0x8000}:
        return None
    return value - 0x10000 if value > 0x7FFF else value


def _raw32(regs: Sequence[int], at: int, *, low_first: bool) -> int:
    first, second = regs[at], regs[at + 1]
    return second << 16 | first if low_first else first << 16 | second


def u32(regs: Sequence[int], at: int = 0, *, low_first: bool = False) -> int | None:
    """Give an unsigned value of two registers."""
    value = _raw32(regs, at, low_first=low_first)
    return None if value in {0xFFFFFFFF, 0x7FFFFFFF, 0x80000000} else value


def s32(regs: Sequence[int], at: int = 0, *, low_first: bool = False) -> int | None:
    """Give a signed value of two registers."""
    value = _raw32(regs, at, low_first=low_first)
    if value in {0x7FFFFFFF, 0x80000000}:
        return None
    return value - (1 << 32) if value > 0x7FFFFFFF else value


def f32(regs: Sequence[int], at: int = 0, *, low_first: bool = False) -> float | None:
    """Give a floating point value of two registers."""
    raw = struct.pack(">I", _raw32(regs, at, low_first=low_first))
    value: float = struct.unpack(">f", raw)[0]
    return value if math.isfinite(value) and abs(value) < 1e30 else None


def text(regs: Sequence[int]) -> str:
    """Give the text in a row of registers, without what is not text."""
    raw = struct.pack(f">{len(regs)}H", *regs).split(b"\0")[0]
    return "".join(chr(b) for b in raw if 32 <= b < 127).strip()


def split32(value: int, *, low_first: bool = False) -> list[int]:
    """Put a value, signed or not, into two registers."""
    high, low = value >> 16 & 0xFFFF, value & 0xFFFF
    return [low, high] if low_first else [high, low]
