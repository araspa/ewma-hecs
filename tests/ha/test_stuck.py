# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A stuck sensor is told on Health and the phone, and changes nothing else."""

from __future__ import annotations

from math import sin

from homeassistant.core import HomeAssistant, ServiceCall

from .common import House

LOAD = "sensor.test_house_power"
WATTS = {"unit_of_measurement": "W", "device_class": "power"}
PHONE = "notify.test_phone"


async def _minutes(
    house: House, count: int, stuck: bool = False, start: int = 0
) -> int:
    """Live meters, a minute at a time. The house sensor may stand still."""
    for n in range(start, start + count):
        house.load = round(1.5 + sin(n / 11) + 0.001 * (n % 7), 3)
        house.pv = round(3.5 + sin(n / 47) + 0.001 * (n % 5), 3)
        shown = "412" if stuck else str(round(house.load * 1000))
        house.hass.states.async_set(LOAD, shown, WATTS, force_update=True)
        await house.tick(1, seconds=60)
    return start + count


async def _start(house: House) -> None:
    house.battery = 0.0
    house.hass.states.async_set(LOAD, "500", WATTS)
    await house.start(
        {
            "load_power": [LOAD],
            "notify": [PHONE],
            "alerts": ["health"],
            "push_topics": ["safety"],
            "quiet_start": "00:00",
            "quiet_end": "00:00",
        }
    )


async def test_a_stuck_house_sensor_is_told_once_and_cleared(
    hass: HomeAssistant, house: House
) -> None:
    got: list[str] = []

    async def hear(call: ServiceCall) -> None:
        got.append(call.data["message"])

    hass.services.async_register("notify", "test_phone", hear)
    await _start(house)
    n = await _minutes(house, 100)
    assert "stuck_power" not in house.hub.data.problems
    n = await _minutes(house, 115, stuck=True, start=n)
    assert "stuck_power" not in house.hub.data.problems
    n = await _minutes(house, 10, stuck=True, start=n)
    text = house.hub.data.problems["stuck_power"]
    assert "house power sensor" in text
    assert "412 W" in text
    n = await _minutes(house, 400, stuck=True, start=n)
    assert sum("412 W" in message for message in got) == 1
    await _minutes(house, 2, start=n)
    assert "stuck_power" not in house.hub.data.problems


async def test_the_warning_changes_no_plan_and_no_order(
    hass: HomeAssistant, house: House
) -> None:
    await _start(house)
    hub = house.hub
    hub.stuck.problems = lambda now, link: {}  # type: ignore[method-assign]
    await hub.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    before = (hub.data.action, hub.data.stage, [s.action for s in hub.data.plan.slots])
    written = house.written()
    hub.stuck.problems = lambda now, link: {"stuck_power": "Stuck."}  # type: ignore[method-assign]
    await hub.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hub.data.problems["stuck_power"] == "Stuck."
    after = (hub.data.action, hub.data.stage, [s.action for s in hub.data.plan.slots])
    assert after == before
    assert house.written() == written
