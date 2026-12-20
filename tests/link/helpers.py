# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Short ways to say what the tests do."""

from __future__ import annotations

from typing import Any

from custom_components.hecs.link import Link, LinkConfig, Reading, open_link

from .fake import Fake


def to(fake: Fake, driver: str = "auto", **more: Any) -> LinkConfig:
    return LinkConfig(driver, fake.host, fake.port, **more)


async def connect(fake: Fake, driver: str = "auto", **more: Any) -> Link:
    return await open_link(to(fake, driver, **more))


async def say(link: Link, mode: str, kw: float = 0.0, minutes: float = 20) -> None:
    await link.send(mode, kw, 100, 10, minutes)


def reading(pv: Any, grid: Any, battery: Any, soc: Any, load: Any) -> Reading:
    return Reading(pv=pv, grid=grid, battery=battery, soc=soc, load=load)
