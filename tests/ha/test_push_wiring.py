# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Phone alerts at the moment each event starts: once, then taken away."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from custom_components.hecs import guard as guard_module
from custom_components.hecs.const import (
    PUSH_CAR_LIMIT_BACK,
    PUSH_CAR_LIMIT_FAILED,
    PUSH_CAR_READY,
    PUSH_CHARGER_NO_POWER,
    PUSH_HOT_WATER,
    PUSH_NEGATIVE_PRICE,
    PUSH_POOL,
    PUSH_REPLAY,
    PUSH_SELF_TEST,
    PUSH_SOURCE_SILENT,
    PUSH_STEPPED_ASIDE,
    PUSH_STORM_SEEN,
    PUSH_STORM_WATCH,
)
from custom_components.hecs.push import MESSAGES, tag

from .common import FLAT, FRONIUS, SOC, TOU, House, at
from .insight_helpers import notes, reload, restart_with, saved_days
from .test_car_limit import LIMIT, LimitCharger, target
from .test_cars import Charger, begin, choose
from .test_load_boost import TANK, add_tank, tank
from .test_loads import PUMP, add_pump, pump
from .test_outside import holding, something_else_charges
from .test_push import PHONE, Mobile, chosen, push_of, settle
from .test_selftest import press, ready
from .test_storm_watch import STORM, WARNINGS

NEW = (
    PUSH_STEPPED_ASIDE,
    PUSH_SELF_TEST,
    PUSH_STORM_WATCH,
    PUSH_STORM_SEEN,
    PUSH_SOURCE_SILENT,
    PUSH_NEGATIVE_PRICE,
    PUSH_CAR_LIMIT_BACK,
    PUSH_CAR_LIMIT_FAILED,
    PUSH_CAR_READY,
    PUSH_CHARGER_NO_POWER,
    PUSH_HOT_WATER,
    PUSH_POOL,
    PUSH_REPLAY,
)
VALUES = dict.fromkeys(
    ("reason", "text", "name", "minutes", "price", "until", "level", "limit", "temp"),
    "1",
)
DAY = date(2026, 6, 9)  # the last whole day before the house fixture's Wednesday


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


def title(key: str) -> str:
    return MESSAGES[key].title


def told(phone: Mobile, key: str) -> list[dict[str, Any]]:
    """The messages of one kind."""
    return [c for c in phone.got if c["data"]["tag"].startswith(f"hecs_{key}")]


def tags(calls: Sequence[dict[str, Any]]) -> list[str]:
    return [c["data"]["tag"] for c in calls]


# ------------------------------------------------------------- the keys


def test_a_tag_names_what_it_is_about() -> None:
    assert tag("car_ready") == "car_ready"
    assert tag("car_ready", "car") == "car_ready_car"
    assert tag("car_ready", "") == "car_ready"


async def test_each_car_has_its_own_tag(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    await house.start(chosen())
    push = push_of(house)
    assert push.tell(PUSH_CAR_READY, part="one", name="One", level="80%")
    assert push.tell(PUSH_CAR_READY, part="two", name="Two", level="90%")
    assert not push.tell(PUSH_CAR_READY, part="one", name="One", level="80%")
    push.clear(PUSH_CAR_READY, part="two")
    await settle(hass)
    assert tags(phone.got) == ["hecs_car_ready_one", "hecs_car_ready_two"]
    assert phone.cleared == ["hecs_car_ready_two"]
    assert push.tell(PUSH_CAR_READY, part="two", name="Two", level="90%")


async def test_an_upgrade_from_1_5_hears_none_of_the_new_kinds(
    hass: HomeAssistant, house: House
) -> None:
    hass.services.async_register("notify", "mobile_app_test_phone", lambda _c: None)
    await house.start({"notify": [PHONE], "alerts": ["health", "car", "night"]})
    push = push_of(house)
    assert not push.chosen
    for key in NEW:
        assert not push.news(key, **VALUES), key


# ------------------------------------------------------------- the guard


async def test_stepped_aside_is_told_once_and_taken_back(
    house: House, sky: Any, phone: Mobile
) -> None:
    await holding(house, sky, chosen("safety"))
    await house.control()
    await house.call("number.set_value", house.entity("number", "reserve"), value=40)
    await house.tick(60, seconds=120)
    assert told(phone, PUSH_STEPPED_ASIDE) == []
    await something_else_charges(house)
    assert house.state("binary_sensor", "stepped_aside") == "on"
    (aside,) = told(phone, PUSH_STEPPED_ASIDE)
    assert aside["data"]["tag"] == "hecs_stepped_aside"
    assert "charged the battery from the grid" in aside["message"]
    await house.minutes(60)
    assert len(told(phone, PUSH_STEPPED_ASIDE)) == 1
    house.battery = None
    await house.call("button.press", house.entity("button", "take_back"))
    await house.tick()
    assert "hecs_stepped_aside" in phone.cleared


async def test_watch_only_steps_aside_quietly(
    house: House, sky: Any, phone: Mobile
) -> None:
    """Nothing to step aside from: HECS was not steering."""
    await holding(house, sky, {**chosen("safety"), "watch_only": True})
    await house.tick(60, seconds=120)
    await something_else_charges(house)
    assert told(phone, PUSH_STEPPED_ASIDE) == []


async def test_the_test_result_is_told(house: House, phone: Mobile) -> None:
    await ready(house, chosen("safety"))
    await press(house, "test_control")
    await house.minutes(15)
    (result,) = told(phone, PUSH_SELF_TEST)
    assert result["message"].endswith("Passed: hold and charge worked.")
    await house.minutes(30)
    assert len(told(phone, PUSH_SELF_TEST)) == 1


async def test_a_test_stopped_by_hand_is_not_told(house: House, phone: Mobile) -> None:
    await ready(house, chosen("safety"))
    await press(house, "test_control")
    await house.minutes(1)
    await press(house, "stop_test")
    await house.minutes(5)
    assert house.state("sensor", "control_test") == "unclear"
    assert told(phone, PUSH_SELF_TEST) == []


async def test_a_storm_is_told_with_its_reason(
    hass: HomeAssistant, house: House, sky: Any, phone: Mobile
) -> None:
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    sky.peak = 100
    await house.add_inverter()
    await house.start(
        {**FRONIUS, "plan": FLAT, "warning_entities": [WARNINGS], **chosen("safety")}
    )
    await house.control()
    await house.minutes(12)
    (storm,) = told(phone, PUSH_STORM_WATCH)
    assert storm["data"]["tag"] == "hecs_storm_watch"
    assert f"{STORM}." in storm["message"]
    hass.states.async_set(WARNINGS, "0", {})
    await house.minutes(70)
    assert house.state("binary_sensor", "storm_watch") == "off"
    assert {"hecs_storm_watch", "hecs_storm_seen"} <= set(phone.cleared)
    assert len(told(phone, PUSH_STORM_WATCH)) == 1


async def test_watch_only_never_claims_the_storm_reserve(
    hass: HomeAssistant, house: House, sky: Any, phone: Mobile
) -> None:
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    sky.peak = 100
    await house.add_inverter()
    await house.start(
        {
            **FRONIUS,
            "plan": FLAT,
            "warning_entities": [WARNINGS],
            "watch_only": True,
            **chosen("safety"),
        }
    )
    await house.minutes(20)
    assert house.state("binary_sensor", "storm_watch") == "on"
    (storm,) = phone.got
    assert storm["data"]["tag"] == "hecs_storm_seen"
    assert storm["message"].startswith("HECS does not steer the battery now")
    assert house.sent() == []


async def test_a_quiet_battery_level_is_told_once(
    house: House, phone: Mobile, monkeypatch: pytest.MonkeyPatch
) -> None:
    await house.start(chosen("safety"))
    await house.minutes(1)
    real = guard_module.readings.age

    def age(hass: HomeAssistant, ids: Any, *, oldest: bool = False) -> float | None:
        return 7 * 3600.0 if SOC in (ids or ()) else real(hass, ids, oldest=oldest)

    monkeypatch.setattr(guard_module.readings, "age", age)
    await house.minutes(5)
    (quiet,) = told(phone, PUSH_SOURCE_SILENT)
    assert quiet["data"]["tag"] == "hecs_source_silent_soc"
    assert quiet["message"] == "The battery level has not reported for 7 hours."
    await house.minutes(5)
    assert len(told(phone, PUSH_SOURCE_SILENT)) == 1
    monkeypatch.setattr(guard_module.readings, "age", real)
    await house.minutes(5)
    assert "hecs_source_silent_soc" in phone.cleared


async def test_a_price_below_zero_is_told_once(house: House, phone: Mobile) -> None:
    free = {
        "name": "Below zero",
        "rate": -0.05,
        "start": "11:00",
        "end": "13:00",
        "days": "all",
        "months": [],
        "direction": "import",
    }
    house.freezer.move_to(at("2026-06-10T10:50"))
    await house.start({"plan": {**TOU, "windows": [free]}, **chosen("money")})
    await house.minutes(5)
    assert told(phone, PUSH_NEGATIVE_PRICE) == []
    await house.minutes(15)
    (below,) = told(phone, PUSH_NEGATIVE_PRICE)
    assert below["message"].startswith("Buying power costs -$0.05 per kWh until 13:00.")
    await house.minutes(30)
    assert len(told(phone, PUSH_NEGATIVE_PRICE)) == 1
    await house.jump(at("2026-06-10T13:01"))
    await house.minutes(1)
    assert "hecs_negative_price" in phone.cleared


# --------------------------------------------------------- cars and loads


@pytest.fixture
async def car(house: House) -> Charger:
    """A charger in the house. The battery is full and stays out of it."""
    charger = Charger(house)
    house.soc = 100
    await charger.add()
    return charger


@pytest.fixture
async def limited(house: House) -> LimitCharger:
    """A charger, and a car with its own limit."""
    charger = LimitCharger(house)
    house.soc = 100
    await charger.add()
    return charger


async def test_a_car_at_its_target_is_ready(
    house: House, car: Charger, phone: Mobile
) -> None:
    car.soc = 75
    await begin(house, "2026-06-10T20:00", "now", options=chosen("cars"))
    await house.tick(40, seconds=60)
    (done,) = told(phone, PUSH_CAR_READY)
    assert done["message"] == "Test car is at 80% and ready."
    assert done["data"]["tag"] == "hecs_car_ready_car"
    await house.minutes(10)
    assert len(told(phone, PUSH_CAR_READY)) == 1
    car.plugged = False
    await house.minutes(2)
    assert "hecs_car_ready_car" in phone.cleared
    # The finished charge reaches the insights.
    (row,) = house.hub.insight.car_rows
    assert row["car"] == "car"
    assert row["kwh"] > 0


async def test_a_charger_with_no_power_is_told_once(
    house: House, car: Charger, phone: Mobile
) -> None:
    car.obeys = False
    await begin(house, "2026-06-10T20:00", "now", options=chosen("cars"))
    await house.minutes(10)
    assert house.state("binary_sensor", "problem") == "on"
    (stuck,) = phone.got
    assert stuck["title"] == title(PUSH_CHARGER_NO_POWER)
    assert stuck["data"]["tag"] == "hecs_charger_no_power_car"
    car.obeys = True
    await house.minutes(2)
    assert phone.cleared == ["hecs_charger_no_power_car"]


async def test_a_limit_put_back_is_told(
    house: House, limited: LimitCharger, phone: Mobile
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, options=chosen("cars"))
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    assert told(phone, PUSH_CAR_LIMIT_BACK) == []
    limited.plugged = False
    await house.minutes(2)
    (back,) = told(phone, PUSH_CAR_LIMIT_BACK)
    assert back["message"] == "Test car: the charge limit is back at 80%."
    assert back["data"]["tag"] == "hecs_car_limit_back_car"
    await house.minutes(10)
    assert len(told(phone, PUSH_CAR_LIMIT_BACK)) == 1


async def test_watch_only_tells_only_the_put_back_it_made(
    house: House, limited: LimitCharger, phone: Mobile
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, options=chosen("cars"))
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)
    await house.control(False)
    await house.minutes(2)
    (back,) = told(phone, PUSH_CAR_LIMIT_BACK)
    assert back["message"].endswith("back at 80%.")


async def test_a_limit_that_will_not_go_back_is_told_once(
    hass: HomeAssistant, house: House, limited: LimitCharger, phone: Mobile
) -> None:
    await begin(house, "2026-06-10T20:00", limit_entity=LIMIT, options=chosen("cars"))
    await target(house, 92)
    await choose(house, "now")
    await house.minutes(2)

    async def deaf(call: ServiceCall) -> None:
        ids = call.data["entity_id"]
        for entity_id in [ids] if isinstance(ids, str) else ids:
            old = hass.states.get(entity_id)
            if entity_id != LIMIT and old is not None:
                hass.states.async_set(
                    entity_id, str(call.data["value"]), old.attributes
                )

    hass.services.async_register("input_number", "set_value", deaf)
    limited.plugged = False
    await house.minutes(15)
    (failed,) = told(phone, PUSH_CAR_LIMIT_FAILED)
    assert "could not put the charge limit back to 80%" in failed["message"]
    assert failed["data"]["tag"] == "hecs_car_limit_failed_car"
    await house.minutes(30)
    assert len(told(phone, PUSH_CAR_LIMIT_FAILED)) == 1
    assert told(phone, PUSH_CAR_LIMIT_BACK) == []


async def test_a_hot_water_boost_is_told(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    add_tank(hass, house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(chosen("loads"), [tank()])
    await house.control()
    await house.minutes(5)
    (boost,) = told(phone, PUSH_HOT_WATER)
    assert boost["message"] == "Test tank is heating on spare sun, up to 70°C."
    assert boost["data"]["tag"] == "hecs_hot_water_tank"
    house.pv = 0.0
    await house.minutes(25)
    assert hass.states.is_state(TANK, "off")
    assert "hecs_hot_water_tank" in phone.cleared
    assert len(told(phone, PUSH_HOT_WATER)) == 1


async def test_watch_only_never_tells_a_boost(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    add_tank(hass, house)
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start({**chosen("loads"), "watch_only": True}, [tank()])
    await house.minutes(10)
    assert told(phone, PUSH_HOT_WATER) == []


async def test_warm_pool_water_is_told(
    hass: HomeAssistant, house: House, phone: Mobile
) -> None:
    water = "sensor.test_pool_water"
    await add_pump(house)
    old = house.report

    def report(seconds: float = 0.0) -> None:
        old(seconds)
        hass.states.async_set(water, "30", {"unit_of_measurement": "°C"})

    house.report = report  # type: ignore[method-assign]
    house.freezer.move_to(at("2026-06-10T10:00:10"))
    house.soc, house.pv = 100, 3.0
    await house.start(chosen("loads"), [pump(daily_minutes=240, water_temp=water)])
    await house.control()
    await house.minutes(15)
    assert hass.states.is_state(PUMP, "on")
    (pool,) = told(phone, PUSH_POOL)
    assert pool["message"] == (
        "With the water at 30°C, Test pump needs about 480 minutes of filtering today."
    )
    assert pool["data"]["tag"] == "hecs_pool_pump"
    await house.minutes(15)
    assert len(told(phone, PUSH_POOL)) == 1


# ------------------------------------------------------------- the insights


async def test_the_replay_reaches_the_phone(
    house: House, hass_storage: dict[str, Any], phone: Mobile
) -> None:
    rows = saved_days(DAY, 9, load=1.0, grid_in=1.0)
    await restart_with(house, hass_storage, rows=rows, **chosen("reports"))
    await settle(house.hass)
    (replay,) = told(phone, PUSH_REPLAY)
    assert replay["message"] == notes(house.hass)["hecs_replay"]


async def test_money_insights_become_weekly_tips(
    house: House, hass_storage: dict[str, Any]
) -> None:
    rows = saved_days(DAY, 8, load=1.0, ev=0.6, grid_in=1.0)
    await restart_with(house, hass_storage, rows=rows, **chosen(notify=[]))
    await house.tick()
    push = push_of(house)
    offered = {k: t for k, t in push.offers.items() if k.startswith("insight_")}
    found = house.attributes("sensor", "top_saving")["insights"]
    assert len(offered) == len(found) >= 1
    for tip in offered.values():
        assert "{money}" not in tip.text
        assert tip.yearly > 0
    best = max(offered.values(), key=lambda t: t.yearly)
    assert best.title == house.state("sensor", "top_saving")


async def test_too_few_days_offer_no_tips(
    house: House, hass_storage: dict[str, Any]
) -> None:
    rows = saved_days(DAY, 5, load=1.0, ev=0.6, grid_in=1.0)
    await restart_with(house, hass_storage, rows=rows, **chosen(notify=[]))
    await house.tick()
    assert not [k for k in push_of(house).offers if k.startswith("insight_")]


async def test_a_storm_still_on_after_a_restart_is_not_told_again(
    hass: HomeAssistant, house: House, sky: Any, phone: Mobile
) -> None:
    hass.states.async_set(WARNINGS, "1", {"warnings": [{"title": STORM}]})
    sky.peak = 100
    await house.add_inverter()
    await house.start(
        {**FRONIUS, "plan": FLAT, "warning_entities": [WARNINGS], **chosen("safety")}
    )
    await house.control()
    await house.minutes(12)
    # Seen while Watch only, then said again once Control keeps the reserve.
    assert len(told(phone, PUSH_STORM_WATCH)) == 1
    before = told(phone, PUSH_STORM_WATCH) + told(phone, PUSH_STORM_SEEN)
    await reload(house)
    await house.minutes(12)
    assert house.state("binary_sensor", "storm_watch") == "on"
    after = told(phone, PUSH_STORM_WATCH) + told(phone, PUSH_STORM_SEEN)
    assert after == before


async def test_a_price_that_swings_around_zero_is_told_once(
    house: House, phone: Mobile
) -> None:
    house.freezer.move_to(at("2026-06-10T10:50"))
    await house.start({"plan": FLAT, **chosen("money")})
    hub = house.hub
    for price in (-0.01, 0.01, -0.01, None, -0.01):
        hub.guard._negative_price(dt_util.now(), replace(hub.data, price=price))
    assert len(told(phone, PUSH_NEGATIVE_PRICE)) == 1


async def test_a_below_zero_message_left_from_before_a_restart_is_taken_away(
    house: House, phone: Mobile
) -> None:
    house.freezer.move_to(at("2026-06-10T10:50"))
    await house.start({"plan": FLAT, **chosen("money")})
    hub = house.hub
    hub.guard._negative_price(dt_util.now(), replace(hub.data, price=-0.01))
    hub.guard.negative = False  # as after a restart: only the shown list is kept
    hub.guard._negative_price(dt_util.now(), replace(hub.data, price=0.2))
    assert "hecs_negative_price" in phone.cleared
