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


# ------------------------------------------------------------- hardware-02


async def test_hardware_02_release_starts_with_what_answers(
    hass: HomeAssistant,
) -> None:
    """Waiting for an entity that is away must not hold up the ones that answer."""
    wires = Wires(hass)
    inverter = wires.build("sigen")
    normal = [
        ("number.charge", 5),
        ("number.discharge", 4),
        ("select.mode", "Maximum Self Consumption"),
        ("switch.remote", "off"),
    ]
    await inverter.send(RELEASE)
    assert wires.heard == normal, "with everything there, the order stays as it was"
    wires.heard.clear()
    hass.states.async_set("switch.remote", "on")
    hass.states.async_set("number.charge", "unavailable")
    # The time for one try runs out long before the entity is back.
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await inverter.send(RELEASE)
    assert wires.heard == normal[1:]


async def test_hardware_02_a_button_waits_for_its_setting(hass: HomeAssistant) -> None:
    """The SolaX button sends the mode. Before the mode is set it would send the old one."""
    wires = Wires(hass)
    inverter = wires.build("solax")
    hass.states.async_set("select.mode", "unavailable")
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.2):
            await inverter.send(RELEASE)
    assert wires.heard == []


# ------------------------------------------------------------- hardware-04


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (
            SELF_USE,
            [
                ("switch.grid_charging", "off"),
                ("select.mode", "self_consumption"),
                ("number.reserve", 10),
            ],
        ),
        (
            HOLD,
            [
                ("switch.grid_charging", "off"),
                ("select.mode", "self_consumption"),
                ("number.reserve", 47),
            ],
        ),
    ],
)
async def test_hardware_04_an_old_state_does_not_hide_the_last_order(
    hass: HomeAssistant, mode: str, expected: list[tuple[str, Any]]
) -> None:
    """A state from before the last order is no proof that a step is already done."""
    wires = Wires(hass)
    inverter = wires.build("enphase_envoy")
    options = {"options": ["backup", "self_consumption"]}
    hass.states.async_set("switch.grid_charging", "off")
    hass.states.async_set("select.mode", "self_consumption", options)
    await inverter.send(ORDER)
    assert ("switch.grid_charging", "on") in wires.heard
    assert ("select.mode", "backup") in wires.heard
    wires.heard.clear()
    # The integration has not asked the battery since, so the states are still the old.
    await inverter.send(replace(ORDER, mode=mode))
    assert wires.heard == expected
    wires.heard.clear()
    # Now they are what HECS asked for last, so there is no need to say it again.
    await inverter.send(replace(ORDER, mode=mode))
    assert wires.heard == expected[2:]


# ------------------------------------------------------------- hardware-05

NORMAL = {
    "action": "select.select_option",
    "data": {"entity_id": "select.mine", "option": "normal"},
}


def _own(hass: HomeAssistant, *steps: dict[str, Any]) -> Inverter:
    return Inverter(hass, "custom", {}, {CHARGE: [NORMAL], SELF_USE: list(steps)})


@pytest.mark.parametrize(
    "early",
    [
        {"stop": "The inverter is not there", "error": True},
        {"condition": "template", "value_template": "{{ false }}"},
        {
            "wait_template": "{{ false }}",
            "timeout": {"milliseconds": 10},
            "continue_on_timeout": False,
        },
    ],
    ids=["stop with an error", "condition", "wait"],
)
async def test_hardware_05_own_actions_that_break_off_are_a_fault(
    hass: HomeAssistant, early: dict[str, Any]
) -> None:
    """Actions that break off before the end have not given the battery back."""
    wires = Wires(hass)
    with pytest.raises(InverterError, match="stopped before the end"):
        await _own(hass, early, NORMAL).send(RELEASE)
    assert wires.heard == []


async def test_hardware_05_own_actions_that_may_not_start_are_a_fault(
    hass: HomeAssistant,
) -> None:
    """Home Assistant starts no actions at the very end. Then nothing was given back."""
    wires = Wires(hass)
    hass.data[DATA_NEW_SCRIPT_RUNS_NOT_ALLOWED] = None
    with pytest.raises(InverterError, match="stopped before the end"):
        await _own(hass, NORMAL).send(RELEASE)
    assert wires.heard == []


async def test_hardware_05_own_actions_may_end_or_skip_on_purpose(
    hass: HomeAssistant,
) -> None:
    """A plain stop, and a step that is skipped with if and then, are not a fault."""
    wires = Wires(hass)
    never = {"condition": "template", "value_template": "{{ false }}"}
    skip = {"if": [never], "then": [{"stop": "Not today", "error": True}]}
    await _own(hass, skip, NORMAL, {"stop": "Done"}).send(RELEASE)
    assert wires.heard == [("select.mine", "normal")]
