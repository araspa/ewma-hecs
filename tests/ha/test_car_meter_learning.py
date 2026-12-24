# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Power-meter diagnostics are independent of ownership and controls."""

import pytest

from custom_components.hecs.core.ev import CarState
from custom_components.hecs.devices import Car


@pytest.mark.parametrize(
    ("home", "plugged", "ready", "power", "expected"),
    [
        (True, True, True, "sensor.charger_kw", 1),
        (False, True, True, "sensor.charger_kw", 0),
        (None, True, True, "sensor.charger_kw", 0),
        (True, False, True, "sensor.charger_kw", 0),
        (True, None, True, "sensor.charger_kw", 0),
        (True, True, False, "sensor.charger_kw", 0),
        (True, True, True, None, 0),
    ],
)
async def test_only_direct_home_measurements_qualify(
    hass, home, plugged, ready, power, expected
):
    car = Car(hass, "sample", {"name": "Sample", "power": power})
    for t in range(0, 360, 30):
        kw = 6 if t >= 180 else 0
        car.state = CarState(plugged, bool(kw), kw=kw, home=home, ready=ready)
        car.learn(t, 1 + kw)
    assert car.match.share.n == expected
    assert not car.control.ours
    assert car.command.on is None


async def test_unknown_location_cannot_manufacture_a_second_start(hass):
    car = Car(hass, "sample", {"name": "Sample", "power": "sensor.charger_kw"})
    for t in range(0, 720, 30):
        kw = 6 if t >= 180 else 0
        car.state = CarState(
            True, bool(kw), kw=kw, home=None if 330 <= t < 480 else True
        )
        car.learn(t, 1 + kw)
    assert car.match.share.n == 1
    assert not car.control.ours
