# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The paid figure follows the meter's own energy counters."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import detect, readings

from .common import House
from .test_config_flow import GRID, meters, start

BOUGHT = "sensor.meter_bought"
SOLD = "sensor.meter_sold"
FLAT = {"plan_type": "flat", "base_rate": 0.30, "export_rate": 0.05, "windows": []}
METERS = {"grid_bought": [BOUGHT], "grid_sold": [SOLD], "plan": FLAT}


def show(hass: HomeAssistant, name: str, kwh: float, unit: str = "kWh") -> None:
    """Let the meter report, also when the number is the same."""
    value = kwh * {"Wh": 1000, "kWh": 1, "MWh": 0.001}[unit]
    hass.states.async_set(
        name,
        f"{value:.0f}" if unit == "Wh" else f"{value:.3f}",
        {
            "unit_of_measurement": unit,
            "device_class": "energy",
            "state_class": "total_increasing",
        },
        force_update=True,
    )


async def run(
    hass: HomeAssistant, house: House, minutes: int, real_kw: float, start: float = 500
) -> float:
    """The power sensor says 1 kW. The counters say what really came in."""
    total = start
    for _ in range(minutes * 6):
        total += real_kw / 360
        show(hass, BOUGHT, total, "Wh")
        show(hass, SOLD, 20.0)
        await house.tick(1, 10)
    return total - start


def _bought(house: House) -> float:
    return sum(r.grid_in for r in house.hub.ledger.rows.values())


async def test_what_was_paid_is_what_the_meter_counted(
    hass: HomeAssistant, house: House
) -> None:
    """The readings say 1 kW, the meter counted 0.8. The bill is the meter's."""
    house.load, house.battery = 1.0, 0.0
    show(hass, BOUGHT, 500, "Wh")
    show(hass, SOLD, 20.0)
    await house.start(METERS)
    real = await run(hass, house, 30, 0.8)
    assert _bought(house) == pytest.approx(real, abs=0.01)
    cost = sum(r.cost for r in house.hub.ledger.rows.values())
    assert cost == pytest.approx(real * 0.30, abs=0.003)
    assert house.hub.counters["grid_bought"].used


async def test_without_counters_the_readings_are_used(
    hass: HomeAssistant, house: House
) -> None:
    """Nothing changes for a home that chooses none."""
    house.load, house.battery = 1.0, 0.0
    await house.start({"plan": FLAT})
    await house.minutes(30)
    assert _bought(house) == pytest.approx(0.5, abs=0.01)
    assert not house.hub.counters["grid_bought"].used


async def test_a_counter_that_goes_away_and_comes_back(
    hass: HomeAssistant, house: House
) -> None:
    """While it is away the readings count, and the way back books nothing twice."""
    house.load, house.battery = 1.0, 0.0
    show(hass, BOUGHT, 500, "Wh")
    show(hass, SOLD, 20.0)
    await house.start(METERS)
    await run(hass, house, 10, 1.0)
    hass.states.async_set(BOUGHT, "unavailable")
    await house.tick(60, 10)
    await run(hass, house, 10, 1.0, start=500.334)
    assert _bought(house) == pytest.approx(0.5, abs=0.02)


async def test_the_wrong_counter_is_reported_once_and_left_out(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    """A counter of something else is not the bill, and the log says where to look."""
    house.load, house.battery = 1.0, 0.0
    show(hass, BOUGHT, 500, "Wh")
    show(hass, SOLD, 20.0)
    await house.start(METERS)
    await run(hass, house, 60, 9.0)
    text = "The energy counter for power you buy does not match the grid power"
    assert caplog.text.count(text) == 1
    assert not house.hub.counters["grid_bought"].used
    assert _bought(house) < 1.0 + 5.1
    caplog.clear()


@pytest.mark.parametrize(
    ("value", "unit", "kwh", "step"),
    [
        ("500123", "Wh", 500.123, 1 / 1000),
        ("500.1", "kWh", 500.1, 0.1),
        ("0.5001", "MWh", 500.1, 0.1),
        ("12", "kWh", 12.0, 1.0),
    ],
)
async def test_units_and_steps_of_a_counter(
    hass: HomeAssistant, value: str, unit: str, kwh: float, step: float
) -> None:
    """Any energy unit, and the smallest change that its decimals can show."""
    hass.states.async_set(BOUGHT, value, {"unit_of_measurement": unit})
    found = readings.count(hass, [BOUGHT])
    assert found is not None
    assert found.kwh == pytest.approx(kwh)
    assert found.step == pytest.approx(step)


@pytest.mark.parametrize("bad", ["unavailable", "unknown", "nan", "inf", "abc"])
async def test_one_missing_counter_of_two_makes_no_total(
    hass: HomeAssistant, bad: str
) -> None:
    """Half a total would look like a reset."""
    show(hass, BOUGHT, 5.0)
    hass.states.async_set(SOLD, bad, {"unit_of_measurement": "kWh"})
    assert readings.count(hass, [BOUGHT, SOLD]) is None
    assert readings.count(hass, []) is None
    assert readings.count(hass, None) is None


@pytest.mark.parametrize("old", [False, True])
async def test_the_energy_dashboard_fills_them_in(
    hass: HomeAssistant, old: bool
) -> None:
    """Whoever set up the Energy dashboard already chose them."""
    show(hass, BOUGHT, 5.0)
    show(hass, SOLD, 2.0)
    source: dict[str, Any] = {
        "type": "grid",
        "stat_energy_from": BOUGHT,
        "stat_energy_to": SOLD,
    }
    if old:
        source = {
            "type": "grid",
            "flow_from": [{"stat_energy_from": BOUGHT}],
            "flow_to": [{"stat_energy_to": SOLD}],
        }
    found = detect.from_energy(hass, {"energy_sources": [source]})
    assert found["grid_bought"] == [BOUGHT]
    assert found["grid_sold"] == [SOLD]


async def test_a_dashboard_counter_without_a_sensor_is_not_half_used(
    hass: HomeAssistant,
) -> None:
    """Day and night counters belong together: one alone is not what was bought."""
    show(hass, BOUGHT, 5.0)
    source = {
        "type": "grid",
        "flow_from": [
            {"stat_energy_from": BOUGHT},
            {"stat_energy_from": "utility:night"},
        ],
    }
    assert "grid_bought" not in detect.from_energy(hass, {"energy_sources": [source]})


async def test_the_form_checks_and_keeps_them(hass: HomeAssistant, place: str) -> None:
    """They can be left out, and a counter that reads no number is refused."""
    meters(hass)
    hass.states.async_set(BOUGHT, "text", {"unit_of_measurement": "kWh"})
    show(hass, SOLD, 2.0)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID], grid_bought=[BOUGHT], grid_sold=[SOLD])
    assert walk.errors == {"grid_bought": "no_reading"}
    show(hass, BOUGHT, 5.0)
    await walk.answer("grid", grid_power=[GRID], grid_bought=[BOUGHT], grid_sold=[SOLD])
    assert walk.step == "check"
