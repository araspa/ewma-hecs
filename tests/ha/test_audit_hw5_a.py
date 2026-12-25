# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Two connections to one inverter, batteries without a size, and a slow way back."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import links
from custom_components.hecs.link import Link, LinkConfig, Reading
from custom_components.hecs.links import Links

from .test_audit_hw3_b import HOLDING, RELEASE, Home
from .test_links import SAVED, Pretend

# --------------------------------------------------------------- lead-140

OLD_PLACE, NEW_PLACE = "10.0.0.20", "10.0.0.77"
CONTROL = {**SAVED, "serial": "H34A00TEST0001"}
READ_ONLY = {**CONTROL, "modes": []}  # such as a port that wants a login


@pytest.mark.parametrize(
    ("first", "second", "used"),
    [
        pytest.param(CONTROL, READ_ONLY, OLD_PLACE, id="read_only_last"),
        pytest.param(READ_ONLY, CONTROL, NEW_PLACE, id="control_read_only_first"),
        pytest.param(CONTROL, CONTROL, NEW_PLACE, id="control_both_can"),
    ],
)
async def test_lead_140_a_read_only_address_does_not_take_control_away(
    monkeypatch: pytest.MonkeyPatch,
    first: dict[str, Any],
    second: dict[str, Any],
    used: str,
) -> None:
    """Of two addresses of one inverter, the one that can control the battery is used."""
    there = {OLD_PLACE: Pretend(), NEW_PLACE: Pretend()}

    async def open_link(config: LinkConfig) -> Link:
        return there[config.host]

    monkeypatch.setattr(links, "open_link", open_link)
    options = {"links": [first, {**second, "host": NEW_PLACE}]}
    assert links.controllable(options)
    house = Links(options)
    assert house.can("charge")
    await house.async_send("charge", 4.0, 90, 10, 30)
    # The whole 4 kW goes to one address, and nothing goes to the other.
    sent = {place: pretend.sent for place, pretend in there.items() if pretend.sent}
    assert sent == {used: [("charge", 4.0, 90, 10, 30)]}


def test_lead_140_of_two_read_only_addresses_the_last_one_counts() -> None:
    """An inverter that can only be read is still taken from its newest address."""
    last = {**READ_ONLY, "host": NEW_PLACE}
    assert links.inverters({"links": [READ_ONLY, last]}) == [last]


# --------------------------------------------------------------- lead-141


async def _level(*levels: float) -> tuple[float | None, str]:
    """The level of batteries that all do not say how big they are."""
    one = {**SAVED, "capacity": None}
    house = Links(
        {"links": [{**one, "host": f"10.0.0.{i}"} for i in range(len(levels))]}
    )
    house.links = [Pretend(Reading(battery=0.0, soc=level)) for level in levels]
    now = await house.async_read()
    assert now is not None
    assert now.battery == 0.0
    return now.soc, house.problem


@pytest.mark.parametrize(
    "levels", [(100.0, 0.0), (60.0, 49.0), (50.0, 50.0, 80.0)], ids=str
)
async def test_lead_141_batteries_of_unknown_size_far_apart_have_no_level(
    levels: tuple[float, ...],
) -> None:
    """Full and empty is 50 % for two equal ones, but 25 % for 10 and 30 kWh."""
    level, problem = await _level(*levels)
    assert level is None
    assert "do not say how big they are" in problem


@pytest.mark.parametrize(
    ("levels", "together"),
    [((60.0, 60.0), 60.0), ((60.0, 50.0), 55.0), ((48.0, 50.0, 52.0), 50.0)],
    ids=str,
)
async def test_lead_141_batteries_that_go_up_and_down_together_keep_their_level(
    levels: tuple[float, ...], together: float
) -> None:
    """Close together, the average is right to a few percent whatever the sizes are."""
    assert await _level(*levels) == (together, "")


# --------------------------------------------------------------- lead-142


async def _cut_off(home: Home, inverter: Any, order: Any) -> None:
    """Send an order that waits for an entity until the time is up."""
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.1):
            await inverter.send(order)
    await home.hass.async_block_till_done()


async def _slow_return(home: Home) -> Any:
    """A hold of a Deye battery, let go while one of its two levels is away."""
    inverter = home.build("deye")
    await inverter.send(HOLDING)
    home.show(
        select_c1="Disabled", select_c2="Disabled", number_p1="47", number_p2="47"
    )
    _away(home)
    await _cut_off(home, inverter, RELEASE)
    assert home.asked[-1] == ("number.p1", 10)
    return inverter


def _away(home: Home) -> None:
    second = home.hass.states.get("number.p2")
    assert second is not None
    home.hass.states.async_set("number.p2", "unavailable", second.attributes)


@pytest.mark.parametrize(
    ("shown", "again"),
    [
        pytest.param("10", [], id="holds"),
        pytest.param("47", [("number.p1", 10)], id="control_did_not_hold"),
    ],
)
async def test_lead_142_a_level_that_holds_is_left_alone_after_a_cut_off_return(
    hass: HomeAssistant, shown: str, again: list[tuple[str, Any]]
) -> None:
    """A way back that ran out of time does not write a level again that holds."""
    home = Home(hass)
    inverter = await _slow_return(home)
    home.show(number_p1=shown)
    await _cut_off(home, inverter, RELEASE)
    assert home.asked == again


async def test_lead_142_what_was_away_is_all_that_is_left_to_send(
    hass: HomeAssistant,
) -> None:
    """When the other level is back, only that one is written. After that all is new."""
    home = Home(hass)
    inverter = await _slow_return(home)
    home.show(number_p1="10", number_p2="47")
    await inverter.send(RELEASE)
    await hass.async_block_till_done()
    assert home.asked == [("number.p2", 10)]
    home.show(number_p1="10", number_p2="10")
    await inverter.send(RELEASE)
    await hass.async_block_till_done()
    assert home.asked == [("number.p1", 10), ("number.p2", 10)]


async def test_lead_142_a_cut_off_hold_does_not_shorten_the_way_back(
    hass: HomeAssistant,
) -> None:
    """Only a way back can be tried again. After a hold it is sent in full."""
    home = Home(hass)
    inverter = home.build("deye")
    _away(home)
    await _cut_off(home, inverter, replace(HOLDING, soc_now=10))
    assert home.asked[-1] == ("number.p1", 10)
    home.show(
        select_c1="Disabled", select_c2="Disabled", number_p1="10", number_p2="10"
    )
    await inverter.send(RELEASE)
    await hass.async_block_till_done()
    assert home.asked == [("number.p1", 10), ("number.p2", 10)]
