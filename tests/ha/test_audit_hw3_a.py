# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the battery page fills in when an inverter does not say everything."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN

from .test_config_flow import (  # noqa: F401 - the last one is a fixture
    BASE,
    _do_not_start,
    settings,
)
from .test_links import SAVED

# SAVED is a battery of 10 kWh that takes 5 kW and gives 5 kW.
SECOND = {**SAVED, "host": "10.0.0.21"}
ROOF = {**SECOND, "modes": [], "reads": ["pv"]} | dict.fromkeys(
    ("capacity", "max_charge", "max_discharge")
)
KEYS = ("capacity", "max_charge", "max_discharge")


@pytest.mark.parametrize(
    ("second", "filled"),
    [
        pytest.param({**SECOND, "max_charge": None}, (20.0, None, 10.0), id="charge"),
        pytest.param(
            {**SECOND, "max_discharge": None}, (20.0, 10.0, None), id="discharge"
        ),
        pytest.param({**SECOND, "capacity": None}, (None, 10.0, 10.0), id="size"),
        pytest.param(
            {**SECOND, "modes": [], "max_charge": None},
            (20.0, None, 10.0),
            id="read_only",
        ),
        pytest.param(SECOND, (20.0, 10.0, 10.0), id="control_both_say_all"),
        pytest.param(ROOF, (10.0, 5.0, 5.0), id="control_only_one_battery"),
    ],
)
async def test_gaplink_04_no_total_when_one_battery_does_not_say(
    hass: HomeAssistant,
    place: str,
    second: dict[str, Any],
    filled: tuple[float | None, ...],
) -> None:
    """A figure of only some batteries is not offered as the figure of all of them."""
    options = {key: value for key, value in BASE.items() if key not in KEYS}
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options={**options, "links": [SAVED, second]}
    )
    entry.add_to_hass(hass)
    walk = await (await settings(hass, entry)).choose("init", "battery")
    offered = walk.offered()
    assert tuple(offered.get(key) for key in KEYS) == filled
