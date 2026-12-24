# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The way back to normal: a refused step, and an inverter that hangs."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import replace

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import inverters, links
from custom_components.hecs.core.planner import CHARGE, SELF_USE
from custom_components.hecs.inverters import InverterError
from custom_components.hecs.link import LinkError
from custom_components.hecs.links import Links

from .test_inverters import ORDER, Wires
from .test_links import SAVED, Pretend

RELEASE = replace(ORDER, mode=SELF_USE)


# ----------------------------------------------------------------- lead-28


@pytest.mark.parametrize("away", [False, True], ids=["refused", "not there"])
async def test_lead_28_a_failed_mode_is_not_followed_by_the_button(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, away: bool
) -> None:
    """The SolaX button sends the mode that is set, so after a failed step it stays off."""
    monkeypatch.setattr(inverters, "WAIT_AVAILABLE_S", 1)
    wires = Wires(hass)
    inverter = wires.build("solax")
    options = hass.states.get("select.mode")
    assert options is not None
    # The inverter is under a forced charge. The mode cannot be set back to Disabled.
    state = "unavailable" if away else "Enabled Battery Control"
    hass.states.async_set("select.mode", state, options.attributes)
    wires.failing.add("select.mode")
    with pytest.raises(InverterError):
        await inverter.send(RELEASE)
    assert wires.heard == []
    # Control: the next try works, and then the button sends Disabled.
    wires.failing.clear()
    hass.states.async_set("select.mode", "Enabled Battery Control", options.attributes)
    await inverter.send(RELEASE)
    assert wires.heard == [("select.mode", "Disabled"), ("button.trigger", None)]


# ----------------------------------------------------------------- lead-29


class Hanging(Pretend):
    """An inverter that takes the connection and then says nothing."""

    async def send(
        self, mode: str, kw: float, soc_target: float, soc_min: float, minutes: float
    ) -> None:
        """Never answer."""
        await asyncio.Event().wait()


def _house(*pretend: Pretend) -> Links:
    options = {
        "links": [{**SAVED, "host": f"10.0.0.{20 + i}"} for i in range(len(pretend))]
    }
    house = Links(options)
    house.links = list(pretend)
    return house


async def test_lead_29_silent_inverters_do_not_use_up_the_time_of_the_next(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every inverter that answers gets its release, also behind two that hang."""
    # The real times, a hundred times faster: 12 s for one inverter, 20 s for one try.
    monkeypatch.setattr(links, "READ_WITHIN_S", 0.12)
    good = Pretend()
    house = _house(Hanging(), Hanging(), good)
    with suppress(TimeoutError, LinkError):  # the two that hang are told either way
        async with asyncio.timeout(0.20):
            await house.async_send(SELF_USE, 0, 100, 10, 20)
    # One after another the third would start after 12 + 12 = 24 s, which is too late.
    assert good.sent == [(SELF_USE, 0, 100, 10, 20)]


async def test_lead_29_the_silent_inverter_is_still_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A release that one inverter did not take is not reported as done."""
    monkeypatch.setattr(links, "READ_WITHIN_S", 0.05)
    good = Pretend()
    house = _house(Hanging(), good)
    with pytest.raises(LinkError, match="took too long"):
        await house.async_send(CHARGE, 6, 90, 10, 20)
    # Two batteries of the same size: 6 kW is 3 kW each.
    assert good.sent == [(CHARGE, 3.0, 90, 10, 20)]


async def test_lead_29_the_first_fault_is_the_one_told() -> None:
    """With two faults the owner reads about the first inverter, as before."""
    first, second, good = Pretend(), Pretend(), Pretend()
    first.refuse, second.refuse = LinkError("one"), RuntimeError("two")
    with pytest.raises(LinkError, match="one"):
        await _house(first, second, good).async_send(SELF_USE, 0, 100, 10, 20)
    assert good.sent == [(SELF_USE, 0, 100, 10, 20)]
