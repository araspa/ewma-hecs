# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stopping HECS next to a charge of the owner: every order that HECS sends."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant

from custom_components.hecs import coordinator

from .common import CHARGING, FRONIUS, MODE, NORMAL, House
from .insight_helpers import restart_with
from .test_audit_cctl4_a_handback import refusing
from .test_audit_coord_life import charging, start_again, stop
from .test_audit_ctl5_a import watching
from .test_audit_ctl_a import charging_then_off, options

PATHS = ("stop", "reload", "options")


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    """The tries to give the battery back follow each other at once."""
    monkeypatch.setattr(coordinator, "RELEASE_PAUSE_S", 0)


async def through(house: House, path: str) -> None:
    """HECS stops and comes back, in one of the three ways an owner meets."""
    entries, entry = house.hass.config_entries, house.entry
    assert entry
    before = entry.runtime_data
    if path == "stop":
        await stop(house)
        await start_again(house)
    elif path == "reload":
        assert await entries.async_reload(entry.entry_id)
    else:
        entries.async_update_entry(entry, options={**entry.options, "min_soc": 12})
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data is not before  # it really started anew


async def owner_charges(house: House) -> None:
    """Ten seconds later the owner selects the charge in the inverter's own app."""
    house.freezer.tick(10)
    await house.call("input_select.select_option", MODE, option=CHARGING)


# --------------------------------------------------------------- lead-189


@pytest.mark.parametrize("path", PATHS)
async def test_lead_189_the_owners_charge_survives(
    hass: HomeAssistant, house: House, path: str
) -> None:
    """A charge the owner starts right after the release is never ended by HECS.

    No reading came in between, so the meters show one long charge. The mode of the
    inverter changed after the release, and that was not HECS.
    """
    await charging_then_off(hass, house, lost=0)
    await owner_charges(house)
    before = house.written()
    assert options(house) == [CHARGING, NORMAL, CHARGING]
    await through(house, path)
    assert house.written() == before
    await house.minutes(5)
    assert house.written() == before
    assert house.mode == CHARGING


async def test_lead_189_the_owners_charge_survives_with_control_on(
    house: House,
) -> None:
    """Also with Control on a stop only ends what HECS itself started."""
    await charging(house)
    await house.call("hecs.back_to_auto")
    assert options(house) == [CHARGING, NORMAL]
    await owner_charges(house)
    before = house.written()
    await stop(house)
    assert house.written() == before
    assert house.mode == CHARGING


@pytest.mark.parametrize("path", PATHS)
async def test_lead_189_watch_only_gives_back_once(
    house: House, hass_storage: dict[str, Any], path: str
) -> None:
    """The one order of Watch only was sent and ignored. A stop adds nothing to it."""
    await watching(house, hass_storage, obeys=False, mode="charge")
    await house.minutes(5)
    before = house.written()
    assert options(house) == [CHARGING, NORMAL]
    await through(house, path)
    await house.minutes(5)
    assert house.written() == before


@pytest.mark.parametrize("path", PATHS)
async def test_lead_189_control_a_charge_of_hecs_is_still_ended(
    house: House, path: str
) -> None:
    """The charge that HECS started itself is given back at every kind of stop."""
    await charging(house)
    assert options(house) == [CHARGING]
    await through(house, path)
    await house.minutes(5)
    assert options(house) == [CHARGING, NORMAL]
    assert house.mode == NORMAL


@pytest.mark.parametrize("path", PATHS)
async def test_lead_189_control_an_ignored_release_is_still_repeated(
    hass: HomeAssistant, house: House, path: str
) -> None:
    """The inverter ignored the release and nobody chose a mode, so HECS asks again."""
    await charging_then_off(hass, house, lost=1)
    assert options(house) == [CHARGING, NORMAL]
    assert house.mode == CHARGING
    await through(house, path)
    await house.minutes(5)
    assert options(house) == [CHARGING, NORMAL, NORMAL]
    assert house.mode == NORMAL


async def test_lead_189_control_watch_only_still_owes_a_refused_release(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """In Watch only a release that never reached the inverter goes out at the stop."""
    house.pv = 0.0
    await house.add_inverter()
    await house.call("input_select.select_option", MODE, option=CHARGING)
    works = refusing(house, NORMAL)
    owned = {"battery": {"mode": "charge", "kw": 3.0, "owned": True}}
    await restart_with(house, hass_storage, store=owned, watch_only=True, **FRONIUS)
    assert options(house) == [CHARGING, NORMAL]
    assert house.mode == CHARGING
    works()
    await stop(house)
    assert options(house) == [CHARGING, NORMAL, NORMAL]
    assert house.mode == NORMAL
