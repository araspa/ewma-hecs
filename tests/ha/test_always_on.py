# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Always-on use: what the house draws at rest, from the quiet hours of each night."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from custom_components.hecs.const import DOMAIN

from .common import FRONIUS, House, at
from .insight_helpers import nights, reload, restart_with
from .test_alerts import PHONE, Phone

DAY = date(2026, 6, 9)  # the last night before the house fixture's Wednesday


def resting(*kws: float, told: bool = False) -> dict[str, Any]:
    """A stored insight block with closed nights up to DAY."""
    return {
        "insight": {
            "baseload": {"nights": nights(DAY, *kws), "hours": []},
            "rising_told": told,
            "replay_told": True,
        }
    }


@pytest.fixture
def phone(hass: HomeAssistant) -> Phone:
    """A phone that collects the messages."""
    return Phone(hass)


RISEN = (0.3,) * 21 + (0.5,) * 7  # three quiet weeks, then 200 W more


async def test_unknown_until_three_nights_then_a_real_night_counts(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """Two nights on disk and one lived through: the third night shows the value."""
    await restart_with(house, hass_storage, store=resting(0.4, 0.6))
    assert house.state("sensor", "always_on") == STATE_UNKNOWN
    await house.minutes(3 * 60 + 58)  # hours 1 to 4 lived through, at 0.5 kW
    assert house.state("sensor", "always_on") == STATE_UNKNOWN  # before 05:00
    await house.minutes(4)
    assert float(house.state("sensor", "always_on")) == 500
    attrs = house.attributes("sensor", "always_on")
    assert attrs["unit_of_measurement"] == "W"
    assert attrs["yearly_kwh"] == 4380
    assert attrs["yearly_cost"] > 0
    assert attrs["rising"] is False
    await reload(house)
    assert float(house.state("sensor", "always_on")) == 500  # kept over a restart


async def test_a_rise_is_told_once(
    house: House, hass_storage: dict[str, Any], phone: Phone
) -> None:
    """200 W more at rest is said once, not again after a restart, and clears."""
    house.freezer.move_to(at("2026-06-10T10:00"))
    await restart_with(
        house, hass_storage, store=resting(*RISEN), notify=[PHONE], alerts=["health"]
    )
    await house.minutes(5)
    told = [m for m in phone.got if "at rest" in m]
    assert told == [
        "The house now uses 200 W more at rest than it did. Something new is left on."
    ]
    attrs = house.attributes("sensor", "always_on")
    assert (attrs["rising"], attrs["change_w"]) == (True, 200)
    await reload(house)
    await house.minutes(5)
    assert [m for m in phone.got if "at rest" in m] == told
    house.hub.insight.baseload.load({"nights": nights(DAY, *(0.5,) * 28)})
    await house.minutes(1)
    assert house.hub.insight.rising_told is False  # ready for the next rise
    assert house.attributes("sensor", "always_on")["rising"] is False


async def test_no_message_unless_asked(
    house: House, hass_storage: dict[str, Any], phone: Phone
) -> None:
    """The rise is a health message: without health messages it stays quiet."""
    house.freezer.move_to(at("2026-06-10T10:00"))
    await restart_with(
        house, hass_storage, store=resting(*RISEN), notify=[PHONE], alerts=[]
    )
    await house.minutes(5)
    assert [m for m in phone.got if "at rest" in m] == []
    assert house.attributes("sensor", "always_on")["rising"] is True


async def test_upgrade_from_1_5_without_saved_state(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """A store from 1.5.0 has no insight block: unknown, no error, saved next time."""
    await restart_with(house, hass_storage, drop=("insight",))
    assert house.state("sensor", "always_on") == STATE_UNKNOWN
    attrs = house.attributes("sensor", "always_on")
    assert attrs["yearly_kwh"] is None
    assert attrs["change_w"] is None
    await reload(house)
    assert house.entry is not None
    saved = hass_storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    assert saved["insight"]["baseload"] == {"nights": [], "hours": []}


async def test_watch_only_writes_nothing(
    house: House, hass_storage: dict[str, Any], phone: Phone
) -> None:
    """A rise found in Watch only sends a message at most, never a device write."""
    await house.add_inverter()
    house.freezer.move_to(at("2026-06-10T10:00"))
    await restart_with(
        house,
        hass_storage,
        store=resting(*RISEN),
        notify=[PHONE],
        alerts=["health"],
        watch_only=True,
        **FRONIUS,
    )
    await house.minutes(10)
    assert [m for m in phone.got if "at rest" in m]
    assert house.sent() == []
