# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An inverter setting that already holds is not written again."""

from __future__ import annotations

from dataclasses import replace

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.planner import CHARGE, HOLD, SELF_USE
from custom_components.hecs.inverters import InverterError

from .test_inverters import HOUSES, ORDER, Wires

HOLDING = replace(ORDER, mode=HOLD)  # the battery is at 47 %, so it is kept at 47 %
RELEASE = replace(ORDER, mode=SELF_USE)


@pytest.fixture
def home(hass: HomeAssistant) -> Wires:
    """Entities that write down what they are told."""
    return Wires(hass)


def report(home: Wires, **levels: str) -> None:
    """The inverter is read again and shows what it was told, or another level."""
    for entity_id, value in dict(home.heard).items():
        before = home.hass.states.get(entity_id)
        assert before is not None
        shown = levels.get(entity_id.partition(".")[2], f"{value}")
        home.hass.states.async_set(entity_id, shown, before.attributes)
    home.heard.clear()


@pytest.mark.parametrize(
    "key", ["deye", "goodwe", "foxess_modbus", "teslemetry", "enphase_envoy"]
)
async def test_platform_04_a_level_that_holds_is_not_written_again(
    home: Wires,
    key: str,
) -> None:
    """Orders are renewed all day, and a lasting setting may only take so many writes.

    A hold of 24 hours is renewed every 10 minutes: 144 times. The level stays 47 %,
    so after the first order there is nothing to change and the right number is 0.
    """
    inverter = home.build(key)
    await inverter.send(HOLDING)
    assert home.heard == HOUSES[key][1][HOLD]
    report(home)
    for _ in range(144):
        await inverter.send(HOLDING)
    assert home.heard == []


async def test_platform_04_victron_level_is_written_once(
    home: Wires,
) -> None:
    """The two powers of a hold are repeated, the lasting battery level is not."""
    inverter = home.build("victron_gx")
    await inverter.send(HOLDING)
    report(home)
    await inverter.send(HOLDING)
    assert home.heard == [("number.setpoint", 50), ("number.charge", 5000)]


async def test_platform_04_a_level_somebody_changed_is_put_back(
    home: Wires,
) -> None:
    """The renewed order still repairs a level that was changed on the inverter."""
    inverter = home.build("deye")
    await inverter.send(HOLDING)
    report(home, p2="20")
    await inverter.send(HOLDING)
    assert home.heard == [("number.p2", 47)]


async def test_platform_04_no_new_report_proves_nothing(
    home: Wires,
) -> None:
    """A level seen before the order was sent does not say that the order arrived."""
    inverter = home.build("deye")
    for entity_id in ("number.p1", "number.p2"):
        home.hass.states.async_set(entity_id, "47", {"min": 0, "max": 100, "step": 1})
    for _ in range(2):
        home.heard.clear()
        await inverter.send(HOLDING)
        assert home.heard[-2:] == [("number.p1", 47), ("number.p2", 47)]


@pytest.mark.parametrize("shown", ["unknown", "47"])
async def test_platform_04_an_assumed_or_unknown_level_proves_nothing(
    home: Wires,
    shown: str,
) -> None:
    """An entity that only repeats its last order has not read the inverter."""
    inverter = home.build("deye")
    await inverter.send(HOLDING)
    report(home)
    home.hass.states.async_set("number.p1", shown, {"assumed_state": True})
    await inverter.send(HOLDING)
    assert home.heard == [("number.p1", 47)]


async def test_platform_04_another_mode_in_between_writes_the_level(
    home: Wires,
) -> None:
    """Changing the mode can change the level too, so an older report is not enough."""
    inverter = home.build("goodwe")
    options = {"options": ["general", "eco_charge", "eco_discharge"]}
    await inverter.send(HOLDING)
    report(home)
    await inverter.send(replace(ORDER, mode=CHARGE))
    home.hass.states.async_set("select.mode", "eco_charge", options)
    home.heard.clear()
    await inverter.send(HOLDING)
    assert home.heard == [("select.mode", "general"), ("number.depth", 53)]


async def test_platform_04_a_level_that_was_refused_is_sent_again(
    home: Wires,
) -> None:
    """A write that failed is not counted as done."""
    inverter = home.build("deye")
    await inverter.send(HOLDING)
    report(home)
    later = replace(HOLDING, soc_now=52)
    home.failing = {"number.p2"}
    with pytest.raises(InverterError, match="Modbus timed out"):
        await inverter.send(later)
    report(home)
    home.failing = set()
    await inverter.send(later)
    assert ("number.p2", 52) in home.heard


async def test_platform_04_back_to_normal_is_always_written(
    home: Wires,
) -> None:
    """The way back to normal does not rely on what an entity shows."""
    inverter = home.build("deye")
    for _ in range(2):
        await inverter.send(RELEASE)
        assert home.heard[-2:] == [("number.p1", 10), ("number.p2", 10)]
        report(home)
