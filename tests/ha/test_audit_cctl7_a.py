# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A battery mode the owner chose just before a power cut stays the owner's."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, ServiceCall

from custom_components.hecs.const import DOMAIN

from .common import CHARGING, FLAT, FRONIUS, MODE, NORMAL, House
from .test_audit_coord_life import charging, crash, start_again, stop
from .test_audit_ctl_a import charging_then_off, options


@pytest.fixture(autouse=True)
def _no_pauses(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hand back tries again at once. An entity that is away is asked only once."""
    real = asyncio.sleep
    monkeypatch.setattr("custom_components.hecs.coordinator.RELEASE_PAUSE_S", 0)
    monkeypatch.setattr("custom_components.hecs.inverters.WAIT_AVAILABLE_S", 1)
    monkeypatch.setattr(
        "custom_components.hecs.inverters.asyncio.sleep", lambda _s: real(0)
    )


def show(house: House, mode: str) -> None:
    """The inverter's own entity shows this mode, without an order from anybody."""
    old = house.hass.states.get(MODE)
    assert old is not None
    house.hass.states.async_set(MODE, mode, old.attributes)


def on_file(house: House, storage: dict[str, Any]) -> dict[str, Any]:
    """What HECS last saved."""
    assert house.entry is not None
    data: dict[str, Any] = storage[f"{DOMAIN}.{house.entry.entry_id}"]["data"]
    return data


# --------------------------------------------------------------- lead-269


@pytest.mark.parametrize(
    ("minutes", "away"),
    [
        pytest.param(0, False, id="cut_at_once"),
        pytest.param(20, False, id="cut_after_a_regular_save"),
        pytest.param(0, True, id="inverter_back_after_hecs"),
    ],
)
async def test_lead_269_a_charge_of_the_owner_outlives_a_power_cut(
    hass: HomeAssistant,
    house: House,
    hass_storage: dict[str, Any],
    minutes: int,
    away: bool,
) -> None:
    """A mode that the owner chose after HECS let go is left alone after a restart.

    HECS charges, Control goes off and the inverter shows normal. Ten seconds later the
    owner selects a charge from the grid. Then the power fails. HECS sent two orders in
    all: the charge and the release. The third one is the owner's.
    """
    await charging_then_off(hass, house, lost=0)
    await house.tick(seconds=10)
    saved = on_file(house, hass_storage)["battery"]
    assert (saved["mode"], saved["owned"], saved["unsent"]) == ("self_use", True, False)
    await house.call("input_select.select_option", MODE, option=CHARGING)
    house.battery = 3.0
    await house.minutes(minutes)
    await crash(house, hass_storage)
    if away:
        show(house, STATE_UNAVAILABLE)
    await start_again(house)
    await house.minutes(3)
    if away:
        show(house, CHARGING)
    await house.minutes(10)
    assert options(house) == [CHARGING, NORMAL, CHARGING]
    assert house.mode == CHARGING


async def test_lead_269_a_slow_inverter_is_remembered_too(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """The first mode shown after the release is saved, not only one shown at once."""
    await charging_then_off(hass, house, lost=1)
    assert house.mode == CHARGING  # it took the order, but shows it later
    await house.tick(seconds=10)
    show(house, NORMAL)
    await house.tick(seconds=10)
    show(house, CHARGING)  # the owner, in the inverter's own app
    house.battery = 3.0
    await crash(house, hass_storage)
    await start_again(house)
    await house.minutes(13)
    assert options(house) == [CHARGING, NORMAL]


async def test_lead_269_a_release_that_did_nothing_is_sent_again(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """The inverter still shows the charge of HECS, so HECS still has to end it."""
    left = await charging_then_off(hass, house, lost=1000)
    await house.tick(seconds=10)
    await crash(house, hass_storage)
    house.calls.clear()
    left[0] = 0
    await start_again(house)
    await house.minutes(5)
    assert options(house) == [NORMAL]
    assert house.mode == NORMAL


@pytest.mark.parametrize("control", [True, False], ids=["control_on", "control_off"])
async def test_lead_269_a_charge_of_hecs_is_ended_after_a_power_cut(
    house: House, hass_storage: dict[str, Any], control: bool
) -> None:
    """A charge that HECS itself had running is given back once by the next start."""
    await charging(house)
    await house.minutes(16)
    await crash(house, hass_storage)
    on_file(house, hass_storage)["settings"]["control"] = control
    show(house, CHARGING)  # the cut left it so
    house.calls.clear()
    await start_again(house)
    await house.minutes(10)
    assert options(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_lead_269_the_charge_of_hecs_shown_late_is_no_takeover(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """A stop sends the release, the inverter ignores it, and the next start asks again.

    This inverter shows each mode some seconds after the order. So the charge of HECS
    itself came on the screen as a change, and must not count as somebody else's.
    """
    obeys = True

    async def late(call: ServiceCall) -> None:
        """Take the order. The test shows the mode later."""
        if call.data["option"] == NORMAL and obeys:
            show(house, NORMAL)

    await house.add_inverter()
    hass.services.async_register("input_select", "select_option", late)
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.tick()
    assert options(house) == [CHARGING]
    show(house, CHARGING)
    await house.minutes(3)
    obeys = False
    await stop(house)
    assert house.mode == CHARGING
    on_file(house, hass_storage)["settings"]["control"] = False
    house.calls.clear()
    obeys = True
    await start_again(house)
    await house.minutes(5)
    assert options(house) == [NORMAL]
    assert house.mode == NORMAL


async def test_lead_269_a_file_of_an_older_version_acts_as_before(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """Without a saved mode nobody can tell whose charge it is, so HECS ends it."""
    await charging_then_off(hass, house, lost=0)
    await house.tick(seconds=10)
    show(house, CHARGING)
    house.battery = 3.0
    await crash(house, hass_storage)
    on_file(house, hass_storage)["guard"].pop("modes", None)
    house.calls.clear()
    await start_again(house)
    house.battery = None
    await house.minutes(5)
    assert options(house) == [NORMAL]
