# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A car that shows its new limit late, and forecasts fetched by a wrong clock."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs import providers

from .common import House
from .test_car_limit import LIMIT, LimitCharger, limit, target, writes
from .test_cars import begin, choose

YEAR = 365 * 86400
T = 1_800_000_000.0

# -------------------------------------------- lead-166: a raise that shows late


@pytest.fixture
async def car(house: House) -> LimitCharger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    return charger


class Sleeper:
    """A car that takes a new limit at once and only shows it when it wakes."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Take over the limit's own action."""
        self.hass = hass
        self.awake = False
        self.holds = 80.0
        hass.services.async_register("input_number", "set_value", self._set)

    async def _set(self, call: ServiceCall) -> None:
        if call.data[ATTR_ENTITY_ID] != LIMIT:
            self._show(call.data[ATTR_ENTITY_ID], call.data["value"])
            return
        self.holds = float(call.data["value"])
        if self.awake:
            self._show(LIMIT, self.holds)

    def _show(self, entity_id: str, value: float) -> None:
        state = self.hass.states.get(entity_id)
        assert state is not None
        self.hass.states.async_set(entity_id, str(float(value)), state.attributes)

    def wake(self) -> None:
        """Show the limit the car really has."""
        self.awake = True
        self._show(LIMIT, self.holds)


async def unplugged_asleep(house: House, car: LimitCharger) -> Sleeper:
    """The limit is raised for a target of 92, and the car leaves without a word."""
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT)
    sleeper = Sleeper(house.hass)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(1)
    assert writes(house) == [95.0]  # up to the limit's own step
    assert limit(house) == 80
    car.plugged = False
    await house.minutes(5)
    assert writes(house) == [95.0]
    return sleeper


async def test_lead_166_a_car_that_shows_the_raise_late_gets_its_limit_back(
    house: House, car: LimitCharger
) -> None:
    """The car wakes after it was unplugged and has 95: the owner's 80 comes back."""
    sleeper = await unplugged_asleep(house, car)
    sleeper.wake()
    assert limit(house) == 95
    await house.minutes(3)
    assert limit(house) == 80
    assert sleeper.holds == 80
    assert writes(house) == [95.0, 80.0]


async def test_lead_166_a_limit_set_by_the_owner_after_leaving_stays(
    house: House, car: LimitCharger
) -> None:
    """The owner picks 90 while HECS still waits for its own 95: 90 stays."""
    sleeper = await unplugged_asleep(house, car)
    sleeper.holds = 90.0
    sleeper.wake()
    await house.minutes(70)
    assert limit(house) == 90
    assert writes(house) == [95.0]


# ---------------------------------------- lead-165: the clock was a year ahead


def fetched(hass: HomeAssistant, ahead: float) -> providers.Forecasts:
    """A house whose last forecast was saved with a clock this far ahead."""
    options: dict[str, Any] = {}
    before = providers.Forecasts(hass, options)
    before.weather = {int(T): (20.0, 0.5)}
    before.fetched_at = before.good_at = T + ahead
    forecasts = providers.Forecasts(hass, options)
    forecasts.load(before.dump())
    return forecasts


async def test_lead_165_forecasts_fetched_while_the_clock_was_ahead(
    hass: HomeAssistant,
) -> None:
    """A forecast from a time to come is asked for again now, not in a year."""
    forecasts = fetched(hass, YEAR)
    assert forecasts.due(T)
    assert forecasts.good_at == T
    # Control: a forecast of a minute ago is fresh.
    assert not fetched(hass, -60).due(T)


async def test_lead_165_a_block_set_while_the_clock_was_ahead(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked too often means a wait of 3 hours, not of a year."""
    forecasts = providers.Forecasts(hass, {"open_meteo": True})
    asked: list[float] = []

    async def too_often() -> None:
        asked.append(1)
        raise providers.ForecastError("Open-Meteo answered 429")

    monkeypatch.setattr(forecasts, "_refresh_open_meteo", too_often)
    await forecasts.async_refresh(T + YEAR)
    await forecasts.async_refresh(T + YEAR + 3 * 3600 - 1)
    assert len(asked) == 1  # control: inside the 3 hours nobody is asked
    await forecasts.async_refresh(T)
    assert len(asked) == 2
    await forecasts.async_refresh(T + 3 * 3600 - 1)
    assert len(asked) == 2
    await forecasts.async_refresh(T + 3 * 3600)
    assert len(asked) == 3
