# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A return to normal that is sent again, because one part of it was refused."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback

from custom_components.hecs.core.battery_control import BatteryControl
from custom_components.hecs.core.planner import HOLD, SELF_USE
from custom_components.hecs.inverters import InverterError

from .test_inverters import ORDER, Wires

HOLDING = replace(ORDER, mode=HOLD)  # the battery is at 47 %, so it is kept at 47 %
RELEASE = replace(ORDER, mode=SELF_USE)  # the lowest level of the owner is 10 %


class Home(Wires):
    """Entities that write down what they are told, and also what they refuse."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Listen to every action."""
        super().__init__(hass)
        self.asked: list[tuple[str, Any]] = []
        hass.bus.async_listen(EVENT_CALL_SERVICE, self._note)

    @callback
    def _note(self, event: Event) -> None:
        data = event.data["service_data"]
        value = data.get("value", data.get("option"))
        self.asked.append((data["entity_id"], value))

    def show(self, **states: str) -> None:
        """The integration reads the inverter, which gives these values."""
        for name, value in states.items():
            entity_id = name.replace("_", ".", 1)
            before = self.hass.states.get(entity_id)
            assert before is not None
            self.hass.states.async_set(entity_id, value, before.attributes)
        self.asked.clear()


@pytest.fixture
def home(hass: HomeAssistant) -> Home:
    """Somewhere to send orders."""
    return Home(hass)


async def refuse_the_second_level(home: Home) -> Any:
    """A hold of a Deye battery, let go while one of its two levels refuses."""
    inverter = home.build("deye")
    await inverter.send(HOLDING)
    home.show(
        select_c1="Disabled", select_c2="Disabled", number_p1="47", number_p2="47"
    )
    home.failing = {"number.p2"}
    with pytest.raises(InverterError, match="Modbus timed out"):
        await inverter.send(RELEASE)
    await home.hass.async_block_till_done()
    assert home.asked[-2:] == [("number.p1", 10), ("number.p2", 10)]
    return inverter


async def test_judge_08_a_level_that_was_taken_is_not_sent_all_day(home: Home) -> None:
    """While one part refuses, only that part is sent again.

    The way back is tried 5 times, a minute apart, and then every 10 minutes. In a day
    that is at 0, 1, 2, 3 and 4 minutes and (1439 - 4) / 10 = 143 times after that. The
    first of these 148 changes the level that works, so 147 are left, all for the other.
    """
    inverter = await refuse_the_second_level(home)
    control = BatteryControl(mode=HOLD, owned=True)
    assert control.want(0, SELF_USE, 0, 100, permitted=True)
    control.failed("Modbus timed out")
    home.show(number_p1="10", number_p2="47")
    for ts in range(60, 24 * 3600, 60):
        control.check(ts, 0, 0, 47)
        if control.want(ts, SELF_USE, 0, 100, permitted=True):
            with pytest.raises(InverterError, match="Modbus timed out"):
                await inverter.send(RELEASE)
            control.failed("Modbus timed out")
    await home.hass.async_block_till_done()
    assert [a for a in home.asked if a[0] == "number.p1"] == []
    assert home.asked == [("number.p2", 10)] * 147


@pytest.mark.parametrize(
    ("shown", "attributes"),
    [("47", {}), ("unknown", {}), ("10", {"assumed_state": True})],
    ids=["another_level", "unknown", "only_assumed"],
)
async def test_judge_08_a_level_the_inverter_did_not_keep_is_sent_again(
    home: Home, shown: str, attributes: dict[str, Any]
) -> None:
    """An answer without a fault is no proof: the inverter has to show the level."""
    inverter = await refuse_the_second_level(home)
    home.show(number_p2="47")
    home.hass.states.async_set("number.p1", shown, attributes)
    home.failing = set()
    await inverter.send(RELEASE)
    await home.hass.async_block_till_done()
    assert home.asked == [("number.p1", 10), ("number.p2", 10)]


async def test_judge_08_a_level_from_before_the_mode_changed_is_sent_again(
    home: Home,
) -> None:
    """A change of mode can change the level too, so it is set after that once more."""
    inverter = home.build("foxess_modbus")
    options = {"options": ["Disable", "Force Charge", "Force Discharge"]}
    await inverter.send(ORDER)
    home.hass.states.async_set("select.mode", "Force Charge", options)
    home.failing = {"select.mode"}
    with pytest.raises(InverterError, match="Modbus timed out"):
        await inverter.send(RELEASE)
    await home.hass.async_block_till_done()
    home.show(number_min_soc="10")
    home.failing = set()
    await inverter.send(RELEASE)
    await home.hass.async_block_till_done()
    assert home.asked == [("select.mode", "Disable"), ("number.min_soc", 10)]


async def test_judge_08_the_next_return_to_normal_is_sent_in_full(home: Home) -> None:
    """Only a second try leaves out what holds. A new return to normal sends it all."""
    inverter = await refuse_the_second_level(home)
    home.show(number_p1="10", number_p2="47")
    home.failing = set()
    await inverter.send(RELEASE)
    await home.hass.async_block_till_done()
    home.show(number_p1="10", number_p2="10")
    await inverter.send(RELEASE)
    await home.hass.async_block_till_done()
    assert home.asked[-2:] == [("number.p1", 10), ("number.p2", 10)]
