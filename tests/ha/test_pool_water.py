# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Pool water temperature: longer filtering on warm days, shorter on cold ones."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .common import House, at
from .test_loads import PUMP, add_pump, pump

WATER = "sensor.test_pool_water"


async def run(hass: HomeAssistant, house: House, water: str, **data: object) -> None:
    """The pump runs on sun for a while with the water at this temperature."""
    await add_pump(house)
    old = house.report

    def report(seconds: float = 0.0) -> None:
        old(seconds)
        hass.states.async_set(WATER, water, {"unit_of_measurement": "°C"})

    house.report = report  # type: ignore[method-assign]
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(parts=[pump(daily_minutes=240, **data)])
    await house.control()
    await house.minutes(15)
    assert hass.states.is_state(PUMP, "on")


def status(house: House) -> dict[str, object]:
    return house.attributes("sensor", "pump_load_status")


async def test_warm_water_runs_longer(hass: HomeAssistant, house: House) -> None:
    await run(hass, house, "30", water_temp=WATER)
    assert status(house)["water_temperature"] == 30
    assert status(house)["run_time_today_min"] == 480
    assert house.hub.loads["pump"].control.spec.daily_minutes == 480


async def test_cold_water_runs_shorter(hass: HomeAssistant, house: House) -> None:
    await run(hass, house, "10", water_temp=WATER)
    assert status(house)["run_time_today_min"] == 120


async def test_unknown_water_keeps_your_time(hass: HomeAssistant, house: House) -> None:
    await run(hass, house, "unavailable", water_temp=WATER)
    assert status(house)["water_temperature"] is None
    assert status(house)["run_time_today_min"] == 240


async def test_no_probe_changes_nothing(hass: HomeAssistant, house: House) -> None:
    """A pump set up before this option keeps its time and its plain status."""
    await run(hass, house, "30")
    assert "water_temperature" not in status(house)
    assert house.hub.loads["pump"].control.spec.daily_minutes == 240


async def test_the_water_survives_a_restart(hass: HomeAssistant, house: House) -> None:
    await run(hass, house, "30", water_temp=WATER)
    assert house.entry
    await hass.config_entries.async_reload(house.entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert status(house)["water_temperature"] == 30
    assert status(house)["run_time_today_min"] == 480
