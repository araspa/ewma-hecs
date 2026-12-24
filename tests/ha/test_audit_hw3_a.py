# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Inverters that do not say everything, and one that is saved twice."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import links
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import Link, LinkConfig, LinkError, Reading
from custom_components.hecs.links import Links

from .test_config_flow import (  # noqa: F401 - two of them are fixtures
    BASE,
    HYBRID,
    Network,
    _do_not_start,
    network,
    settings,
    start,
)
from .test_links import SAVED, Pretend

# SAVED is a battery of 10 kWh that takes 5 kW and gives 5 kW.
SECOND = {**SAVED, "host": "10.0.0.21"}
ROOF = {**SECOND, "modes": [], "reads": ["pv"]} | dict.fromkeys(
    ("capacity", "max_charge", "max_discharge")
)
KEYS = ("capacity", "max_charge", "max_discharge")


@pytest.mark.parametrize(
    ("second", "filled"),
    [
        pytest.param({**SECOND, "max_charge": None}, (20.0, None, 10.0), id="charge"),
        pytest.param(
            {**SECOND, "max_discharge": None}, (20.0, 10.0, None), id="discharge"
        ),
        pytest.param({**SECOND, "capacity": None}, (None, 10.0, 10.0), id="size"),
        pytest.param(
            {**SECOND, "modes": [], "max_charge": None},
            (20.0, None, 10.0),
            id="read_only",
        ),
        pytest.param(SECOND, (20.0, 10.0, 10.0), id="control_both_say_all"),
        pytest.param(ROOF, (10.0, 5.0, 5.0), id="control_only_one_battery"),
    ],
)
async def test_gaplink_04_no_total_when_one_battery_does_not_say(
    hass: HomeAssistant,
    place: str,
    second: dict[str, Any],
    filled: tuple[float | None, ...],
) -> None:
    """A figure of only some batteries is not offered as the figure of all of them."""
    options = {key: value for key, value in BASE.items() if key not in KEYS}
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options={**options, "links": [SAVED, second]}
    )
    entry.add_to_hass(hass)
    walk = await (await settings(hass, entry)).choose("init", "battery")
    offered = walk.offered()
    assert tuple(offered.get(key) for key in KEYS) == filled


# -------------------------------------------------------------------- gaplink-02

SERIAL = "H34A00TEST0001"
OLD = {**SAVED, "serial": SERIAL}
NEW = {**OLD, "host": "10.0.0.77"}
OTHER = {**NEW, "serial": "H34A00TEST0002"}
UNNAMED = {**NEW, "serial": ""}


@pytest.fixture
def house(monkeypatch: pytest.MonkeyPatch) -> dict[str, Pretend]:
    """What answers at each address: solar 2 kW, battery 1 kW, 60 %."""
    there = {"10.0.0.20": Pretend(), "10.0.0.77": Pretend()}

    async def open_link(config: LinkConfig) -> Link:
        return there[config.host]

    monkeypatch.setattr(links, "open_link", open_link)
    return there


@pytest.mark.parametrize(
    ("saved", "solar", "battery"),
    [
        pytest.param([OLD, NEW], 2.0, 1.0, id="same_serial"),
        pytest.param([OLD, OTHER], 4.0, 2.0, id="control_two_serials"),
        pytest.param(
            [{**OLD, "serial": ""}, UNNAMED], 4.0, 2.0, id="control_no_serials"
        ),
    ],
)
async def test_gaplink_02_one_inverter_at_two_addresses_counts_once(
    house: dict[str, Pretend],
    saved: list[dict[str, Any]],
    solar: float,
    battery: float,
) -> None:
    """A dongle and the port of the same inverter are not two inverters."""
    reading = await Links({"links": saved}).async_read()
    assert reading is not None
    assert (reading.pv, reading.battery) == (solar, battery)


async def test_gaplink_02_an_inverter_that_moved_is_not_waited_for(
    house: dict[str, Pretend],
) -> None:
    """After a new address the old one is silent for good. Nothing is lost with it."""
    house["10.0.0.20"].reading = LinkError("nobody there")
    both = Links({"links": [OLD, NEW]})
    # One inverter, so the use of the house that it gives is right as well.
    assert await both.async_read() == Reading(
        pv=2.0, grid=-0.5, battery=1.0, soc=60.0, load=0.5
    )
    assert both.problem == ""


@pytest.mark.parametrize(
    ("second", "old", "new"),
    [
        pytest.param(NEW, [], [("charge", 4.0, 90, 10, 30)], id="same_serial"),
        pytest.param(
            OTHER,
            [("charge", 2.0, 90, 10, 30)],
            [("charge", 2.0, 90, 10, 30)],
            id="control_two_serials",
        ),
    ],
)
async def test_gaplink_02_the_order_is_not_cut_in_two(
    house: dict[str, Pretend],
    second: dict[str, Any],
    old: list[tuple[Any, ...]],
    new: list[tuple[Any, ...]],
) -> None:
    """The one battery gets the whole 4 kW, not two orders of 2 kW."""
    await Links({"links": [OLD, second]}).async_send("charge", 4.0, 90, 10, 30)
    assert house["10.0.0.20"].sent == old
    assert house["10.0.0.77"].sent == new


@pytest.mark.parametrize(
    ("serial", "size", "power"),
    [
        pytest.param(SERIAL, 11.6, 5.0, id="same_serial"),
        pytest.param("H34A00TEST0002", 23.2, 10.0, id="control_two_serials"),
    ],
)
async def test_gaplink_02_a_second_search_does_not_double_the_battery(
    hass: HomeAssistant,
    place: str,
    network: Network,  # noqa: F811 - the fixture
    serial: str,
    size: float,
    power: float,
) -> None:
    """Found again at another address: still one battery of 11.6 kWh."""
    at = replace(HYBRID.config, serial=SERIAL)
    network.found = [replace(HYBRID, config=at)]
    walk = await (await (await start(hass)).choose("connect", "scan")).wait()
    await walk.answer("devices")
    network.found = [
        replace(HYBRID, config=replace(at, host="10.0.0.77", serial=serial))
    ]
    await (await walk.choose("connect", "scan")).wait()
    await walk.answer("devices")
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    offered = walk.offered()
    assert tuple(offered.get(key) for key in KEYS) == (size, power, power)
