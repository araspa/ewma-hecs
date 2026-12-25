# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Settings pages that are not skipped."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import Reading

from .common import FLAT, GRID
from .test_config_flow import (  # noqa: F401 - two of them are fixtures
    HYBRID,
    PLACE,
    Network,
    _do_not_start,
    meters,
    network,
    settings,
)

# ------------------------------------------------------------------- lead-144


def _old_link(reads: list[str]) -> dict[str, Any]:
    """A solar inverter that was connected earlier, without a battery."""
    return {
        **PLACE.as_dict(),
        "model": "SolaX",
        "modes": [],
        "capacity": None,
        "max_charge": None,
        "max_discharge": None,
        "reads": reads,
    }


@pytest.mark.parametrize(
    ("reads", "grid", "pages"),
    [
        pytest.param(
            ["grid", "pv"],
            None,  # the new inverter does not read the grid, so a sensor is asked
            ["grid", "check", "battery", "check", "inverter"],
            id="lost_meter",
        ),
        pytest.param(
            ["pv"], 1.2, ["battery", "check", "inverter"], id="control_nothing_lost"
        ),
    ],
)
async def test_lead_144_a_new_battery_is_asked_about_after_a_lost_meter(
    hass: HomeAssistant,
    place: str,
    network: Network,  # noqa: F811
    reads: list[str],
    grid: float | None,
    pages: list[str],
) -> None:
    """Who controls a new battery is asked in the same visit as a lost meter."""
    meters(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="HECS",
        options={
            "has_solar": True,
            "has_battery": False,
            "links": [_old_link(reads)],
            "solar_power": ["sensor.test_solar_power"],
            "grid_layout": "net",
            "plan": FLAT,
        },
    )
    entry.add_to_hass(hass)
    network.found = [replace(HYBRID, config=replace(PLACE, host="10.0.0.30"))]
    network.reading = Reading(pv=3.4, grid=grid, battery=2.0, soc=55, load=2.6)

    walk = await (await settings(hass, entry)).choose("init", "connect")
    await walk.choose("connect", "disconnect")
    await walk.answer("disconnect", devices=["0"])
    await (await walk.choose("connect", "scan")).wait()
    await walk.answer("devices")
    await walk.choose("connect", "connect_done")
    shown = []
    # No more pages than these can be left, so a page shown twice cannot loop.
    for _ in pages:
        if walk.result["type"] != "form":
            break
        step = walk.result["step_id"]
        shown.append(step)
        await walk.answer(step, **({"grid_power": [GRID]} if step == "grid" else {}))
    assert shown == pages
