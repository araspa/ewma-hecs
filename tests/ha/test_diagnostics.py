# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Diagnostics are posted in public, so nothing personal may be in them."""

from __future__ import annotations

import json
import re
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.json import ExtendedJSONEncoder
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs.diagnostics import (
    Masker,
    async_get_config_entry_diagnostics,
)

from .common import BASE, TOU, House, part

PARTS = [
    part(
        "car",
        "c1",
        "Zebra car",
        {
            "name": "Zebra car",
            "switch": "switch.zebra_secret",
            "plugged": "binary_sensor.zebra_plug",
        },
    ),
    part(
        "load",
        "l1",
        "Quokka pump",
        {"name": "Quokka pump", "kind": "pool", "entity": "switch.quokka", "kw": 1.0},
    ),
    part("appliance", "a1", "Wombat washer", {"power": "sensor.wombat_plug"}),
    part("plan", "p1", "Numbat offer", {**TOU, "plan_name": "Numbat offer"}),
]


async def report(hass: HomeAssistant, house: House) -> tuple[dict[str, Any], str]:
    """The diagnostics, and the same as text."""
    assert house.entry
    found = await async_get_config_entry_diagnostics(hass, house.entry)
    return found, json.dumps(found, cls=ExtendedJSONEncoder)


async def test_nothing_personal_leaks(hass: HomeAssistant, house: House) -> None:
    other = MockConfigEntry(domain="forecast_solar", title="Bilby roof")
    other.add_to_hass(hass)
    hass.states.async_set("switch.zebra_secret", "off", {"friendly_name": "Emu plug"})
    hass.states.async_set("calendar.echidna", "on", {"friendly_name": "Echidna"})
    entry = await house.start(
        {
            "plan": {**TOU, "plan_name": "Dingo power"},
            "arrays": [{**BASE["arrays"][0], "name": "Possum roof"}],
            "forecast_entries": [other.entry_id],
            "notify": ["notify.kookaburra_phone"],
            "workday": "calendar.echidna",
        },
        PARTS,
    )
    hass.config_entries.async_update_entry(entry, title="Koala cottage")
    await hass.async_block_till_done(wait_background_tasks=True)
    await house.minutes(2)
    hub = house.hub
    hub.solar.skill("Bilby roof").ratio.update(1.0)
    hub.data.why = (
        "Zebra car, Quokka pump and Wombat washer on Dingo power, not Numbat offer. "
        "Emu plug at http://192.0.2.7:80/x?token=abc 192.0.2.9 me@example.com failed"
    )
    found, text = await report(hass, house)
    for secret in (
        *("zebra", "quokka", "wombat", "numbat", "dingo", "possum", "bilby"),
        *("koala", "kookaburra", "echidna", "emu", "192.0.2", "token", "example.com"),
        *("test_grid_power", "147.0", "-20.0", str(entry.entry_id)),
    ):
        assert secret not in text.lower(), secret
    # What helps to find a bug is still there.
    assert found["options"]["capacity"] == 10.0
    assert "sensor.1" in found["entities"] or "sensor." in text
    assert re.search(r"\[name \d+\], \[name \d+\] and \[name \d+\] on", found["why"])
    assert found["meters"]["soc"] == pytest.approx(50, abs=0.5)
    assert len(found["parts"]) == 4


async def test_direct_connections_are_hidden_completely(
    hass: HomeAssistant, house: House
) -> None:
    """Read from the options of a house that is set up without them."""
    entry = await house.start()
    link = {
        "driver": "sunspec",
        "host": "inverter-echidna.lan",
        "port": 502,
        "serial": "SN12345678",
        "username": "kookaburra",
        "password": "correct horse",
        "model": "X",
        "modes": ["hold"],
        "reads": ["pv"],
    }
    hub = house.hub
    object.__setattr__(entry, "options", {**entry.options, "links": [link]})
    hub.data.why = "inverter-echidna.lan (SN12345678) did not answer kookaburra"
    _, text = await report(hass, house)
    for secret in ("echidna", "SN1234", "kookaburra", "correct horse", "sunspec"):
        assert secret not in text, secret


async def test_a_short_code_is_not_given_away_by_masking(
    hass: HomeAssistant, house: House
) -> None:
    """A numeric unlock code masked everywhere would show which number it is."""
    entry = await house.start()
    link = {"driver": "solax", "host": "inverter-echidna.lan", "password": "2014"}
    object.__setattr__(entry, "options", {**entry.options, "links": [link]})
    house.hub.data.why = "Charged 2014 Wh since noon"
    _, text = await report(hass, house)
    assert "Charged 2014 Wh" in text  # an ordinary number, nothing points at it
    assert "echidna" not in text


def test_masking() -> None:
    mask = Masker(["AC", "AC north", "", "a.b (c"])
    assert mask.text("AC north, AC, ACE, a.b (c") == "[name 1], [name 3], ACE, [name 2]"
    assert mask.text("sensor.x sensor.y sensor.x") == "sensor.1 sensor.2 sensor.1"
    assert mask.clean({"AC": ["AC", 1, None], 5: 2.5}) == {
        "[name 3]": ["[name 3]", 1, None],
        5: 2.5,
    }
    assert Masker([]).text("Plain words") == "Plain words"
