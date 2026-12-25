# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The answers that set-up fills in by itself must be the right ones."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import detect
from custom_components.hecs.inverters import PRESETS

from .common import GRID, SOLAR
from .test_config_flow import (  # noqa: F401
    Walk,
    _do_not_start,
    meters,
    start,
)

ONE = "sensor.test_battery_one"
TWO = "sensor.test_battery_two"
THREE = "sensor.test_battery_three"
LEVEL_ONE = "sensor.test_level_one"
LEVEL_TWO = "sensor.test_level_two"


def _sensors(hass: HomeAssistant) -> None:
    """Meters, and two batteries with a level each."""
    meters(hass)
    for entity_id in (ONE, TWO, THREE):
        hass.states.async_set(
            entity_id, "1", {"unit_of_measurement": "kW", "device_class": "power"}
        )
    for entity_id in (LEVEL_ONE, LEVEL_TWO):
        hass.states.async_set(
            entity_id, "50", {"unit_of_measurement": "%", "device_class": "battery"}
        )


def _dashboard(monkeypatch: pytest.MonkeyPatch, *sources: dict[str, Any]) -> None:
    """What the owner told the Energy dashboard."""

    async def preferences(hass: HomeAssistant) -> dict[str, Any]:
        return {"energy_sources": list(sources)}

    monkeypatch.setattr(detect, "energy_preferences", preferences)


def _source(kind: str, **power: str) -> dict[str, Any]:
    """One meter or battery as the Energy dashboard saves it."""
    return {"type": kind, "power_config": power}


async def _to_grid(hass: HomeAssistant) -> Walk:
    walk = await start(hass)
    await walk.choose("connect", "connect_done")
    return await walk.answer("extras")


async def _battery_page(hass: HomeAssistant) -> dict[str, Any]:
    walk = await _to_grid(hass)
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("solar", solar_power=[SOLAR])
    assert walk.step == "battery"
    return walk.offered()


# ------------------------------------------------------------------- lead-88


@pytest.mark.parametrize(
    ("sizes", "filled"),
    [
        pytest.param((10, 5), 15, id="both_known"),
        pytest.param((10.1, 5.2), 15.3, id="decimals"),
        pytest.param((10, None), None, id="last_unknown"),
        pytest.param((None, 5), None, id="first_unknown"),
        pytest.param((10,), 10, id="control_one_battery"),
    ],
)
async def test_lead_88_battery_size_covers_every_battery(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    sizes: tuple[float | None, ...],
    filled: float | None,
) -> None:
    """The size filled in is that of all batteries together, or nothing."""
    _sensors(hass)
    sources = []
    for power, size in zip((ONE, TWO), sizes, strict=False):
        source = _source("battery", stat_rate=power)
        if size is not None:
            source["capacity"] = size
        sources.append(source)
    _dashboard(monkeypatch, *sources)
    assert (await _battery_page(hass)).get("capacity") == filled


# ------------------------------------------------------------------- gaplink-03

NORMAL_ONE = {"stat_rate": ONE}
NORMAL_TWO = {"stat_rate": TWO}
INVERTED_TWO = {"stat_rate_inverted": TWO}
SPLIT_TWO = {"stat_rate_from": TWO, "stat_rate_to": THREE}
PAIR = ("battery_power", "battery_charge", "battery_discharge")


@pytest.mark.parametrize(
    ("first", "second", "filled"),
    [
        pytest.param(NORMAL_ONE, INVERTED_TWO, {}, id="opposite_signs"),
        pytest.param(INVERTED_TWO, NORMAL_ONE, {}, id="opposite_signs_turned"),
        pytest.param(NORMAL_ONE, SPLIT_TWO, {}, id="one_and_two_sensors"),
        pytest.param(SPLIT_TWO, NORMAL_ONE, {}, id="two_and_one_sensors"),
        pytest.param(
            NORMAL_ONE,
            NORMAL_TWO,
            {"battery_power": [ONE, TWO]},
            id="control_same_sign",
        ),
    ],
)
async def test_gaplink_03_batteries_that_count_differently_fill_in_no_power_sensor(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    first: dict[str, str],
    second: dict[str, str],
    filled: dict[str, list[str]],
) -> None:
    """One sign and one layout are kept, so sensors that differ are not filled in."""
    _sensors(hass)
    _dashboard(monkeypatch, _source("battery", **first), _source("battery", **second))
    offered = await _battery_page(hass)
    assert {key: offered[key] for key in PAIR if key in offered} == filled


@pytest.mark.parametrize(
    ("levels", "filled"),
    [
        pytest.param((LEVEL_ONE, LEVEL_TWO), None, id="two_levels"),
        pytest.param((None, LEVEL_TWO), None, id="one_level_of_two"),
        pytest.param((LEVEL_ONE, None), None, id="other_level_of_two"),
        pytest.param((LEVEL_ONE, LEVEL_ONE), LEVEL_ONE, id="control_shared"),
        pytest.param((LEVEL_ONE,), LEVEL_ONE, id="control_one_battery"),
    ],
)
async def test_gaplink_03_the_level_of_one_battery_is_not_the_level_of_two(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    levels: tuple[str | None, ...],
    filled: str | None,
) -> None:
    """A charge level is filled in only when it is the level of every battery."""
    _sensors(hass)
    sources = []
    for power, level in zip((ONE, TWO), levels, strict=False):
        source = _source("battery", stat_rate=power)
        if level:
            source["stat_soc"] = level
        sources.append(source)
    _dashboard(monkeypatch, *sources)
    assert (await _battery_page(hass)).get("battery_soc") == filled


@pytest.mark.parametrize(
    ("second", "filled"),
    [
        pytest.param(INVERTED_TWO, None, id="opposite_signs"),
        pytest.param(SPLIT_TWO, None, id="one_and_two_sensors"),
        pytest.param(NORMAL_TWO, [ONE, TWO], id="control_same_sign"),
    ],
)
async def test_gaplink_03_grid_meters_that_count_differently_are_not_filled_in(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    second: dict[str, str],
    filled: list[str] | None,
) -> None:
    """Two grid meters share one sign too, so sensors that differ are not filled in."""
    _sensors(hass)
    _dashboard(monkeypatch, _source("grid", **NORMAL_ONE), _source("grid", **second))
    offered = (await _to_grid(hass)).offered()
    assert offered.get("grid_power") == filled
    assert "grid_import" not in offered
    assert "grid_export" not in offered


@pytest.mark.parametrize(
    ("name", "key", "first", "other"),
    [
        pytest.param("number_energy_price", "base_rate", 0.30, 0.20, id="fixed"),
        pytest.param(
            "entity_energy_price",
            "live_import",
            "sensor.test_price_one",
            "sensor.test_price_two",
            id="sensor",
        ),
    ],
)
def test_gaplink_03_two_grid_prices_are_not_one_price(
    hass: HomeAssistant, name: str, key: str, first: Any, other: Any
) -> None:
    """A price is filled in only when the grid meters do not disagree about it."""
    meter = {"type": "grid", name: first}
    dearer = {"type": "grid", name: other}

    def filled(*sources: dict[str, Any]) -> Any:
        return detect.from_energy(hass, {"energy_sources": list(sources)}).get(key)

    assert filled(meter) == first
    assert filled(meter, {"type": "grid"}) == first
    assert filled(meter, dict(meter)) == first
    assert filled(meter, dearer) is None
    assert filled(dearer, meter) is None


# ------------------------------------------------------------------- gaplink-07


@pytest.mark.parametrize(
    ("names", "found"),
    [
        pytest.param(
            ("Wireless dongle", "Batteries LUNA2000-10"),
            "Batteries LUNA2000-10",
            id="wireless",
        ),
        pytest.param(("Access point", "Battery 1"), "Battery 1", id="access"),
        pytest.param(("Wireless dongle",), None, id="no_battery"),
        pytest.param(("Dongle", "Home ESS"), "Home ESS", id="control_ess"),
        pytest.param(("Dongle", "ESS1"), "ESS1", id="control_ess_numbered"),
    ],
)
async def test_gaplink_07_a_dongle_is_not_taken_for_the_battery(
    hass: HomeAssistant, names: tuple[str, ...], found: str | None
) -> None:
    """Letters inside another word do not make a device the battery."""
    entry = MockConfigEntry(domain="huawei_solar")
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    made = {
        name: registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("huawei_solar", name)},
            name=name,
        ).id
        for name in names
    }
    preset = next(
        p
        for p in PRESETS.values()
        if p.integration == "huawei_solar" and any(r.key == "battery" for r in p.roles)
    )
    assert detect.guess_roles(hass, preset).get("battery") == made.get(found or "")
