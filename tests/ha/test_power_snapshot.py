# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The power diagram needs one set of live meter readings."""

from __future__ import annotations

from datetime import datetime

import pytest

from custom_components.hecs.sensor import Sensor

from .common import GRID, House


async def test_snapshot_tracks_direction_and_observation_time(house: House) -> None:
    house.load, house.pv, house.battery = 1.0, 4.25, 2.0
    await house.start()
    attrs = house.attributes("sensor", "house_power")
    assert attrs["flow_power_valid"] is True
    assert attrs["flow_power_kw"] == {
        "solar": 4.25,
        "grid_in": 0.0,
        "grid_out": 1.25,
        "battery_in": 2.0,
        "battery_out": 0.0,
    }
    assert float(house.state("sensor", "house_power")) == 1.0
    first = datetime.fromisoformat(attrs["flow_sample_time"])
    assert first.tzinfo is not None
    assert house.hub.ledger.last is not None
    assert first.timestamp() == house.hub.ledger.last.ts

    # Home demand stays constant while the sources change direction.
    house.pv, house.battery = 0.0, -0.75
    await house.tick()
    attrs = house.attributes("sensor", "house_power")
    assert attrs["flow_power_kw"] == {
        "solar": 0.0,
        "grid_in": 0.25,
        "grid_out": 0.0,
        "battery_in": 0.0,
        "battery_out": 0.75,
    }
    assert datetime.fromisoformat(attrs["flow_sample_time"]) > first
    assert float(house.state("sensor", "house_power")) == 1.0


async def test_split_meters_keep_both_directions_and_units(house: House) -> None:
    """Separate readings need not balance exactly or match the allocated paths."""
    put = house.hass.states.async_set
    put("sensor.test_in", "1.25", {"unit_of_measurement": "kW"})
    put("sensor.test_out", "-250", {"unit_of_measurement": "W"})
    put("sensor.test_house", "0.9", {"unit_of_measurement": "kW"})
    await house.start(
        {
            "grid_layout": "split",
            "grid_import": ["sensor.test_in"],
            "grid_export": ["sensor.test_out"],
            "load_power": ["sensor.test_house"],
            "has_solar": False,
            "has_battery": False,
        }
    )
    attrs = house.attributes("sensor", "house_power")
    assert attrs["flow_power_valid"] is True
    assert attrs["flow_power_kw"] == {"grid_in": 1.25, "grid_out": 0.25}
    assert float(house.state("sensor", "house_power")) == 0.9


@pytest.mark.parametrize("missing", [True, False])
async def test_unavailable_or_stale_power_clears_snapshot(
    house: House, missing: bool
) -> None:
    await house.start()
    house.silent = True
    if missing:
        house.hass.states.async_set(GRID, "unavailable")
        await house.tick()
    else:
        await house.tick(seconds=17 * 60)
    attrs = house.attributes("sensor", "house_power")
    assert attrs["flow_power_valid"] is False
    assert attrs["flow_power_kw"] == {}
    assert attrs["flow_sample_time"] is None
    house.silent = False
    await house.tick(2)
    assert house.attributes("sensor", "house_power")["flow_power_valid"] is True


def test_live_diagram_attributes_are_not_recorded() -> None:
    assert {
        "flow_power_kw",
        "flow_power_valid",
        "flow_sample_time",
    } <= Sensor._unrecorded_attributes
