# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Set-up pages must refuse settings that fight each other and survive bad luck."""

from __future__ import annotations

import asyncio
from types import MappingProxyType
from typing import Any

import pytest
from homeassistant.config_entries import SOURCE_RECONFIGURE, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import second_opinion
from custom_components.hecs.const import DOMAIN

from .common import BASE, BATTERY, FLAT, GRID, SOC, SOLAR
from .test_config_flow import (  # noqa: F401
    BILL,
    EN,
    PLACE,
    Reader,
    Walk,
    meters,
    network,
    part,
    settings,
    to_plan,
)


def _made(
    hass: HomeAssistant, options: dict[str, Any] | None = None
) -> MockConfigEntry:
    """HECS, already set up but not running."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="HECS", options=dict(BASE if options is None else options)
    )
    entry.add_to_hass(hass)
    return entry


def _add(hass: HomeAssistant, entry: MockConfigEntry, what: str, **data: Any) -> str:
    """A car, load or appliance that is already there. Returns its id."""
    made = ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type=what,
        title=str(data["name"]),
        unique_id=None,
    )
    hass.config_entries.async_add_subentry(entry, made)
    return made.subentry_id


async def _change(
    hass: HomeAssistant, entry: MockConfigEntry, kind: str, subentry_id: str
) -> Walk:
    """The form for a car, load or appliance that is already there."""
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (entry.entry_id, kind),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry_id},
    )
    return Walk(manager, EN["config_subentries"][kind], result)


# ------------------------------------------------------------------- setup-05


def _garage(hass: HomeAssistant) -> tuple[MockConfigEntry, str]:
    """One car with its own charger switch and one pool pump. Returns the pool's id."""
    entry = _made(hass)
    _add(
        hass,
        entry,
        "car",
        name="Car",
        switch="switch.charger",
        start_actions=[
            {"action": "switch.turn_on", "target": {"entity_id": "switch.relay"}}
        ],
    )
    pool = _add(hass, entry, "load", name="Pool", kind="pool", entity="switch.pool")
    return entry, pool


@pytest.mark.parametrize("taken", ["switch.charger", "switch.relay", "switch.pool"])
async def test_setup_05_a_load_cannot_share_a_switch(
    hass: HomeAssistant, place: str, taken: str
) -> None:
    """A load is refused a switch that a car or another load already switches."""
    entry, _ = _garage(hass)
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Heater", kind="other")
    await walk.answer("details", entity=taken)
    assert walk.result.get("errors") == {"entity": "switch_in_use"}
    assert len(entry.subentries) == 2
    # Control: a switch of its own is fine.
    await walk.answer("details", entity="switch.heater")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY


async def test_setup_05_aircon_cannot_share_a_switch(
    hass: HomeAssistant, place: str
) -> None:
    """Air-con follows the same one-switch rule as other loads."""
    entry, _ = _garage(hass)
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Lounge", kind="ac")
    await walk.answer("aircon", entity="switch.charger")
    assert walk.result.get("errors") == {"entity": "switch_in_use"}


async def test_setup_05_a_car_cannot_take_a_load_switch(
    hass: HomeAssistant, place: str
) -> None:
    """A car is refused a charger switch that a load already switches."""
    entry, _ = _garage(hass)
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Second")
    answers = {
        "name": "Second",
        "plugged": "binary_sensor.second_plug",
        "tracker": "device_tracker.second",
    }
    await walk.answer("charger", switch="switch.pool", **answers)
    assert walk.result.get("errors") == {"switch": "vehicle_mapping"}
    # Control: a switch of its own is fine.
    await walk.answer("charger", switch="switch.second", **answers)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY


async def test_setup_05_control_a_load_keeps_its_own_switch(
    hass: HomeAssistant, place: str
) -> None:
    """Changing a load does not count its own switch against it."""
    entry, pool = _garage(hass)
    walk = await _change(hass, entry, "load", pool)
    await walk.answer("details", name="Pool pump")
    assert walk.result["type"] is FlowResultType.ABORT
    assert walk.result["reason"] == "reconfigure_successful"


# ------------------------------------------------------------------- setup-06


@pytest.mark.parametrize(
    ("cool_to", "too_hot", "heat_to", "too_cold"),
    [
        (20, 24, 26, 25),  # 24.5 degrees is both too hot and too cold
        (22, 24, 25, 18),  # warming up would pass too hot
        (17, 26, 21, 18),  # cooling down would pass too cold
    ],
)
async def test_setup_06_comfort_limits_cannot_overlap(
    hass: HomeAssistant,
    place: str,
    cool_to: float,
    too_hot: float,
    heat_to: float,
    too_cold: float,
) -> None:
    """Neither heating nor cooling may aim past the limit that starts the other."""
    walk = await part(hass, _made(hass), "load")
    await walk.answer("user", name="Lounge", kind="ac")
    await walk.answer(
        "aircon",
        entity="climate.lounge",
        cool_to=cool_to,
        too_hot=too_hot,
        heat_to=heat_to,
        too_cold=too_cold,
    )
    assert walk.result.get("errors") == {"base": "comfort_order"}


async def test_setup_06_control_targets_on_the_limits_are_saved(
    hass: HomeAssistant, place: str
) -> None:
    """A target that stops exactly at the other limit starts nothing, so it is fine."""
    walk = await part(hass, _made(hass), "load")
    await walk.answer("user", name="Lounge", kind="ac")
    await walk.answer(
        "aircon",
        entity="climate.lounge",
        cool_to=20,
        too_hot=24,
        heat_to=24,
        too_cold=20,
    )
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY


# ------------------------------------------------------------------- setup-09


@pytest.mark.parametrize("asleep", ["unavailable", "unknown"])
async def test_setup_09_a_sleeping_appliance_can_be_renamed(
    hass: HomeAssistant, place: str, asleep: str
) -> None:
    """A plug that is offline for now does not block a change of name."""
    entry = _made(hass)
    washer = _add(hass, entry, "appliance", name="Washer", power="sensor.washer")
    hass.states.async_set("sensor.washer", asleep)
    walk = await _change(hass, entry, "appliance", washer)
    await walk.answer("reconfigure", name="Laundry")
    assert walk.result.get("errors") is None
    assert entry.subentries[washer].title == "Laundry"


async def test_setup_09_control_text_is_still_refused(
    hass: HomeAssistant, place: str
) -> None:
    """A sensor that shows words is not a power sensor."""
    hass.states.async_set("sensor.washer", "rinsing")
    walk = await part(hass, _made(hass), "appliance")
    await walk.answer("user", name="Washer", power="sensor.washer")
    assert walk.errors == {"power": "no_reading"}


# ------------------------------------------------------------------- setup-10


def _link(reads: list[str], host: str = PLACE.host) -> dict[str, Any]:
    """A saved direct connection that reads these things."""
    return {
        **PLACE.as_dict(),
        "host": host,
        "model": "SolaX",
        "modes": ["self_use", "charge"],
        "capacity": 10,
        "max_charge": 5,
        "max_discharge": 5,
        "reads": reads,
    }


async def _forget_first(hass: HomeAssistant, entry: MockConfigEntry) -> Walk:
    """Tick the first direct connection, forget it and carry on."""
    walk = await (await settings(hass, entry)).choose("init", "connect")
    await walk.choose("connect", "disconnect")
    await walk.answer("disconnect", devices=["0"])
    return await walk.choose("connect", "connect_done")


@pytest.mark.usefixtures("network")
async def test_setup_10_forgetting_the_only_meters_asks_for_new_ones(
    hass: HomeAssistant, place: str
) -> None:
    """A meter that nothing reads any more is asked for before saving."""
    meters(hass)
    options = {
        "has_solar": True,
        "has_battery": True,
        "links": [_link(["grid", "pv", "soc", "battery"])],
        "inverter": "direct",
        "plan": FLAT,
    }
    entry = _made(hass, options)
    walk = await _forget_first(hass, entry)
    assert walk.result["type"] is FlowResultType.FORM, "saved a home with no meters"
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("solar", solar_power=[SOLAR])
    await walk.answer(
        "battery",
        battery_soc=SOC,
        battery_power=[BATTERY],
        capacity=10,
        max_charge=5,
        max_discharge=5,
    )
    await walk.answer("check")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["links"] == []
    assert entry.options["inverter"] == "none"
    assert entry.options["grid_power"] == [GRID]
    assert entry.options["solar_power"] == [SOLAR]
    assert entry.options["battery_power"] == [BATTERY]
    assert entry.options["battery_soc"] == SOC


@pytest.mark.usefixtures("network")
async def test_setup_10_only_the_lost_meter_is_asked_for(
    hass: HomeAssistant, place: str
) -> None:
    """Meters that sensors already cover are not asked about again."""
    meters(hass)
    options = {k: v for k, v in BASE.items() if k != "solar_power"}
    entry = _made(hass, {**options, "links": [_link(["grid", "pv"])]})
    walk = await _forget_first(hass, entry)
    assert walk.result["type"] is FlowResultType.FORM, "saved without a solar meter"
    await walk.answer("solar", solar_power=[SOLAR])
    await walk.answer("check")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["solar_power"] == [SOLAR]


@pytest.mark.usefixtures("network")
async def test_setup_10_control_a_meter_another_link_reads_is_not_asked(
    hass: HomeAssistant, place: str
) -> None:
    """Forgetting one of two inverters that both read the grid saves at once."""
    options = {k: v for k, v in BASE.items() if k != "grid_power"}
    links = [_link(["grid"]), _link(["grid"], "10.0.0.22")]
    entry = _made(hass, {**options, "links": links})
    walk = await _forget_first(hass, entry)
    # The other inverter still controls the battery, so only that page follows.
    assert walk.step == "inverter"


# ---------------------------------------------------------------------- ai-07


async def _ask_for_bill(hass: HomeAssistant) -> Walk:
    """The page where the bill lines are pasted."""
    hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    walk = await to_plan(hass)
    return await walk.answer("plan", template="bill", price_unit="small")


@pytest.mark.parametrize("failure", [ValueError("odd"), TimeoutError()])
async def test_ai_07_any_provider_error_leads_back_to_the_form(
    hass: HomeAssistant,
    place: str,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
) -> None:
    """Whatever the AI provider raises, the page says the bill could not be read."""
    monkeypatch.setattr(
        "homeassistant.components.ai_task.async_generate_data", Reader(failure)
    )
    walk = await _ask_for_bill(hass)
    await walk.answer("plan_bill", ai_task="ai_task.test", bill=BILL)
    assert walk.step == "plan_bill"
    assert walk.errors == {"base": "bill_unread"}


async def test_ai_07_a_silent_provider_is_given_up_on(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page does not wait for ever for an AI that never answers."""
    never = asyncio.Event()

    async def silent(_hass: HomeAssistant, **_question: Any) -> None:
        await never.wait()

    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", silent)
    monkeypatch.setattr(second_opinion, "PROVIDER_WAIT_S", 0.05)
    walk = await _ask_for_bill(hass)
    waiting = asyncio.ensure_future(
        walk.answer("plan_bill", ai_task="ai_task.test", bill=BILL)
    )
    done, _ = await asyncio.wait({waiting}, timeout=5)
    if not done:
        waiting.cancel()
    assert done, "still waiting for the AI after 5 seconds"
    assert walk.errors == {"base": "bill_unread"}
