# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: sun that a selling limit holds back."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from .common import House, at
from .test_audit_coord_learn import DAY, morning, sun_day
from .test_curtail import LIMIT as CURTAIL
from .test_curtail import limits, prices, sunny


async def around_noon(house: House, minutes: int, options: dict[str, Any]) -> None:
    """Start just before noon, under a clear sky, and let some minutes pass."""
    house.freezer.move_to(at("2026-06-10T11:59:40"))
    await house.start(options)
    await house.tick(minutes, seconds=60)


def sun_ratio_after(house: House) -> float:
    """What the sun forecast is multiplied by after a day of such noons.

    The forecast says 3 kW in each of ten hours, and was right on the day before.
    """
    hub = house.hub
    noon = int(at("2026-06-10T12:00").timestamp())
    (real,) = [r for r in hub.ledger.between(noon, noon + 3600) if r.complete]
    hub.solar.skill("test").score_day(30.0, 30.0, throttled=False)
    assert hub.solar.skill("test").multiplier == pytest.approx(1.0)
    morning(house, 3.0)
    hub.learn_day(
        DAY, [replace(real, ts=r.ts) if r.pv else r for r in sun_day(3.0, soc=100.0)]
    )
    return hub.solar.skill("test").multiplier


# --------------------------------------------- lead-52: held back to almost nothing


async def test_lead_52_panels_held_to_a_tiny_house_use_are_not_weak_sun(
    house: House,
) -> None:
    """With no selling and a full battery, 0.08 kW is what the house asks for."""
    house.soc, house.battery = 100.0, 0.0
    house.pv = house.load = 0.08
    await around_noon(house, 62, {"export_limit": 0.0})
    # 10 x 0.08 = 0.8 kWh was made and 30 was forecast. The sun could have given it all.
    assert sun_ratio_after(house) == pytest.approx(1.0)
    assert list(house.hub.solar.recent) == []  # and the hours to come are not bent
    assert house.state("binary_sensor", "solar_limited") == "on"


async def test_lead_52_the_same_while_hecs_has_stopped_the_selling(
    hass: HomeAssistant, house: House
) -> None:
    """A tiny house use hides the sun just as well when HECS set the limit to zero."""
    await sunny(hass, house)
    house.load = 0.08

    def panels() -> float:
        state = hass.states.get(CURTAIL)
        stopped = state is not None and float(state.state) == 0
        house.pv = house.load if stopped else 3.0
        return 0.0

    house.extra = panels
    await house.control()
    prices(house, "-0.05")
    await house.minutes(5)
    assert limits(house) == [0.0]  # the one order, and it came from HECS
    assert house.pv == 0.08
    assert house.state("binary_sensor", "solar_limited") == "on"


@pytest.mark.parametrize(
    ("limit", "soc", "pv", "load"),
    [
        pytest.param(5.0, 100.0, 0.08, 0.08, id="may-sell-more"),
        pytest.param(0.0, 50.0, 0.08, 0.08, id="battery-has-room"),
        pytest.param(0.0, 100.0, 0.08, 0.5, id="house-wants-more"),
        pytest.param(0.0, 100.0, 0.04, 0.08, id="half-of-a-tiny-use"),
        pytest.param(0.0, 100.0, 0.0, 0.08, id="dark"),
    ],
)
async def test_lead_52_control_little_power_from_free_panels_is_little_sun(
    house: House, limit: float, soc: float, pv: float, load: float
) -> None:
    """Panels that could sell, charge or feed the house are not held back."""
    house.soc, house.battery, house.pv, house.load = soc, 0.0, pv, load
    await around_noon(house, 5, {"export_limit": limit})
    assert house.state("binary_sensor", "solar_limited") == "off"
    assert {made for _, made, _ in house.hub.solar.recent} == {pv}
