# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS tells the power flow card about a car. Synthetic values only."""

from __future__ import annotations

import re
from pathlib import Path

from custom_components.hecs import dashboard, readings

from .common import House, part
from .test_cars import CAR, LEVEL, PLUG, POWER, TRACKER

VEHICLE = {k: v for k, v in CAR.items() if k not in ("switch", "current")} | {
    "tracker": TRACKER
}


async def test_cardsflow_01_a_reading_from_before_arrival_is_not_home_power(
    house: House,
) -> None:
    """The card relies on this: a plug report from elsewhere reads None at home."""
    put = house.hass.states.async_set
    put(TRACKER, "not_home")
    put(PLUG, "on")
    put(POWER, "50000", {"unit_of_measurement": "W"})
    put(LEVEL, "71", {"unit_of_measurement": "%"})
    await house.start({"watch_only": True}, [part("car", "a", "Test car", VEHICLE)])
    await house.tick()
    put(TRACKER, "home")
    await house.tick()
    status = house.attributes("sensor", "a_car_status")
    assert status["home_confirmed"] is True
    assert status["plugged"] is None
    assert house.state("sensor", "a_home_charge_power") == "unknown"
    # The plug reports at home. The charger still tells its last public figure.
    put(PLUG, "on", force_update=True)
    await house.tick()
    assert house.attributes("sensor", "a_car_status")["plugged"] is True
    assert house.state("sensor", "a_home_charge_power") == "unknown"
    put(POWER, "7000", {"unit_of_measurement": "W"})
    await house.tick()
    assert float(house.state("sensor", "a_home_charge_power")) == 7.0
    assert house.sent() == []


def test_cardsflow_03_the_card_knows_every_word_for_unplugged() -> None:
    """A word that means unplugged to HECS means the same on the card."""
    card = Path(dashboard.__file__).with_name("power-flow.js").read_text("utf-8")
    found = re.search(r"const disconnected = new Set\(\[(.*?)\]\)", card, re.S)
    assert found
    words = set(re.findall(r'"([^"]+)"', found[1]))
    assert readings.NOT_PLUGGED | {"off"} == words
