# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The pages say what is true of this house: the plug, the charger and the money."""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from homeassistant.helpers import entity_registry as er

from .common import FLAT, House, part
from .test_car_timer import TIMER
from .test_cars import CAR, LEVEL, PLUG
from .test_views import _words

HELPER = "input_boolean.test_plug_helper"
WATCHED = {"name": "Test car", "soc": LEVEL, "plugged": PLUG}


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


# ------------------------ cardshome-04 and inventory-07: the guide on the Cars page


async def _guide(house: House) -> str:
    """The words under the Cars heading, as Home Assistant shows them."""
    view = yaml.safe_load((await house.call("hecs.get_dashboard", view="cars"))["yaml"])
    head = next(s for s in view["sections"] if s["cards"][0]["heading"] == "Cars")
    return _words(house, head["cards"][1])


@pytest.mark.parametrize("off", [False, True], ids=["mode_shown", "mode_turned_off"])
@pytest.mark.parametrize(
    "others", [{}, {"seen": WATCHED}], ids=["one_car", "and_a_watched_car"]
)
async def test_cardshome_04_a_charger_from_setup_is_never_denied(
    house: House, off: bool, others: dict[str, Any]
) -> None:
    """Turning off the mode entity of a car does not take its charger switch away."""
    cars = {"car": CAR, **others}
    await house.start(
        {"plan": FLAT}, [part("car", key, "Test car", data) for key, data in cars.items()]
    )
    if off:
        er.async_get(house.hass).async_update_entity(
            house.entity("select", "car_car_mode"),
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        await house.hass.async_block_till_done(wait_background_tasks=True)
    guide = await _guide(house)
    assert "no charger switches" not in guide
    assert "Modes apply when Control is on." in guide


PLANNED = "Targets and limits help"


@pytest.mark.parametrize("watch", [False, True], ids=["normal", "watch_only"])
@pytest.mark.parametrize(
    ("cars", "limited"),
    [
        pytest.param([WATCHED], False, id="watched"),
        pytest.param([WATCHED, WATCHED], False, id="two_watched"),
        pytest.param([{**CAR, **TIMER}], True, id="timer"),
        pytest.param([WATCHED, {**CAR, **TIMER}], True, id="watched_and_timer"),
    ],
)
async def test_inventory_07_the_guide_names_a_limit_only_where_there_is_one(
    house: House, cars: list[dict[str, Any]], limited: bool, watch: bool
) -> None:
    """A car HECS can only watch has no limit, and nothing is planned for it."""
    parts = [part("car", f"car{n}", "Test car", data) for n, data in enumerate(cars)]
    await house.start({"plan": FLAT, "watch_only": watch}, parts)
    numbers = house.hass.states.async_entity_ids("number")
    assert any("grid_limit" in number for number in numbers) == limited
    guide = await _guide(house)
    assert (PLANNED in guide) == limited
    assert ("Messages about a car use its target." in guide) == (not limited)
    # A car HECS can only watch is never told that it has a charger switch.
    assert ("no charger switches" in guide) == (not limited or not watch)
    assert "Modes apply when Control is on." not in guide
    assert house.sent() == []
