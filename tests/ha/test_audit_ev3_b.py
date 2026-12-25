# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The charger gets its own current back, however the slowed charge ended."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import readings

from .test_cars import POWER

# ---------------------------------------------------------------------- lead-78


@pytest.mark.parametrize(
    ("unit", "kw"),
    [
        ("A", None),
        ("kWh", None),
        ("VA", None),
        # Controls: the units of power, and no unit at all, which is W on purpose.
        ("W", 0.012),
        ("kW", 12.0),
        (None, 0.012),
        ("", 0.012),
    ],
)
def test_lead_78_a_value_that_is_no_power_is_unknown(
    hass: HomeAssistant, unit: str | None, kw: float | None
) -> None:
    """12 A is not 12 W. A value that cannot be turned into kW is unknown."""
    attributes = {} if unit is None else {"unit_of_measurement": unit}
    hass.states.async_set(POWER, "12", attributes)
    assert readings.power(hass, [POWER]) == (None if kw is None else pytest.approx(kw))
    hass.states.async_set("sensor.test_second", "5", {"unit_of_measurement": "W"})
    both = readings.power(hass, ["sensor.test_second", POWER])
    assert (both is None) is (kw is None)  # one unknown meter, so no sum
