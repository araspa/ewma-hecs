# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The help texts of the Energy page use the singular for a count of one."""

from __future__ import annotations

from typing import Any

import yaml

from .common import House
from .test_loads import INDOOR, air, sunny
from .test_views import _words


async def test_cardsplan_09_one_room_sample_is_written_in_the_singular(
    house: House, sky: Any
) -> None:
    """After its first idle half hour a room shows "1 sample", not "1 samples"."""
    await sunny(house, sky)
    house.hass.states.async_set(INDOOR, "23", {"unit_of_measurement": "°C"})
    await house.start({"watch_only": True, "indoor_temp": [INDOOR]}, [air()])
    page = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])

    def samples() -> int:
        rooms = house.attributes("sensor", "room_forecasts")["rooms"]
        return int(rooms[INDOOR]["samples"])

    # The control: nothing is learned yet, and none takes the plural.
    await house.tick(2)
    assert samples() == 0
    assert "\n0 samples." in _words(house, page)
    # The house itself gets to one sample. A learning window is 30 minutes.
    await house.minutes(31)
    assert samples() == 1
    assert "\n1 sample." in _words(house, page)
    assert house.sent() == []


async def test_cardsplan_09_one_forecast_and_one_interval_are_singular(
    house: House,
) -> None:
    """One scored forecast and one matched interval take no plural, two do."""
    house.hass.states.async_set(INDOOR, "23", {"unit_of_measurement": "°C"})
    await house.start({"watch_only": True, "indoor_temp": [INDOOR]})
    page = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    put = house.hass.states.async_set
    for count, forecasts, intervals in (
        (2, "over 2 forecasts ·", "for 2 of 2 intervals."),
        (1, "over 1 forecast ·", "for 1 of 1 interval."),
    ):
        room = {"samples": 60, "scored": count, "mae": 0.2, "persistence_mae": 0.3}
        put(house.entity("sensor", "room_forecasts"), "1", {"rooms": {INDOOR: room}})
        measured = {"matched_intervals": count, "independent_intervals": count}
        put(house.entity("sensor", "field_comparison"), "unknown", measured)
        text = _words(house, page)
        assert forecasts in text
        assert intervals in text
    assert house.sent() == []
