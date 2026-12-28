# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A home from which no power ever goes out, with separate grid meters."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs.bootstrap import build_rows
from custom_components.hecs.meters import no_export, read_meters

from .common import House
from .test_battery_added_in_settings import _add, _buying_only
from .test_config_flow import settings
from .test_live_meter_direction_unknown import (
    BATTERY_ONLY,
    BOUGHT,
    KW,
    SOLD,
    SUN_ONLY,
    split,
)
from .test_setup_missing_figures import _split, _split_meters, start

NONE_OUT = {**split(False), "no_export": True}


async def _hour(house: House) -> None:
    """Let 30 minutes pass. The meter for buying keeps reporting."""
    for _ in range(30):
        house.hass.states.async_set(BOUGHT, "0.3", KW)
        await house.minutes(1)
    house.hass.states.async_set(BOUGHT, "0.3", KW)
    await house.tick()


@pytest.mark.parametrize("home", [SUN_ONLY, BATTERY_ONLY], ids=["sun", "battery"])
async def test_no_export_needs_no_sensor_and_stays_known(
    house: House, home: dict[str, Any]
) -> None:
    """The grid stays known, and nothing is sold, when the owner says so."""
    house.load = 0.3
    house.hass.states.async_set(BOUGHT, "0.3", KW)
    await house.start({**home, **NONE_OUT})
    house.hub.allow_export = True
    await _hour(house)
    meters = house.hub.data.meters
    assert (meters.grid_in, meters.grid_out) == (pytest.approx(0.3), 0.0)
    assert meters.missing == ()
    assert house.hub.data.ok
    limits = house.hub.limits()
    assert limits.export_kw == 0.0
    assert not limits.allow_export
    assert not house.hub.guard._may_sell()


async def test_control_a_made_up_zero_goes_silent(house: House) -> None:
    """Why the setting is there: a sensor that always says 0 never reports again."""
    house.load = 0.3
    house.hass.states.async_set(SOLD, "0", KW)
    house.hass.states.async_set(BOUGHT, "0.3", KW)
    await house.start({**SUN_ONLY, **split(True)})
    await _hour(house)
    assert "grid" in " ".join(house.hub.data.meters.missing)


async def test_a_chosen_sensor_wins_over_the_setting(house: House) -> None:
    """The setting only fills in for a sensor that is not there."""
    house.load, house.pv = 0.8, 5.0
    house.hass.states.async_set(BOUGHT, "0", KW)
    house.hass.states.async_set(SOLD, "4.2", KW)
    await house.start({**SUN_ONLY, **split(True), "no_export": True})
    await house.tick()
    assert house.hub.data.meters.grid_out == pytest.approx(4.2)
    assert house.hub.export_limit > 0


async def test_the_setting_says_nothing_about_the_battery(house: House) -> None:
    """A battery with only a charge sensor stays unknown."""
    house.hass.states.async_set(BOUGHT, "0.3", KW)
    house.hass.states.async_set("sensor.batt_charge", "1", KW)
    options = {
        **BATTERY_ONLY,
        **NONE_OUT,
        "has_battery": True,
        "battery_layout": "split",
        "battery_power": [],
        "battery_charge": ["sensor.batt_charge"],
    }
    meters = read_meters(house.hass, options)
    assert meters.grid_out == 0.0
    assert meters.batt_out is None
    means = {BOUGHT: {0: 0.3}, "sensor.batt_charge": {0: 1.0}}
    assert build_rows(means, options, [], []) == []


@pytest.mark.parametrize("said", [True, False], ids=["said", "control"])
def test_past_hours_teach_when_nothing_went_out(said: bool) -> None:
    """By hand: 2.0 kW of sun and 0.5 kW bought is a house of 2.5 kW."""
    options = {**SUN_ONLY, "has_solar": True, **NONE_OUT, "no_export": said}
    means = {BOUGHT: {0: 0.5}, SUN_ONLY["solar_power"][0]: {0: 2.0}}
    rows = build_rows(means, options, [], [])
    assert [row.load for row in rows] == ([pytest.approx(2.5)] if said else [])


@pytest.mark.parametrize("said", [True, False], ids=["said", "control"])
async def test_the_form_takes_the_setting_for_the_sensor(
    hass: HomeAssistant, place: str, said: bool
) -> None:
    """With solar, the grid page wants the sensor or the setting."""
    _split_meters(hass)
    walk = await start(hass, solar=True, battery=False)
    if walk.step == "connect":
        await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    await walk.answer("grid", **_split(None), no_export=said)
    assert (walk.step == "grid") is not said


async def test_nothing_is_sold_even_by_an_inverter_that_can(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setting itself forbids a sale. With a sensor instead, the same home may."""
    house.load = 0.3
    house.hass.states.async_set(BOUGHT, "0.3", KW)
    house.hass.states.async_set(SOLD, "0", KW)
    await house.start({**BATTERY_ONLY, **NONE_OUT})
    house.hub.allow_export = True
    monkeypatch.setattr(house.hub.inverter, "can", lambda mode: True)
    assert not house.hub.limits().allow_export
    house.hub.options = {**house.hub.options, **split(True), "no_export": False}
    assert house.hub.limits().allow_export


@pytest.mark.parametrize("said", [True, False], ids=["said", "control"])
async def test_panels_that_may_send_nothing_out_count_as_held_back(
    house: House, said: bool
) -> None:
    """2 kW of sun for 2 kW of use, and nothing bought: the panels could do more."""
    house.load, house.pv = 2.0, 2.0
    house.hass.states.async_set(BOUGHT, "0", KW)
    house.hass.states.async_set(SOLD, "0", KW)
    await house.start({**SUN_ONLY, **(NONE_OUT if said else split(True))})
    await house.tick()
    assert house.hub.data.throttled is said


def test_an_inverter_that_measures_the_grid_wins_over_the_setting() -> None:
    """Without a sensor for buying, the link says what goes out, so it may."""
    options = {**SUN_ONLY, **NONE_OUT}
    assert no_export(options)
    assert not no_export({**options, "grid_import": []})


async def test_the_setting_of_a_home_without_solar_is_not_kept(
    hass: HomeAssistant, place: str
) -> None:
    """It was true only because nothing could go out. Panels added later ask again."""
    entry = _buying_only(hass)
    walk = await (await settings(hass, entry)).choose("init", "grid")
    await walk.answer("grid", no_export=True)
    assert not walk.errors
    assert entry.options.get("no_export") is not True
    walk = await _add(hass, entry, has_solar=True)
    assert walk.step == "grid"
