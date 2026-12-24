# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the entities, the voice answers and the diagnostics say must be true."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import llm
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.hecs import assist, const
from custom_components.hecs.core.hindsight import Hindsight
from custom_components.hecs.core.planner import Plan
from custom_components.hecs.diagnostics import async_get_config_entry_diagnostics

from .common import FLAT, SOC, House, at, part
from .test_links import Pretend, direct, inverter  # noqa: F401
from .test_prices import LIVE, PRICE, remember
from .test_push import CAR, Mobile, chosen

# 2026-06-10 is a Wednesday. Thursday (3) has a habit of leaving at 06:00, and
# HECS is ready a quarter of an hour before it: 05:45.
HABIT = {"days": {"3": [360, 362, 365]}}


@pytest.fixture
def phone(hass: HomeAssistant) -> Mobile:
    """A phone."""
    return Mobile(hass)


async def evening_with_a_car(hass: HomeAssistant, house: House, learn: bool) -> None:
    """18:50, a car at home, not plugged in, ready-by set to 07:00."""
    hass.states.async_set("switch.test_charger", "off")
    house.freezer.move_to(at("2026-06-10T18:50"))
    hass.states.async_set("sensor.test_plug", "disconnected")
    hass.states.async_set("sensor.test_soc", "60")
    hass.states.async_set("sensor.test_car_power", "0", {"unit_of_measurement": "kW"})
    hass.states.async_set("device_tracker.parked", "home")
    car = {**CAR, "tracker": "device_tracker.parked", "learn_ready": learn}
    await house.start(
        chosen("cars", plug_at="19:00"), [part("car", "car", "Test car", car)]
    )
    await house.call(
        "select.select_option", house.entity("select", "car_car_mode"), option="smart"
    )
    house.hub.cars["car"].depart.load(HABIT)


@pytest.mark.parametrize(("learn", "told"), [(True, "05:45"), (False, "07:00")])
async def test_entities_05_voice_gives_the_time_the_plan_uses(
    hass: HomeAssistant, house: House, phone: Mobile, learn: bool, told: str
) -> None:
    """The voice answer gives the ready-by time that the plan works to."""
    await evening_with_a_car(hass, house, learn)
    assert assist.cars(house.hub)["cars"][0]["ready_by"] == told


@pytest.mark.parametrize(("learn", "told"), [(True, "05:45"), (False, "07:00")])
async def test_entities_05_reminder_gives_the_time_the_plan_uses(
    hass: HomeAssistant, house: House, phone: Mobile, learn: bool, told: str
) -> None:
    """The plug-in reminder gives the ready-by time that the plan works to."""
    await evening_with_a_car(hass, house, learn)
    await house.minutes(20)
    (reminder,) = phone.got
    assert reminder["message"].endswith(f"by {told}.")


async def test_entities_14_voice_money_says_which_money(
    hass: HomeAssistant, house: House
) -> None:
    """A price or cost told by voice says its currency."""
    await hass.config.async_update(currency="AUD")
    await house.start({"plan": FLAT})
    now = assist.right_now(house.hub)
    assert now["price_to_buy"] == 0.3
    assert now.get("price_unit") == "AUD/kWh"
    assert "AUD/kWh" in assist.spoken(now)
    cheap = assist.cheapest_hours(house.hub)
    assert cheap.get("price_unit") == "AUD/kWh"
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    house.hub.hindsight = [Hindsight(day, 4.2, 3.0, 5.0, 0.4, 0.2)]
    before = assist.yesterday(house.hub)
    assert before["paid_for_energy"] == 4.2
    assert before.get("currency") == "AUD"


def plan(key: str, name: str, rate: float) -> Any:
    """A flat plan to compare with."""
    return part("plan", key, name, {**FLAT, "plan_name": name, "base_rate": rate})


# Ten days of 1 kW bought every hour is 240 kWh, so 0.01 a kWh is 2.40. The
# supply charge is the same on every plan here.
@pytest.mark.parametrize(
    ("others", "state", "saving"),
    [
        # Control: different names. 0.30 against the cheaper 0.25 saves 12.00.
        ([("Dear", 0.40), ("Third", 0.25)], "Third", 12.0),
        # Two other plans share a name. The cheaper one, 0.20, saves 24.00.
        ([("Same", 0.20), ("Same", 0.40)], "Same", 24.0),
        # A plan shares the house's own name, so it is shown as the second of them.
        ([("Test plan", 0.20)], "Test plan (2)", 24.0),
        ([("Test plan", 0.40), ("Third", 0.25)], "Third", 12.0),
    ],
)
async def test_money_03_plans_with_one_name_give_no_wrong_saving(
    house: House, others: list[tuple[str, float]], state: str, saving: float | None
) -> None:
    """Two plans with one name never give a wrong saving."""
    await house.start(
        {"plan": FLAT},
        [plan(f"p{i}", name, rate) for i, (name, rate) in enumerate(others)],
    )
    remember(house, 10, None)
    house.hub.forget_bills()
    await house.tick()
    found = house.attributes("sensor", "cheapest_plan")["switch_would_save"]
    if saving is None:
        assert found is None
    else:
        assert found == pytest.approx(saving, abs=0.05)
    assert house.state("sensor", "cheapest_plan") == state


@pytest.mark.parametrize(
    ("recorded", "state"), [(None, "unknown"), (0.10, "Live plan")]
)
async def test_lead_04_no_cheaper_plan_without_our_own_cost(
    hass: HomeAssistant, house: House, recorded: float | None, state: str
) -> None:
    """With the house's own cost unknown, no other plan is named as cheaper."""
    hass.states.async_set(PRICE, "0.12")
    await house.start(
        {"plan": {**LIVE, "base_rate": 0.30}},
        [plan("p1", "Forty", 0.40), plan("p2", "Fifty", 0.50)],
    )
    remember(house, 10, recorded)
    house.hub.forget_bills()
    await house.tick()
    assert house.state("sensor", "cheapest_plan") == state


@pytest.mark.parametrize("solar", [False, True])
async def test_entities_13_a_battery_house_has_an_energy_sold_total(
    house: House,
    inverter: Pretend,  # noqa: F811
    solar: bool,
) -> None:
    """A house with a battery can sell, so it has an Energy sold total."""
    await house.start(direct(has_solar=solar))
    await house.tick(3)
    # The inverter reads 0.5 kW going out to the grid.
    assert float(house.state("sensor", "grid_energy_out")) > 0


@pytest.mark.parametrize("lost", [True, False])
async def test_entities_09_runs_low_is_unknown_without_the_level(
    hass: HomeAssistant, house: House, lost: bool
) -> None:
    """Without the battery level, 'will run low' is unknown, not no."""
    real = house.report

    def no_level(seconds: float = 0) -> None:
        real(seconds)
        hass.states.async_set(SOC, "unavailable")

    if lost:
        house.report = no_level
    house.soc = 100
    await house.start({"plan": FLAT})
    state = house.state("binary_sensor", "battery_runs_low")
    assert state in (("unknown",) if lost else ("on", "off"))


async def test_entities_09_runs_low_is_unknown_without_a_plan(house: House) -> None:
    """With no plan at all, 'will run low' is unknown, not no."""
    await house.start({"plan": FLAT})
    assert house.state("binary_sensor", "battery_runs_low") in ("on", "off")
    house.hub.data.plan = Plan()
    house.hub.data.runs_low_at = None
    house.hub.async_update_listeners()
    assert house.state("binary_sensor", "battery_runs_low") == "unknown"


async def test_platform_07_backup_time_records_one_set_of_attributes(
    hass: HomeAssistant, house: House
) -> None:
    """A moving battery level does not write a new attribute set each time."""
    await house.start({"plan": FLAT})

    def recorded() -> tuple[dict[str, Any], dict[str, Any]]:
        state = hass.states.get(house.entity("sensor", "backup_time"))
        assert state is not None
        assert state.state_info is not None
        skipped = state.state_info["unrecorded_attributes"]
        kept = {k: v for k, v in state.attributes.items() if k not in skipped}
        return kept, dict(state.attributes)

    house.soc = 50
    await house.tick()
    first_kept, first = recorded()
    house.soc = 60
    await house.tick()
    second_kept, second = recorded()
    # What is on screen still moves with the battery.
    assert second["above_reserve_ac_kwh"] > first["above_reserve_ac_kwh"]
    assert second["assumed_load_kw"] is not None
    assert second_kept == first_kept


async def diagnostics(hass: HomeAssistant, house: House) -> tuple[dict[str, Any], str]:
    """The diagnostics, and the same as text."""
    assert house.entry
    found = await async_get_config_entry_diagnostics(hass, house.entry)
    return found, json.dumps(found, cls=ExtendedJSONEncoder)


async def test_entities_08_diagnostics_hide_the_words_a_sensor_says(
    hass: HomeAssistant, house: House
) -> None:
    """The text a chosen sensor shows is not in the diagnostics."""
    hass.states.async_set("sensor.storm_note", "12 Example Street, Sampletown")
    await house.start({"warning_entities": ["sensor.storm_note"]})
    found, text = await diagnostics(hass, house)
    assert "Example Street" not in text
    # Numbers still help to find a bug.
    states = [v["state"] for v in found["entities"].values()]
    assert any(re.fullmatch(r"-?\d+(\.\d+)?", s) for s in states)


async def test_entities_08_diagnostics_mask_a_name_in_any_case(
    hass: HomeAssistant, house: House
) -> None:
    """A name somebody typed is masked however it is written."""
    await house.start(None, [part("car", "c1", "Red Car", {"name": "Red Car"})])
    house.hub.data.why = "Red Car waits. The red car is full. RED CAR."
    _, text = await diagnostics(hass, house)
    assert "red car" not in text.lower()


async def test_entities_08_diagnostics_number_each_entity_once(
    hass: HomeAssistant, house: House
) -> None:
    """An entity has one number in the whole diagnostics file."""
    await house.start()
    found, _ = await diagnostics(hass, house)
    assert found["options"]["battery_soc"] in found["entities"]
    assert found["options"]["grid_power"][0] in found["entities"]


def test_entities_15_every_setting_name_is_used() -> None:
    """const.py holds no setting name that nothing uses."""
    package = Path(const.__file__).parent
    text = "".join(p.read_text(encoding="utf-8") for p in package.rglob("*.py"))
    names = [n for n in vars(const) if n.startswith("CONF_")]
    # One mention is the definition itself.
    assert [n for n in names if len(re.findall(rf"\b{n}\b", text)) < 2] == []


async def test_security_10_the_note_does_not_promise_plain_assist(
    hass: HomeAssistant, house: House
) -> None:
    """The note in assist.py says what a language model is really offered."""
    for needed in ("homeassistant", "intent", "llm"):
        assert await async_setup_component(hass, needed, {})
    await house.start()
    context = llm.LLMContext(
        platform="test",
        context=Context(),
        language="en",
        assistant="conversation",
        device_id=None,
    )
    plain = await llm.async_get_api(hass, llm.LLM_API_ASSIST, context)
    assert [t.name for t in plain.tools if "hecs" in t.name.lower()] == []
    own = await llm.async_get_api(hass, const.DOMAIN, context)
    assert len(own.tools) == 5
    assert "straight away" not in " ".join(str(assist.__doc__).split())
