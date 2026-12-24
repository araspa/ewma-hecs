# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The way back to normal has to work, also when something else goes wrong."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from ipaddress import IPv4Network
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.script import DATA_NEW_SCRIPT_RUNS_NOT_ALLOWED

from custom_components.hecs import links
from custom_components.hecs.core.planner import CHARGE, HOLD, SELF_USE
from custom_components.hecs.inverters import Inverter, InverterError
from custom_components.hecs.link import LinkError, Reading, finder
from custom_components.hecs.links import Links, home_networks

from .test_inverters import ORDER, Wires
from .test_links import SAVED, Pretend

RELEASE = replace(ORDER, mode=SELF_USE)


class LibraryError(Exception):
    """What a library raises when its integration does not translate it."""


# ------------------------------------------------------------- hardware-01


@pytest.mark.parametrize("fault", [HomeAssistantError, LibraryError, TimeoutError])
async def test_hardware_01_release_goes_on_after_any_error(
    hass: HomeAssistant, fault: type[Exception]
) -> None:
    """Whatever kind of error one step gives, the other steps are sent and it is told."""
    wires = Wires(hass)
    inverter = wires.build("goodwe")

    async def broken(call: ServiceCall) -> None:
        raise fault("no answer from the inverter")

    hass.services.async_register("number", "set_value", broken)
    with pytest.raises(InverterError, match="no answer from the inverter"):
        await inverter.send(RELEASE)
    # GoodWe goes back with a depth and then the mode. Only the depth can fail here.
    assert wires.heard == [("select.mode", "general")]


async def test_hardware_01_release_goes_on_to_the_next_inverter() -> None:
    """An odd fault in one inverter must not leave the next one charging."""
    pair = Links({"links": [SAVED, {**SAVED, "host": "10.0.0.21"}]})
    odd, good = Pretend(), Pretend()
    odd.refuse = RuntimeError("a fault nobody expected")
    pair.links = [odd, good]
    with pytest.raises(LinkError, match="RuntimeError"):
        await pair.async_send(SELF_USE, 0, 80, 10, 20)
    assert good.sent == [(SELF_USE, 0, 80, 10, 20)]
