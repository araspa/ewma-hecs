# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Who may give HECS an order."""

from __future__ import annotations

import contextlib
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockUser

from .common import (
    CHARGE_POWER,
    CHARGING,
    FLAT,
    FRONIUS,
    MODE,
    NORMAL,
    House,
    at,
    part,
)
from .test_cars import CAR, SWITCH, Charger
from .test_loads import PUMP, device, pump


async def person(hass: HomeAssistant, group: str) -> Context:
    """What Home Assistant hands on when somebody in this group runs an action."""
    found = await hass.auth.async_get_group(group)
    assert found is not None
    return Context(user_id=MockUser(groups=[found]).add_to_hass(hass).id)


async def ask(house: House, action: str, who: Context, data: dict[str, Any]) -> None:
    """Run one HECS action as somebody, and let the house act on it."""
    await house.hass.services.async_call(
        "hecs", action, data, blocking=True, context=who
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)


# ------------------------------------------------------------ who may command


async def ready_to_charge(house: House) -> None:
    """Control is on, one flat price, so nothing charges unless somebody asks."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.minutes(3)
    assert house.mode == NORMAL
    house.calls.clear()


async def test_security_01_a_person_who_may_only_look_cannot_charge(
    house: House,
) -> None:
    """Somebody Home Assistant lets look, but not control, never moves the battery."""
    await ready_to_charge(house)
    looker = await person(house.hass, "system-read-only")
    with contextlib.suppress(Unauthorized):
        await ask(house, "charge_battery", looker, {"target": 90, "power": 3})
    await house.minutes(3)
    assert house.written() == []
    assert house.mode == NORMAL


@pytest.mark.parametrize("group", ["system-admin", "system-users", None])
async def test_security_01_control_people_and_automations_still_charge(
    house: House, group: str | None
) -> None:
    """An administrator, a normal user and an automation can all still ask."""
    await ready_to_charge(house)
    who = await person(house.hass, group) if group else Context()
    await ask(house, "charge_battery", who, {"target": 90, "power": 3})
    await house.minutes(3)
    # 3 kW is 3000 W.
    assert house.written() == [
        ("input_select.select_option", {"entity_id": MODE, "option": CHARGING}),
        ("input_number.set_value", {"entity_id": CHARGE_POWER, "value": 3000}),
    ]


async def everything(house: House) -> dict[str, dict[str, Any]]:
    """A house with a car and a pump, and an order for each action that changes it."""
    charger = Charger(house)
    amps = {"min": 5, "max": 32, "step": 1, "initial": 32}
    hass = house.hass
    switches: dict[str, Any] = {"test_charger": {}, "test_pump": {}}
    for domain, helpers in (
        ("input_boolean", switches),
        ("input_number", {"test_amps": amps}),
    ):
        assert await async_setup_component(hass, domain, {domain: helpers})
    house.freezer.move_to(at("2026-06-10T20:00"))
    charger.soc, house.soc = 50.0, 100
    parts = [part("car", "car", "Test car", CAR), pump()]
    await house.start({"plan": FLAT}, parts)
    await house.control()
    await house.minutes(3)
    house.calls.clear()
    return {
        "set_event": {"price": 2.0, "hours": 48},
        "clear_events": {},
        "charge_battery": {"target": 90, "by": "2026-06-11T06:00:00"},
        "charge_car": {"device_id": device(house, "car"), "target": 90},
        "run_load": {"device_id": device(house, "pump"), "minutes": 60},
        "back_to_auto": {},
    }


async def test_security_01_every_order_is_checked(house: House) -> None:
    """Each action that changes something is refused like HECS's own buttons are."""
    orders = await everything(house)
    hub, looker = house.hub, await person(house.hass, "system-read-only")
    # Home Assistant itself guards the button that does the same as an action.
    with pytest.raises(Unauthorized):
        await house.hass.services.async_call(
            "button",
            "press",
            {"entity_id": house.entity("button", "back_to_auto")},
            blocking=True,
            context=looker,
        )
    evening = (at("2026-06-10T21:00"), at("2026-06-10T22:00"), 1.5)
    hub.set_event(*evening)
    allowed = []
    for action, data in orders.items():
        with contextlib.suppress(Unauthorized):
            await ask(house, action, looker, data)
            allowed.append(action)
    await house.minutes(3)
    assert allowed == []
    assert hub.tariff.events == [evening]
    assert hub.foresight.once is None
    assert house.written() == []


async def test_security_01_the_same_orders_work_for_a_normal_user(
    house: House,
) -> None:
    """The six orders are good ones: somebody who may control gets every one."""
    orders = await everything(house)
    user = await person(house.hass, "system-users")
    for action, data in orders.items():
        if action != "back_to_auto":  # it would take the others back
            await ask(house, action, user, data)
    await house.minutes(3)
    on = [d["entity_id"] for n, d in house.sent() if n == "input_boolean.turn_on"]
    assert sorted(on) == [SWITCH, PUMP]
    assert house.hub.foresight.once is not None
    await ask(house, "back_to_auto", user, {})
    assert house.hub.foresight.once is None


async def test_security_01_looking_stays_allowed(house: House) -> None:
    """An action that only answers is still there for somebody who may only look."""
    await house.start()
    looker = await person(house.hass, "system-read-only")
    answer = await house.hass.services.async_call(
        "hecs",
        "best_time",
        {"minutes": 60, "power": 1},
        blocking=True,
        context=looker,
        return_response=True,
    )
    assert answer
    assert "start" in answer


async def test_security_01_a_removed_hecs_is_named(house: House) -> None:
    """With HECS removed an administrator hears that, not that they lack the right."""
    entry = await house.start()
    boss = await person(house.hass, "system-admin")
    await house.hass.config_entries.async_remove(entry.entry_id)
    with pytest.raises(ServiceValidationError, match="HECS is not running"):
        await ask(house, "back_to_auto", boss, {})
