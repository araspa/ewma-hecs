# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The pages say what is true of this house: the plug, the charger and the money."""

from __future__ import annotations

import pytest
import yaml

from .common import FLAT, House, part
from .test_cars import CAR, PLUG

HELPER = "input_boolean.test_plug_helper"


# ------------------------------------ cardsflow-04 and cardshome-07: the plug helper


@pytest.mark.parametrize(
    ("plug", "expected"),
    [
        pytest.param(HELPER, HELPER, id="helper"),
        pytest.param(PLUG, PLUG, id="binary_sensor"),
        pytest.param("sensor.test_plug", "sensor.test_plug", id="sensor"),
        # Setup never offers a switch as the plug, so the card must not name one.
        pytest.param("switch.test_plug", None, id="switch"),
    ],
)
async def test_cardsflow_04_every_plug_setup_offers_reaches_the_card(
    house: House, plug: str, expected: str | None
) -> None:
    """The plug chosen in setup is on the power flow card, or it never says Unplugged."""
    car = {**CAR, "plugged": plug}
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", car)])
    card = yaml.safe_load((await house.call("hecs.get_power_flow_card"))["yaml"])
    assert card["devices"][0].get("plugged") == expected
    assert house.sent() == []
