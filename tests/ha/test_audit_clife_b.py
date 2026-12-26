# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What HECS knows after a restart."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from homeassistant.core import ServiceCall, SupportsResponse

from custom_components.hecs.const import DOMAIN

from .common import CHARGING, FLAT, FRONIUS, GRID, NORMAL, House, at
from .insight_helpers import notes, reload, restart_with, saved_day
from .test_audit_coord_life import SELECT, charging, crash, start_again, stop
from .test_loads import add_pump, pump

WORKDAY = "binary_sensor.test_workday"
MONDAY = date(2026, 6, 8)
ENDED = "hecs_charge_ended"

# 0.60 on weekdays from 07:00 to 22:00, and 0.20 at any other time.
WEEKDAYS: dict[str, Any] = {
    "plan_type": "tou",
    "plan_name": "Test plan",
    "base_rate": 0.20,
    "export_rate": 0.0,
    "supply": 1.0,
    "windows": [
        {
            "name": "Day",
            "rate": 0.60,
            "start": "07:00",
            "end": "22:00",
            "days": "weekdays",
            "months": [],
            "direction": "import",
        }
    ],
}
NO_BATTERY: dict[str, Any] = {
    "has_battery": False,
    "battery_power": [],
    "battery_soc": None,
}


def add_workday(house: House, *off: date) -> None:
    """A pretend Workday integration that knows these weekdays off."""

    async def check(call: ServiceCall) -> dict[str, Any]:
        day = date.fromisoformat(str(call.data["check_date"]))
        return {WORKDAY: {"workday": day.weekday() < 5 and day not in off}}

    house.hass.services.async_register(
        "workday", "check_date", check, supports_response=SupportsResponse.ONLY
    )


# ------------------------------------------------------------------ life-07


@pytest.mark.parametrize(
    ("off", "price"),
    [
        pytest.param([], 0.60, id="ordinary_monday_control"),
        pytest.param([MONDAY], 0.20, id="holiday"),
    ],
)
async def test_life_07_a_holiday_keeps_its_price_over_a_reload(
    house: House, off: list[date], price: float
) -> None:
    """A public holiday has weekend prices, also in the first hour after a reload."""
    house.freezer.move_to(at("2026-06-08T12:07:10"))
    add_workday(house, *off)
    house.load, house.soc = 2.0, 0.0
    await house.start({**NO_BATTERY, "plan": WEEKDAYS, "workday": WORKDAY})
    await house.tick()
    assert float(house.state("sensor", "price")) == price
    house.freezer.tick(60)
    house.report()
    await reload(house)
    await house.minutes(6)
    assert float(house.state("sensor", "price")) == price
    # All of it was bought at one price, before and after the reload.
    rows = house.hub.ledger.rows.values()
    kwh = sum(r.grid_in for r in rows)
    assert kwh > 0.2
    assert sum(r.cost for r in rows) == pytest.approx(kwh * price, abs=0.001)


async def test_life_07_workday_counts_as_soon_as_it_is_chosen(house: House) -> None:
    """An owner who picks Workday on a holiday sees the holiday's price at once."""
    house.freezer.move_to(at("2026-06-08T12:07:10"))
    add_workday(house, MONDAY)
    entry = await house.start({**NO_BATTERY, "plan": WEEKDAYS})
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.60
    house.hass.config_entries.async_update_entry(
        entry, options={**entry.options, "workday": WORKDAY}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.20


@pytest.mark.parametrize("error", [RuntimeError, KeyError, ValueError])
async def test_life_07_a_workday_with_a_fault_does_not_stop_the_start(
    house: House, error: type[Exception]
) -> None:
    """HECS starts and uses the weekday price when Workday cannot answer."""
    house.freezer.move_to(at("2026-06-08T12:07:10"))

    async def broken(_call: ServiceCall) -> dict[str, Any]:
        raise error("a bug")

    house.hass.services.async_register(
        "workday", "check_date", broken, supports_response=SupportsResponse.ONLY
    )
    await house.start({**NO_BATTERY, "plan": WEEKDAYS, "workday": WORKDAY})
    await house.tick()
    assert float(house.state("sensor", "price")) == 0.60


@pytest.mark.parametrize(
    ("off", "energy"),
    [
        # 24 hours of 1 kWh: 9 at 0.20 and 15 at 0.60, or all 24 at 0.20.
        pytest.param([], 10.80, id="ordinary_monday_control"),
        pytest.param([MONDAY], 4.80, id="holiday"),
    ],
)
async def test_life_07_a_holiday_earlier_in_the_month_keeps_its_price(
    house: House, hass_storage: dict[str, Any], off: list[date], energy: float
) -> None:
    """After a restart on Friday, Monday's holiday still has weekend prices.

    The battery ran the house on that day, so what it saved depends on the price.
    """
    house.freezer.move_to(at("2026-06-12T00:05:10"))
    add_workday(house, *off)
    house.load = 0.0
    monday = saved_day(MONDAY, load=1.0, batt_out=1.0)
    await restart_with(house, hass_storage, rows=monday, plan=WEEKDAYS, workday=WORKDAY)
    month = house.hub.data.month
    assert month.no_battery - month.supply == pytest.approx(energy, abs=0.01)


# ------------------------------------------------------------------ life-11


@pytest.mark.parametrize(
    ("loads", "mode"),
    [
        pytest.param({"pump": "cheap"}, "cheap", id="good_control"),
        pytest.param(["x"], "solar", id="list"),
        pytest.param("x", "solar", id="text"),
        pytest.param({"pump": ["cheap"]}, "solar", id="wrong_mode"),
    ],
)
async def test_life_11_a_damaged_loads_setting_is_ignored(
    house: House, hass_storage: dict[str, Any], loads: Any, mode: str
) -> None:
    """A saved part with the wrong shape is ignored, and the rest is still used."""
    await add_pump(house)
    entry = await house.start(parts=[pump(mode="solar")])
    await stop(house)
    settings = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["settings"]
    settings.update({"loads": loads, "reserve": 35.0})
    await house.hass.config_entries.async_setup(entry.entry_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state.name == "LOADED"
    assert house.hub.reserve_soc == 35.0
    assert house.hub.loads["pump"].mode == mode


@pytest.mark.parametrize(
    "morning",
    [
        pytest.param({"tables": {}, "total": 0.0}, id="good_control"),
        pytest.param({}, id="no_tables"),
        pytest.param({"tables": ["x"], "total": 1.0}, id="list"),
        pytest.param({"tables": {"x": 3}, "total": 1.0}, id="table_of_numbers"),
        pytest.param({"tables": {}, "total": None}, id="no_total"),
    ],
)
async def test_life_11_a_damaged_morning_forecast_does_not_spoil_the_day(
    house: House, hass_storage: dict[str, Any], morning: dict[str, Any]
) -> None:
    """The day is closed at midnight, also when the saved forecast was damaged."""
    house.freezer.move_to(at("2026-06-10T23:58:10"))
    day = {"day": "2026-06-10", "fair": True, **morning}
    rows = saved_day(date(2026, 6, 10), load=1.0, grid_in=1.0)
    await restart_with(house, hass_storage, rows=rows, store={"morning": day})
    closed: list[str] = []
    house.hub.day_listeners.append(lambda: closed.append("closed"))
    await house.minutes(3)
    assert closed == ["closed"]


# --------------------------------------------------------------- control-13


@pytest.mark.parametrize("sudden", [False, True], ids=["reload", "power_cut"])
async def test_control_13_a_request_that_a_restart_ended_is_told(
    house: House, hass_storage: dict[str, Any], sudden: bool
) -> None:
    """Charge battery now ends with a restart, and the owner is told so."""
    await charging(house)  # to 95%, for ten hours
    assert ENDED not in notes(house.hass)
    if sudden:
        await crash(house, hass_storage)
    else:
        await stop(house)
    house.calls.clear()
    await start_again(house)
    await house.minutes(10)
    # It never starts to buy power again by itself.
    assert house.mode == NORMAL
    assert CHARGING not in [data["option"] for _, data in house.sent(SELECT)]
    assert notes(house.hass).get(ENDED) == (
        "You asked HECS to charge the battery to 95%. That ended when HECS "
        "restarted. Ask again if you still want it."
    )
    # Asked again: it charges, and the note goes.
    await house.call("hecs.charge_battery", target=95, power=3, hours=10)
    await house.minutes(5)
    assert house.mode == CHARGING
    assert ENDED not in notes(house.hass)


async def test_control_13_a_request_just_made_is_told_after_a_power_cut(
    house: House, hass_storage: dict[str, Any]
) -> None:
    """The request is on disk within seconds, also while a missing meter holds it up."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.control()
    await house.minutes(2)
    real = house.report

    def lost(seconds: float = 0) -> None:
        real(seconds)
        house.hass.states.async_set(GRID, "unavailable")

    house.report = lost  # type: ignore[method-assign]
    await house.tick()
    house.calls.clear()
    await house.call("hecs.charge_battery", target=90)
    await house.tick(seconds=10)
    assert house.sent() == []
    await crash(house, hass_storage)
    house.report = real  # type: ignore[method-assign]
    await start_again(house)
    assert "to 90%" in notes(house.hass).get(ENDED, "")


@pytest.mark.parametrize("how", ["back_to_auto", "reached", "control_off"])
async def test_control_13_nothing_is_told_about_a_request_that_was_over(
    house: House, how: str
) -> None:
    """A request that ended before the restart needs no note after it."""
    await charging(house)
    if how == "reached":
        house.soc = 96.0
    elif how == "control_off":
        await house.control(on=False)
    else:
        await house.call("hecs.back_to_auto")
    await house.minutes(3)
    assert house.hub.override is None
    await stop(house)
    await start_again(house)
    assert ENDED not in notes(house.hass)


async def test_control_13_watch_only_does_not_say_to_ask_again(house: House) -> None:
    """In Watch only HECS cannot charge, so the note does not invite to ask again."""
    await charging(house)
    assert house.entry
    house.hass.config_entries.async_update_entry(
        house.entry, options={**house.entry.options, "watch_only": True}
    )
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert house.hub.watch_only
    assert notes(house.hass).get(ENDED) == (
        "You asked HECS to charge the battery to 95%. That ended when HECS restarted."
    )
