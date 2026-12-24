# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a restart must not lose: the owner's own discharge limit."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest

from custom_components.hecs import links
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import Link, LinkConfig, Reading
from custom_components.hecs.link.modbus import INPUT
from custom_components.hecs.link.sungrow import SungrowLink

from .common import FLAT, House
from .test_audit_coord_life import crash, start_again, stop
from .test_links import HYBRID, direct

# ----------------------------------------------------------------- hardware-03

FOUND = replace(HYBRID, config=LinkConfig("sungrow", "10.0.0.20", 502, 1))
LIMIT = 33047  # the most the battery may give, in steps of 10 W
OWNERS = 300  # 3 kW, and the battery can do 5 kW


class Registers:
    """A Sungrow inverter in memory: 30 percent full, and the house uses 0.5 kW."""

    connected = True

    def __init__(self) -> None:
        """The owner set the limit in the app of the inverter."""
        self.holding = {LIMIT: OWNERS}
        self.limits: list[int] = []  # every limit that HECS wrote
        values = [0] * 24
        values[7] = 500
        values[9:11] = [0x10000 - 500, 0xFFFF]  # buying is negative here
        values[22] = 300
        self.inputs = dict(enumerate(values, 13000)) | {5016: 0, 5017: 0}

    async def read(self, _unit: int, address: int, count: int, kind: int = 3) -> Any:
        """Answer like the real client."""
        source = self.inputs if kind == INPUT else self.holding
        return [source[address + i] for i in range(count)]

    async def write(self, _unit: int, address: int, value: int) -> None:
        """Take a value over."""
        self.holding[address] = value
        if address == LIMIT:
            self.limits.append(value)

    async def close(self) -> None:
        """Nothing is open."""


@pytest.fixture
def registers(monkeypatch: pytest.MonkeyPatch) -> Registers:
    """Every connection reaches this inverter, with the real Sungrow driver."""
    inverter = Registers()
    client: Any = inverter

    async def open_link(config: LinkConfig) -> Link:
        link = SungrowLink(client, config)
        link.found = FOUND
        return link

    monkeypatch.setattr(links, "open_link", open_link)
    return inverter


async def held(house: House, registers: Registers, minutes: float) -> None:
    """HECS keeps the battery at its reserve for some minutes."""
    saved = links.to_option(FOUND, Reading(pv=0, grid=0.5, battery=0, soc=30, load=0.5))
    options = direct(links=[saved], inverter="direct", plan=FLAT)
    await house.start(options)
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.minutes(minutes)
    assert house.hub.battery.mode == "hold"
    assert registers.holding[LIMIT] == 1


async def power_cut(
    house: House, storage: dict[str, Any], registers: Registers
) -> None:
    """Nothing is given back or saved: the inverter and the disk stay as they were."""
    left = dict(registers.holding)
    await crash(house, storage)
    registers.holding = left
    registers.limits.clear()


@pytest.mark.parametrize("power_cuts", [0, 1, 2])
async def test_hardware_03_the_owners_limit_outlasts_a_crash(
    house: House, hass_storage: dict[str, Any], registers: Registers, power_cuts: int
) -> None:
    """After a hold that a crash cut off, the owner gets 3 kW back and not 5 kW."""
    await held(house, registers, 12)
    for _ in range(power_cuts):
        await power_cut(house, hass_storage, registers)
        await start_again(house)
        await house.minutes(12)
        assert registers.holding[LIMIT] == 1
    await house.control(on=False)
    await house.minutes(2)
    assert registers.holding[LIMIT] == OWNERS


async def test_hardware_03_a_limit_set_by_hand_meanwhile_stays(
    house: House, hass_storage: dict[str, Any], registers: Registers
) -> None:
    """The owner sets 4.2 kW while HECS is down: the older 3 kW is never written."""
    await held(house, registers, 12)
    await power_cut(house, hass_storage, registers)
    registers.holding[LIMIT] = 420
    await start_again(house)
    await house.control(on=False)
    await house.minutes(2)
    assert registers.holding[LIMIT] == 420
    assert OWNERS not in registers.limits


@pytest.mark.parametrize("saved", [None, "odd", {"sungrow:10.0.0.20:502:1": 5}])
async def test_hardware_03_a_file_without_the_limits_still_loads(
    house: House, hass_storage: dict[str, Any], registers: Registers, saved: Any
) -> None:
    """A file of an older version, or a damaged one, only lacks the limits."""
    await held(house, registers, 12)
    assert house.entry
    key = f"{DOMAIN}.{house.entry.entry_id}"
    await stop(house)
    data = deepcopy(hass_storage[key])
    data["data"].pop("links", None)
    if saved is not None:
        data["data"]["links"] = saved
    hass_storage[key] = data
    await start_again(house)
    assert house.hub.reserve_soc == 40
    assert house.hub.links.kept() == {}
