# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A pretend inverter: a small Modbus TCP server on this computer only."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import struct
from collections.abc import Callable
from typing import Any, Self


def words(text: str, count: int) -> list[int]:
    raw = text.encode().ljust(count * 2, b"\0")
    return list(struct.unpack(f">{count}H", raw))


def wide(value: int, *, low_first: bool = False) -> list[int]:
    high, low = value >> 16 & 0xFFFF, value & 0xFFFF
    return [low, high] if low_first else [high, low]


def real(value: float, *, low_first: bool = False) -> list[int]:
    return wide(struct.unpack(">I", struct.pack(">f", value))[0], low_first=low_first)


def near(value: int) -> int:
    return value & 0xFFFF


class Map(dict[int, int]):
    """Registers of one table."""

    def put(self, address: int, *values: int | list[int]) -> Self:
        flat: list[int] = []
        for v in values:
            flat += v if isinstance(v, list) else [v]
        self.update({address + i: v & 0xFFFF for i, v in enumerate(flat)})
        return self


class Unit:
    """One unit: its registers, and what it refuses."""

    def __init__(self, *, gaps: int | None = 0) -> None:
        self.holding = Map()
        self.input = Map()
        self.gaps = gaps  # what a register without a value reads as; None refuses
        self.no_write: dict[int, int] = {}  # address: code
        self.busy = 0  # answer this many reads with "busy"


class Fake:
    """One pretend device."""

    def __init__(self, units: dict[int, Unit], *, others: str = "refuse") -> None:
        self.units = units
        self.others = others  # unknown units: refuse, silent or drop
        self.writes: list[tuple[int, int, list[int]]] = []  # function, address, values
        self.log: list[tuple[int, int, int]] = []  # unit, function, address
        self.on_write: Callable[[int, list[int]], None] | None = None
        self.user = self.password = ""
        self.lock_writes = self.lock_reads = False
        self.connections = self.open = self.logins = 0
        self.drop_next = self.mute_next = self.late_next = 0
        self.host = "127.0.0.1"
        self.port = 0
        self.inside: set[asyncio.StreamWriter] = set()
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> Self:
        self.host = host
        self._server = await asyncio.start_server(self._serve, host, port)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def stop(self) -> None:
        assert self._server
        self._server.close()
        self.hang_up()
        await asyncio.sleep(0.01)

    def hang_up(self) -> None:
        for writer in list(self._writers):
            writer.close()

    @property
    def orders(self) -> list[tuple[int, list[int]]]:
        """What was written, without the sign of life."""
        return [(a, v) for _, a, v in self.writes if a != 49999]

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self.connections += 1
        self.open += 1
        self._writers.add(writer)
        state: dict[str, Any] = {}
        try:
            with contextlib.suppress(OSError, EOFError):
                await self._talk(reader, writer, state)
        finally:
            self.open -= 1
            self.inside.discard(writer)
            self._writers.discard(writer)
            writer.close()

    async def _talk(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        state: dict[str, Any],
    ) -> None:
        while True:
            head = await reader.readexactly(7)
            number, _, length, unit = struct.unpack(">HHHB", head)
            pdu = await reader.readexactly(length - 1)
            if self.drop_next:
                self.drop_next -= 1
                return
            if self.mute_next:
                self.mute_next -= 1
                continue
            answer = self._answer(writer, state, unit, pdu)
            if answer is None:
                continue
            if answer == b"":
                return
            if self.late_next:  # an answer to a question nobody asks any more
                self.late_next -= 1
                writer.write(struct.pack(">HHHB", number - 1, 0, 3, unit) + b"\x83\x02")
            writer.write(struct.pack(">HHHB", number, 0, len(answer) + 1, unit))
            writer.write(answer)
            await writer.drain()

    def _answer(
        self, writer: asyncio.StreamWriter, state: dict[str, Any], unit: int, pdu: bytes
    ) -> bytes | None:
        code = pdu[0]

        def refuse(why: int) -> bytes:
            return bytes([code | 0x80, why])

        if code == 0x41 and self.password:
            return self.login(writer, state, pdu)
        address = int.from_bytes(pdu[1:3])
        self.log.append((unit, code, address))
        box = self.units.get(unit)
        if box is None:
            return {"silent": None, "drop": b""}.get(self.others, refuse(11))
        inside = not self.password or writer in self.inside
        if code in {3, 4}:
            if self.lock_reads and not inside:
                return refuse(0x80)
            if box.busy:
                box.busy -= 1
                return refuse(6)
            table = box.holding if code == 3 else box.input
            count = int.from_bytes(pdu[3:5])
            places = range(address, address + count)
            values = [table.get(i, box.gaps) for i in places]
            if None in values or not any(i in table for i in places):
                return refuse(2)
            return struct.pack(f">BB{count}H", code, 2 * count, *values)
        if code in {6, 16}:
            if (self.lock_writes or self.lock_reads) and not inside:
                return refuse(0x80)
            raw = pdu[3:5] if code == 6 else pdu[6:]
            written = list(struct.unpack(f">{len(raw) // 2}H", raw))
            if address in box.no_write:
                return refuse(box.no_write[address])
            self.writes.append((code, address, written))
            box.holding.put(address, written)
            if self.on_write:
                self.on_write(address, written)
            return pdu[:5]
        return refuse(1)

    def login(
        self, writer: asyncio.StreamWriter, state: dict[str, Any], pdu: bytes
    ) -> bytes:
        key = hashlib.sha256(self.password.encode()).digest()
        if pdu[1] == 0x24:
            state["challenge"] = bytes(range(16))
            return bytes([0x41, 0x24, 0x11]) + state["challenge"] + b"\x01"
        theirs = pdu[3:19]
        size = pdu[19]
        user = pdu[20 : 20 + size].decode()
        proof = pdu[21 + size :]
        good = hmac.new(key, state["challenge"], hashlib.sha256).digest()
        ok = user == self.user and hmac.compare_digest(proof, good)
        self.logins += 1
        if ok:
            self.inside.add(writer)
        mac = hmac.new(key, theirs, hashlib.sha256).digest() if ok else b"\0" * 32
        return bytes([0x41, 0x25, 34, 0 if ok else 1, 32]) + mac
