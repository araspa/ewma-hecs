# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Watch only and "nothing was written", checked in every way HECS can write."""

from __future__ import annotations

from typing import Any

from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant

from custom_components.hecs.core.planner import CHARGE

from .common import CHARGING, FLAT, MODE, NORMAL, House, at


def mode_action(option: str) -> list[dict[str, Any]]:
    """The owner's own action that sets the inverter to a mode."""
    return [
        {
            "action": "input_select.select_option",
            "target": {"entity_id": MODE},
            "data": {"option": option},
        }
    ]


async def test_tests_04_watch_only_runs_none_of_the_owners_actions(
    house: House,
) -> None:
    """Watch only never runs the owner's own inverter actions, whatever the plan."""
    house.freezer.move_to(at("2026-06-10T05:00"))
    house.soc, house.load = 15, 2.0
    await house.add_inverter()
    actions = {"self_use": mode_action(NORMAL), "charge": mode_action(CHARGING)}
    options = {"inverter": "custom", "inverter_actions": actions, "has_solar": False}
    await house.start({**options, "watch_only": True})
    await house.minutes(30)
    assert house.hub.data.action == CHARGE, "nothing to hold back proves nothing"
    assert house.sent() == []
    assert house.mode == NORMAL


async def test_tests_06_written_sees_every_action_but_the_harmless_ones(
    hass: HomeAssistant, house: House
) -> None:
    """A check that nothing was written must see any action on the house."""
    await house.start({"plan": FLAT})
    control = house.entity("switch", "control")
    house.calls.clear()
    heard = [
        ("switch.turn_on", {"entity_id": "switch.test_pump"}),
        ("script.turn_on", {"entity_id": "script.test_inverter"}),
        ("climate.set_hvac_mode", {"entity_id": "climate.test", "hvac_mode": "off"}),
        ("switch.turn_off", {"entity_id": [control, "switch.test_pump"]}),
        ("button.press", {}),
    ]
    harmless = [
        ("switch.turn_on", {"entity_id": control}),
        ("notify.phone", {"message": "Test"}),
        ("persistent_notification.create", {"message": "Test"}),
        ("weather.get_forecasts", {"entity_id": "weather.test"}),
        ("hecs.charge_battery", {}),
    ]
    for name, data in [*heard, *harmless]:
        domain, _, service = name.partition(".")
        event = {"domain": domain, "service": service, "service_data": data}
        hass.bus.async_fire(EVENT_CALL_SERVICE, event)
    await hass.async_block_till_done()
    assert house.written() == heard
    assert house.sent() == []  # why `written` exists
