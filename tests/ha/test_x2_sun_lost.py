# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sun the selling limit throws away, and a message early enough to use it."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.const import DOMAIN

from .common import SOC, House, at

PHONE = "notify.test_phone"
LIMITED: dict[str, Any] = {"export_limit": 0.5}


class Phone:
    """Collects what was sent."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Register as a notify action."""
        self.got: list[str] = []
        hass.services.async_register("notify", "test_phone", self.hear)

    async def hear(self, call: ServiceCall) -> None:
        """One message."""
        self.got.append(call.data["message"])


@pytest.fixture(autouse=True)
def _bright(sky: Any) -> None:
    """More sun than the battery, the house and the selling limit can take."""
    sky.peak = 1100.0


@pytest.fixture
def phone(hass: HomeAssistant) -> Phone:
    """A phone."""
    return Phone(hass)


async def morning(house: House, options: dict[str, Any]) -> None:
    """Early on a bright day with a full battery."""
    house.freezer.move_to(at("2026-06-10T07:30"))
    house.soc = 95
    await house.start(options)
    await house.tick()


async def test_sun_lost_today(house: House) -> None:
    await morning(house, LIMITED)
    lost = float(house.state("sensor", "sun_lost_today"))
    assert lost > 2
    attrs = house.attributes("sensor", "sun_lost_today")
    assert attrs["tomorrow_kwh"] > 2
    assert attrs["from"] < attrs["until"]
    assert len(attrs["from"]) == 5
    assert house.sent() == []


async def test_nothing_lost_without_a_limit(house: House) -> None:
    await morning(house, {})
    assert float(house.state("sensor", "sun_lost_today")) == 0
    attrs = house.attributes("sensor", "sun_lost_today")
    assert attrs["from"] is None
    assert attrs["until"] is None


async def test_the_message_once_a_day(house: House, phone: Phone) -> None:
    await morning(house, {**LIMITED, "notify": [PHONE], "alerts": ["sun_lost"]})
    await house.minutes(10)
    (text,) = phone.got
    attrs = house.attributes("sensor", "sun_lost_today")
    assert text.startswith("About ")
    assert "kWh of sun will be thrown away today because of the selling limit" in text
    assert text.endswith(f"Run something between {attrs['from']} and {attrs['until']}.")
    await house.minutes(60)
    assert len(phone.got) == 1


async def test_no_message_unless_asked_for(house: House, phone: Phone) -> None:
    """Sun lost is not in the default alerts, so an upgrade sends nothing new."""
    await morning(house, {**LIMITED, "notify": [PHONE], "alerts": ["morning"]})
    await house.minutes(10)
    assert not any("thrown away" in text for text in phone.got)


async def test_too_late_to_act_says_nothing(house: House, phone: Phone) -> None:
    house.freezer.move_to(at("2026-06-10T12:00"))
    house.soc = 95
    await house.start({**LIMITED, "notify": [PHONE], "alerts": ["sun_lost"]})
    await house.minutes(10)
    assert phone.got == []


async def test_a_restart_and_an_unknown_level(
    house: House, hass_storage: dict[str, Any]
) -> None:
    await morning(house, LIMITED)
    before = house.state("sensor", "sun_lost_today")
    entry = house.entry
    assert entry is not None
    assert await house.hass.config_entries.async_unload(entry.entry_id)
    hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"].pop("foresight", None)
    assert await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert house.state("sensor", "sun_lost_today") == before
    house.silent = True
    house.hass.states.async_set(SOC, "unavailable")
    await house.minutes(2)
    assert house.state("sensor", "sun_lost_today") != ""
    assert house.sent() == []


async def test_the_words(house: House) -> None:
    await morning(house, LIMITED)
    attrs = house.attributes("sensor", "sun_lost_today")
    assert attrs["friendly_name"].endswith("Forecast solar curtailment remaining today")
    assert attrs["unit_of_measurement"] == "kWh"
