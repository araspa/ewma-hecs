# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Two connections to one inverter: which of them is used."""

from __future__ import annotations

from typing import Any

import pytest

from custom_components.hecs import links
from custom_components.hecs.link import Link, LinkConfig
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
