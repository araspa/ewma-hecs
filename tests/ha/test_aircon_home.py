# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The temperature and the fan speed while people are home."""

from __future__ import annotations

from typing import Any

import pytest

from .common import House
from .test_loads import INDOOR, Air, air, sunny

HOME = "binary_sensor.test_home"
PICKED = {"home_temp": 23.5, "start_fan": "low"}
FANS = {"fan_modes": ["auto", "low", "high"], "supported_features": 9}
COOL = ("set_hvac_mode", {"hvac_mode": "cool"})
LOW = ("set_fan_mode", {"fan_mode": "low"})


def temp(value: float) -> tuple[str, dict[str, Any]]:
    """The order for a temperature."""
    return ("set_temperature", {"temperature": value})


def room(house: House, value: float) -> None:
    """What the indoor thermometer says."""
    house.hass.states.async_set(INDOOR, str(value), {"unit_of_measurement": "°C"})


def people(house: House, home: bool) -> None:
    """What the Who is home entity says."""
    house.hass.states.async_set(HOME, "on" if home else "off")


async def running(
    house: House,
    sky: Any,
    *,
    home: bool = True,
    control: bool = True,
    extras: dict[str, Any] = FANS,
    options: dict[str, Any] | None = None,
    **data: Any,
) -> Air:
    """A hot room, plenty of sun, and five minutes of HECS."""
    unit = await sunny(house, sky)
    unit.extras = dict(extras)
    unit.show()
    room(house, 28)
    people(house, home)
    await house.start(
        {"indoor_temp": [INDOOR], "presence": HOME, **(options or {})},
        [air(**data)],
    )
    if control:
        await house.control()
    await house.minutes(5)
    return unit


async def test_empty_settings_change_nothing(house: House, sky: Any) -> None:
    unit = await running(house, sky, home=False, empty_sun=True)
    assert unit.calls == [COOL, temp(22.0)]
    people(house, True)
    await house.minutes(5)
    assert unit.calls == [COOL, temp(22.0)]


async def test_at_home_uses_the_picked_temperature_and_fan(
    house: House, sky: Any
) -> None:
    unit = await running(house, sky, **PICKED)
    assert unit.calls == [COOL, temp(23.5), LOW]
    await house.minutes(20)  # a person may change the fan: never sent again
    assert unit.calls == [COOL, temp(23.5), LOW]


async def test_an_unknown_presence_counts_as_home(house: House, sky: Any) -> None:
    unit = await running(
        house, sky, options={"presence": "binary_sensor.gone"}, **PICKED
    )
    assert unit.calls == [COOL, temp(23.5), LOW]


async def test_an_empty_house_cools_to_the_usual_limit(house: House, sky: Any) -> None:
    unit = await running(house, sky, home=False, empty_sun=True, **PICKED)
    assert unit.calls == [COOL, temp(22.0)]


@pytest.mark.parametrize(
    "extras",
    [
        {"fan_modes": ["auto", "high"], "supported_features": 9},
        {"fan_modes": ["low"], "supported_features": 1},
        {},
    ],
)
async def test_a_fan_speed_the_unit_lacks_is_not_sent(
    house: House, sky: Any, extras: dict[str, Any]
) -> None:
    unit = await running(house, sky, extras=extras, **PICKED)
    assert unit.calls == [COOL, temp(23.5)]


async def test_a_failed_fan_order_leaves_the_cooling_alone(
    house: House, sky: Any, caplog: pytest.LogCaptureFixture
) -> None:
    unit = await sunny(house, sky)
    unit.extras, unit.fan_fails = dict(FANS), True
    unit.show()
    room(house, 28)
    await house.start({"indoor_temp": [INDOOR]}, [air(**PICKED)])
    await house.control()
    await house.minutes(10)
    assert unit.calls == [COOL, temp(23.5), LOW]
    assert unit.mode == "cool"
    assert "Could not" not in house.state("sensor", "air_load_status")
    # Home Assistant itself names the order that failed, once.
    assert caplog.text.count("Error executing service") == 1
    caplog.clear()
    room(house, 23)  # still HECS's run, so HECS ends it
    await house.minutes(20)
    assert unit.mode == "off"


async def test_coming_home_and_leaving_while_hecs_runs_it(
    house: House, sky: Any
) -> None:
    unit = await running(house, sky, home=False, empty_sun=True, **PICKED)
    unit.calls.clear()
    people(house, True)
    await house.minutes(10)
    assert unit.calls == [temp(23.5), LOW]
    unit.calls.clear()
    people(house, False)
    await house.minutes(10)
    assert unit.calls == [temp(22.0)]


async def test_a_persons_own_start_is_never_touched(house: House, sky: Any) -> None:
    unit = await sunny(house, sky)
    unit.extras, unit.mode = dict(FANS), "cool"
    unit.show()
    room(house, 28)
    people(house, False)
    await house.start(
        {"indoor_temp": [INDOOR], "presence": HOME}, [air(empty_sun=True, **PICKED)]
    )
    await house.control()
    await house.minutes(5)
    people(house, True)
    await house.minutes(10)
    assert unit.calls == []


async def test_it_stops_and_starts_again_around_the_home_temperature(
    house: House, sky: Any
) -> None:
    unit = await running(house, sky, **PICKED)
    room(house, 23.4)  # reached at home, well above Cool down to
    await house.minutes(25)
    assert unit.mode == "off"
    unit.calls.clear()
    room(house, 25)  # between the home temperature and Too hot
    await house.minutes(20)
    assert unit.calls == []
    room(house, 26.5)
    await house.minutes(5)
    assert unit.calls == [COOL, temp(23.5), LOW]


async def test_the_units_own_limits_are_respected(house: House, sky: Any) -> None:
    limits = {**FANS, "min_temp": 16, "max_temp": 30, "target_temp_step": 1}
    unit = await running(house, sky, extras=limits, home_temp=23.4)
    assert unit.calls == [COOL, temp(23.0)]


async def test_watching_only_sends_nothing(house: House, sky: Any) -> None:
    unit = await running(
        house, sky, control=False, options={"watch_only": True}, **PICKED
    )
    assert unit.calls == []
    people(house, False)
    await house.minutes(5)
    assert unit.calls == []
