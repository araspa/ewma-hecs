# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS leaves behind when it goes, and one wording for one problem."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.guard import UNTESTED
from custom_components.hecs.inverters import InverterError

from .common import FLAT, FRONIUS, House
from .insight_helpers import notes
from .test_audit_clife2_b import leave
from .test_audit_coord_life import wrap
from .test_audit_ctl_b import settle
from .test_car_limit import LIMIT, LimitCharger, limit, target, writes
from .test_cars import TRACKER, begin, choose
from .test_load_boost import TANK, setting, sunny
from .test_load_boost import writes as heats

SET, HEAT = "input_number.set_value", "water_heater.set_temperature"


@pytest.fixture
async def car(house: House) -> LimitCharger:
    """A car with a charge limit of its own, at 80 %. The battery is full."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    return charger


# ------------------------------------------------------------------- lead-92


async def test_lead_92_health_tells_one_problem_in_one_way(
    house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An inverter that stays away for 40 minutes is one line, also in the note."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()

    async def away(*_args: Any) -> None:
        raise InverterError("The inverter is away")

    monkeypatch.setattr(house.hub.inverter, "send", away)
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    line = "The inverter did not take the order: The inverter is away"
    # Nobody pressed the battery test here. That is a second, separate line.
    both = {line, UNTESTED}
    for _ in range(80):
        await house.tick()
        assert set(house.state("sensor", "health").split("; ")) == both
    told = notes(house.hass)["hecs_health"]
    assert {text.removeprefix("- ") for text in told.splitlines()} == both
    assert house.sent() == []


# ------------------------------------------------------------------ lead-113


def owed(house: House) -> list[str]:
    """Every note about a setting that HECS could not put back."""
    return [text for text in notes(house.hass).values() if "put back" in text]


def not_put_back(what: str) -> str:
    """The whole text the owner reads."""
    return f"HECS stopped, but could not put back {what}. Please check it yourself."


async def refuse(_call: ServiceCall) -> None:
    """A device that is there, but takes no new setting."""
    raise ConnectionError("No answer")


@pytest.mark.parametrize("gone", ["disabled", "deleted"])
@pytest.mark.parametrize(
    ("tank", "sent", "left"),
    [("answers", [60], 60), ("refuses", [60], 70), ("unavailable", [], None)],
)
async def test_lead_113_a_tank_that_stays_hot_is_told(
    hass: HomeAssistant,
    house: House,
    gone: str,
    tank: str,
    sent: list[float],
    left: float | None,
) -> None:
    """HECS heated a tank to 70 instead of 60 degrees, and cannot put it back."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    assert setting(hass) == 70
    house.calls.clear()
    if tank == "refuses":
        wrap(house, HEAT, refuse)
    elif tank == "unavailable":
        hass.states.async_set(TANK, "unavailable")
    await leave(house, gone)
    assert heats(house) == sent
    if left is not None:
        assert setting(hass) == left
    what = "the set temperature of Test tank (60°C)"
    assert owed(house) == ([] if tank == "answers" else [not_put_back(what)])


@pytest.mark.parametrize(
    ("trouble", "sent"),
    [("none", [80.0]), ("refuses", [80.0]), ("unavailable", []), ("away", [])],
)
async def test_lead_113_a_car_limit_that_stays_raised_is_told(
    hass: HomeAssistant,
    house: House,
    car: LimitCharger,
    trouble: str,
    sent: list[float],
) -> None:
    """HECS raised a car's limit from 80 to 95 %, and cannot put it back."""
    hass.states.async_set(TRACKER, "home")
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, tracker=TRACKER)
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert limit(house) == 95
    house.calls.clear()
    if trouble == "refuses":
        wrap(house, SET, refuse)
    elif trouble == "unavailable":
        hass.states.async_set(LIMIT, "unavailable")
    elif trouble == "away":
        hass.states.async_set(TRACKER, "not_home")
    await leave(house, "disabled")
    assert writes(house) == sent
    what = "the charge limit of Test car (80%)"
    assert owed(house) == ([] if trouble == "none" else [not_put_back(what)])


async def test_lead_113_the_note_goes_once_it_was_put_back(
    hass: HomeAssistant, house: House
) -> None:
    """The tank is away when HECS is disabled, and back when HECS is deleted."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    old = hass.states.get(TANK)
    assert old
    house.calls.clear()
    hass.states.async_set(TANK, "unavailable")
    await leave(house, "disabled")
    assert len(owed(house)) == 1
    hass.states.async_set(TANK, old.state, old.attributes)
    house.freezer.tick(600)
    await leave(house, "deleted")
    assert heats(house) == [60]
    assert setting(hass) == 60
    assert owed(house) == []


async def test_lead_113_the_note_goes_when_hecs_is_back(
    hass: HomeAssistant, house: House
) -> None:
    """HECS that is enabled again looks after the tank itself, so the note goes."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    old = hass.states.get(TANK)
    assert old
    hass.states.async_set(TANK, "unavailable")
    await leave(house, "disabled")
    assert len(owed(house)) == 1
    hass.states.async_set(TANK, old.state, old.attributes)
    house.freezer.tick(120)
    house.report()
    assert house.entry
    await hass.config_entries.async_set_disabled_by(house.entry.entry_id, None)
    await settle(hass)
    assert owed(house) == []


async def test_lead_113_a_temperature_the_owner_chose_is_no_news(
    hass: HomeAssistant, house: House
) -> None:
    """Somebody who set the tank to 55 while it was raised is told nothing."""
    await sunny(hass, house)
    await house.control()
    await house.minutes(5)
    await house.call(HEAT, TANK, temperature=55)
    house.calls.clear()
    await leave(house, "disabled")
    assert heats(house) == []
    assert setting(hass) == 55
    assert owed(house) == []
