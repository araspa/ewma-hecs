# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Let these tests talk to the pretend inverters on this computer, and nothing else."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
import pytest_socket

from custom_components.hecs.link import finder, huawei

from .fake import Fake

Start = Callable[..., Awaitable[Fake]]


@pytest.fixture(autouse=True)
def only_this_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest_socket.enable_socket()
    pytest_socket.socket_allow_hosts([f"127.0.0.{i}" for i in range(1, 15)])
    monkeypatch.setattr(finder, "OPEN_S", 0.4)
    monkeypatch.setattr(finder, "SCAN_S", 0.4)
    monkeypatch.setattr(huawei.HuaweiLink, "settle", 0.01)


@pytest.fixture(autouse=True)
async def no_slow_debugging() -> None:
    """Debug mode records a call stack for every step, which upsets the short waits."""
    asyncio.get_running_loop().set_debug(False)


@pytest.fixture
async def start() -> AsyncIterator[Start]:
    fakes: list[Fake] = []

    async def go(fake: Fake, host: str = "127.0.0.1", port: int = 0) -> Fake:
        fakes.append(fake)
        return await fake.start(host, port)

    yield go
    for fake in fakes:
        await fake.stop()
