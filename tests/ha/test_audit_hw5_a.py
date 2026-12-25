# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Two connections to one inverter, and batteries without a size."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs import links
from custom_components.hecs.link import Link, LinkConfig, Reading
from custom_components.hecs.links import Links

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
