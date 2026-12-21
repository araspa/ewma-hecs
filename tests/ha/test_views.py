# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The picture of the plan, and the dashboard HECS writes."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

import pytest
import yaml
from homeassistant.components.image import async_get_image
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template

from custom_components.hecs.chart import draw
from custom_components.hecs.core.ev import MODES
from custom_components.hecs.core.planner import CHARGE, EXPORT, HOLD, SELF_USE, PlanSlot

from .common import FLAT, FRONIUS, House, at, part
from .test_cars import CAR
from .test_x2_demand import DEMAND

SVG = "{http://www.w3.org/2000/svg}"
EN = (
    Path(__file__).parents[2]
    / "custom_components"
    / "hecs"
    / "translations"
    / "en.json"
)


def read(svg: str | bytes) -> ET.Element:
    """Fails when it is not valid XML."""
    return ET.fromstring(svg)  # noqa: S314 - our own picture


def slot(index: int, **values: float | str) -> PlanSlot:
    """One slot of half an hour."""
    data = {
        "start": at("2026-06-10T18:00") + timedelta(minutes=30 * index),
        "hours": 0.5,
        "action": SELF_USE,
        "soc": 50.0,
        "pv": 0.0,
        "load": 0.5,
        "buy": 0.3,
        "flex": 0.0,
        **values,
    }
    names = PlanSlot.__dataclass_fields__
    for name, field in names.items():
        if name not in data and field.default is field.default_factory:
            data[name] = 0.0
    return PlanSlot(**{k: v for k, v in data.items() if k in names})


async def test_the_picture_of_a_real_plan(hass: HomeAssistant, house: House) -> None:
    await house.start()
    entity = house.entity("image", "plan")
    picture = await async_get_image(hass, entity)
    assert picture.content_type == "image/svg+xml"
    root = read(picture.content)
    assert root.tag == f"{SVG}svg"
    words = " ".join(t.text or "" for t in root.iter(f"{SVG}text"))
    for title in ("Battery", "Price per kWh", "Sun and house (kW)", "Now"):
        assert title in words
    assert not list(root.iter(f"{SVG}script"))
    state = hass.states.get(entity)
    assert state
    drawn = state.state
    await house.minutes(10)
    later = hass.states.get(entity)
    assert later
    assert later.state > drawn  # so dashboards fetch the new one


async def test_a_house_without_a_battery(hass: HomeAssistant, house: House) -> None:
    await house.start({"has_battery": False})
    picture = await async_get_image(hass, house.entity("image", "plan"))
    root = read(picture.content)
    assert "Battery" not in [t.text for t in root.iter(f"{SVG}text")]


def test_every_colour_has_a_dark_twin() -> None:
    """The same file is used on light and dark dashboards."""
    slots = [slot(i, action=a) for i, a in enumerate((CHARGE, HOLD, EXPORT, SELF_USE))]
    root = read(draw(slots, has_battery=True))
    css = next(root.iter(f"{SVG}style")).text or ""
    light, _, dark = css.partition("@media (prefers-color-scheme:dark)")
    assert dark
    used = {
        name for element in root.iter() for name in (element.get("class") or "").split()
    }
    coloured = {n for n in used if f".{n}{{" in light and n not in ("line", "soft")}
    assert {"bg", "charge", "hold", "export", "price", "battery"} <= coloured
    for name in coloured:
        assert f".{name}{{" in dark, name
    # No colour is written outside the style sheet, where dark mode cannot reach it.
    assert not [e for e in root.iter() if e.get("fill") or e.get("stroke")]


@pytest.mark.parametrize("price", [-0.10, 0.0, 0.004, 0.3, 20.0, 400.0])
def test_odd_prices_still_draw(price: float) -> None:
    slots = [slot(i, buy=price if i % 2 else 0.1, pv=40.0 * (i % 3)) for i in range(60)]
    root = read(draw(slots, has_battery=True))
    for bar in root.iter(f"{SVG}rect"):
        assert float(bar.get("height") or 0) > 0
        assert float(bar.get("width") or 0) > 0
        assert "nan" not in (bar.get("y") or "")


def test_nothing_to_draw_yet() -> None:
    for slots in ([], [slot(0)]):
        root = read(draw(slots, has_battery=True))
        assert "not ready" in " ".join(t.text or "" for t in root.iter(f"{SVG}text"))


@pytest.mark.parametrize("begin", [9, 10, 11, 21, 22, 23])
def test_now_is_never_written_over(begin: int) -> None:
    """An hour that comes too soon stays out, the others are there."""
    slots = [slot(2 * (begin - 18) + n) for n in range(60)]
    words = list(read(draw(slots, has_battery=True)).iter(f"{SVG}text"))
    now = next(t for t in words if t.text == "Now")
    row = [t for t in words if t.get("y") == now.get("y") and t is not now]
    assert len(row) >= 4
    for word in row:
        assert float(word.get("x") or 0) - 4 * len(word.text or "") > 84


# ------------------------------------------------------------------ the dashboard


def _cards(node: Any) -> list[dict[str, Any]]:
    """Every card, tile and row, nested ones included."""
    if isinstance(node, dict):
        return [node, *(c for v in node.values() for c in _cards(v))]
    if isinstance(node, list):
        return [c for v in node for c in _cards(v)]
    return []


def _shown_when(node: Any) -> dict[str, list[dict[str, Any]]]:
    """Each entity on a page or card, with the conditions it is shown under."""
    found: dict[str, list[dict[str, Any]]] = {}
    for card in _cards(node):
        if card.get("type") == "tile":
            found[card["entity"]] = card.get("visibility") or []
        elif card.get("type") == "conditional" and "row" in card:
            found[card["row"]["entity"]] = card["conditions"]
        elif isinstance(card.get("entity"), str) and "type" not in card:
            found.setdefault(card["entity"], [])
    return found


V2 = [
    ("number", "battery_goal"),
    ("time", "battery_goal_by"),
    ("sensor", "battery_goal_status"),
    ("sensor", "sun_lost_today"),
    ("sensor", "demand_peak"),
    ("binary_sensor", "stepped_aside"),
    ("binary_sensor", "storm_watch"),
    ("binary_sensor", "selling_stopped"),
    ("button", "take_back"),
    ("sensor", "control_test"),
    ("button", "test_control"),
    ("button", "stop_test"),
    ("button", "try_control"),
    ("sensor", "trial_ends"),
    ("button", "end_trial"),
    ("button", "send_test_alert"),
    ("number", "car_grid_limit"),
    ("sensor", "car_last_charge"),
]
PAGE_ONLY = [
    ("sensor", "demand_cost"),
    ("sensor", "stored_value"),
    ("sensor", "top_saving"),
    ("sensor", "replay_saving"),
    ("sensor", "charge_slowdown"),
    ("sensor", "solar_caution"),
    ("sensor", "always_on"),
]


async def _everything(house: House) -> None:
    """A house with a demand charge, storm warnings, an export limit and a car."""
    await house.add_inverter()
    options = {
        **FRONIUS,
        "plan": {**FLAT, **DEMAND},
        "warning_entities": ["sensor.test_warnings"],
        "export_control": "number.test_export_limit",
        "curtail": True,
    }
    await house.start(options, [part("car", "car", "Test car", CAR)])


async def test_the_page_and_the_card_show_the_v2_parts(house: House) -> None:
    await _everything(house)
    view = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    card = yaml.safe_load((await house.call("hecs.get_control_card"))["yaml"])
    page, rows = _shown_when(view), _shown_when(card)
    for domain, key in V2:
        entity_id = house.entity(domain, key)
        assert entity_id in page, key
        assert entity_id in rows, key
    for domain, key in PAGE_ONLY:
        assert house.entity(domain, key) in page, key

    headings = [c["heading"] for c in _cards(view) if c.get("type") == "heading"]
    assert "Safety" in headings
    titles = [c.get("title") for c in card["cards"]]
    assert "Safety" in titles

    # Sentences get the whole width.
    tiles = {c["entity"]: c for c in _cards(view) if c.get("type") == "tile"}
    for key in (
        "battery_goal_status",
        "top_saving",
        "battery_spare",
        "saved_today",
        "saved_month",
    ):
        assert tiles[house.entity("sensor", key)]["grid_options"]["columns"] == "full"


def _condition(shown: list[dict[str, Any]], entity_id: str) -> dict[str, Any]:
    return next(c for c in shown if c.get("entity") == entity_id)


async def test_safety_rows_show_only_while_they_apply(house: House) -> None:
    await _everything(house)
    for action in ("hecs.get_dashboard", "hecs.get_control_card"):
        shown = _shown_when(yaml.safe_load((await house.call(action))["yaml"]))
        aside = house.entity("binary_sensor", "stepped_aside")
        storm = house.entity("binary_sensor", "storm_watch")
        selling = house.entity("binary_sensor", "selling_stopped")
        for entity_id in (aside, storm, selling):
            assert _condition(shown[entity_id], entity_id)["state"] == "on"
        # Take control back only while HECS has stepped aside.
        take_back = shown[house.entity("button", "take_back")]
        assert _condition(take_back, aside)["state"] == "on"
        # Stop the test only while one runs. A new test not while one runs.
        test = house.entity("sensor", "control_test")
        stop = shown[house.entity("button", "stop_test")]
        assert _condition(stop, test)["state"] == "running"
        start = shown[house.entity("button", "test_control")]
        assert "running" not in _condition(start, test)["state"]
        # Watch only refuses a test and a trial, and a trial needs Control off.
        stage = house.entity("sensor", "stage")
        assert _condition(start, stage)["state"] == ["learning", "ready", "control"]
        trial = shown[house.entity("button", "try_control")]
        assert _condition(trial, stage)["state"] == ["learning", "ready"]
        control = house.entity("switch", "control")
        assert _condition(trial, control)["state"] == "off"
        # End the trial only while one runs.
        ends = house.entity("sensor", "trial_ends")
        assert _condition(shown[ends], ends)["state_not"][0] == "unknown"
        end = shown[house.entity("button", "end_trial")]
        assert _condition(end, ends)["state_not"][0] == "unknown"
        # Sun lost only when there is some.
        lost = house.entity("sensor", "sun_lost_today")
        assert _condition(shown[lost], lost) == {
            "condition": "numeric_state",
            "entity": lost,
            "above": 0,
        }
        # A test alert can always be sent.
        assert shown[house.entity("button", "send_test_alert")] == []


def _keys(house: House, node: Any) -> set[str]:
    """The HECS keys of every entity on a page or card."""
    assert house.entry is not None
    registry = er.async_get(house.hass)
    prefix = f"{house.entry.entry_id}_"
    found = set()
    for entity_id in _shown_when(node):
        entry = registry.async_get(entity_id)
        assert entry is not None, entity_id
        found.add(entry.unique_id.removeprefix(prefix))
    return found


async def test_parts_the_house_lacks_stay_off_the_page(house: House) -> None:
    """No demand charge, no warnings, no export setting and no car: none of theirs."""
    await house.start()
    for action in ("hecs.get_dashboard", "hecs.get_control_card"):
        keys = _keys(house, yaml.safe_load((await house.call(action))["yaml"]))
        assert not keys & {"demand_peak", "demand_cost", "storm_watch"}
        assert "selling_stopped" not in keys
        assert not [k for k in keys if k.endswith(("grid_limit", "last_charge"))]
        # A battery without an inverter can be modelled but cannot be tested.
        assert "battery_goal" in keys
        assert not keys & {"test_control", "try_control", "take_back"}


async def test_no_battery_no_battery_safety(house: House) -> None:
    await house.start({"has_battery": False})
    for action in ("hecs.get_dashboard", "hecs.get_control_card"):
        keys = _keys(house, yaml.safe_load((await house.call(action))["yaml"]))
        assert not keys & {"battery_goal", "test_control", "try_control", "take_back"}
        # The test alert needs no battery, so the safety part is still there.
        assert "send_test_alert" in keys


VAN = {
    **CAR,
    "name": "Test van",
    "switch": "input_boolean.test_van_charger",
    "current": "input_number.test_van_amps",
    "power": "sensor.test_van_power",
    "plugged": "binary_sensor.test_van_plug",
    "soc": "sensor.test_van_level",
}


async def test_the_cars_page_sets_one_car_or_every_car(house: House) -> None:
    cars = [part("car", "car", "Test car", CAR), part("car", "van", "Test van", VAN)]
    await house.start({"plan": FLAT}, cars)
    view = yaml.safe_load((await house.call("hecs.get_dashboard", view="cars"))["yaml"])
    assert view["path"] == "energy-cars"
    tiles = {c["entity"]: c for c in _cards(view) if c.get("type") == "tile"}
    modes = [house.entity("select", f"{key}_car_mode") for key in ("car", "van")]
    for key, mode in zip(("car", "van"), modes, strict=True):
        assert tiles[mode]["features"] == [{"type": "select-options"}]
        target = tiles[house.entity("number", f"{key}_car_target")]
        assert target["features"][0]["type"] == "numeric-input"
        assert house.entity("sensor", f"{key}_car_status") in tiles
    # Every car at once: one button per mode, each setting both cars.
    buttons = [c for c in _cards(view) if c.get("type") == "button"]
    assert {b["tap_action"]["data"]["option"] for b in buttons} == set(MODES)
    for button in buttons:
        assert sorted(button["tap_action"]["target"]["entity_id"]) == sorted(modes)
    now = next(b for b in buttons if b["tap_action"]["data"]["option"] == "now")
    assert now["tap_action"]["confirmation"]["text"]
    assert now["visibility"] == [
        {
            "condition": "state",
            "entity": house.entity("switch", "control"),
            "state": "on",
        }
    ]
    # Each button says the same words as the car's own mode list.
    words = json.loads(EN.read_text(encoding="utf-8"))["entity"]["select"]
    names = words["car_mode"]["state"]
    for button in buttons:
        assert button["name"] == names[button["tap_action"]["data"]["option"]]
    # The car's own level and power, over the last 12 hours.
    graphs = [c for c in _cards(view) if c.get("type") == "history-graph"]
    graphed = {e["entity"] for g in graphs for e in g["entities"]}
    assert graphed == {CAR["soc"], CAR["power"], VAN["soc"], VAN["power"]}
    # What a button does works: both cars take the mode.
    tap = buttons[0]["tap_action"]
    await house.call(tap["perform_action"], **tap["target"], **tap["data"])
    for mode in modes:
        assert house.hass.states.get(mode).state == tap["data"]["option"]


async def test_one_car_gets_no_every_car_buttons(house: House) -> None:
    await house.start({"plan": FLAT}, [part("car", "car", "Test car", CAR)])
    view = yaml.safe_load((await house.call("hecs.get_dashboard", view="cars"))["yaml"])
    assert not [c for c in _cards(view) if c.get("type") == "button"]
    assert house.entity("select", "car_car_mode") in _shown_when(view)
    # The energy view is still the one given without a choice.
    plain = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    assert plain["path"] == "energy-plan"


def _words(house: House, node: Any) -> str:
    """Run the actual Lovelace markdown in HA's template engine."""
    return "\n".join(
        Template(c["content"], house.hass).async_render(parse_result=False)
        for c in _cards(node)
        if c.get("type") == "markdown"
    )


async def test_a_test_overrides_the_learning_message(house: House) -> None:
    """Control off does not prevent the battery test from issuing real orders."""
    await house.add_inverter()
    await house.start({**FRONIUS, "plan": FLAT})
    await house.tick(2)
    card = yaml.safe_load((await house.call("hecs.get_control_card"))["yaml"])
    page = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    states = house.hass.states
    await house.call("button.press", house.entity("button", "try_control"))
    assert house.state("switch", "control") == "off"
    assert house.attributes("sensor", "control_test")["pending_trial"] is True
    for node in (page, card):
        words = _words(house, node)
        assert "Battery test in progress" in words
        assert "24-hour trial" in words
        assert "changes nothing" not in words
    await house.call("button.press", house.entity("button", "stop_test"))
    assert house.attributes("sensor", "control_test")["pending_trial"] is False
    await house.tick(2)
    states.async_set(house.entity("sensor", "stage"), "control")
    states.async_set(house.entity("binary_sensor", "stepped_aside"), "on")
    text = _words(house, card)
    assert "stepped aside" in text
    assert "running the house" not in text


async def test_the_card_handles_missing_values_and_advice(house: House) -> None:
    await house.start()
    states = house.hass.states
    states.async_set(house.entity("sensor", "stage"), "learning")
    states.async_set(house.entity("sensor", "why"), "unknown")
    states.async_set(
        house.entity("sensor", "review"), "A cloudy day.", {"day": "2026-06-03"}
    )
    states.async_set(house.entity("binary_sensor", "problem"), "off")
    states.async_set(
        house.entity("sensor", "health"),
        "Test the battery.",
        {"problems": ["Test the battery."]},
    )
    for action in ("hecs.get_dashboard", "hecs.get_control_card"):
        node = yaml.safe_load((await house.call(action))["yaml"])
        text = _words(house, node)
        assert "unknown" not in text
        assert "learned enough" not in text
        assert "2026-06-03" in text
        assert "Yesterday" not in text
        assert "A cloudy day.." not in text
        assert "Test the battery." in text
        assert "Needs you" not in text
        for key in ("try_control", "test_control"):
            assert house.entity("button", key) not in _shown_when(node)


async def test_money_distinguishes_simulation_from_replay(house: House) -> None:
    await house.start()
    page = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    trial = house.entity("sensor", "test_run_saving")
    replay = house.entity("sensor", "replay_saving")
    assert "AUD" not in _words(house, page)
    states = house.hass.states
    states.async_set(
        trial,
        "-0.25",
        {
            "unit_of_measurement": "AUD",
            "day": "2026-06-08",
            "hours": 23,
            "paid": 2.0,
            "hecs_would_have_paid": 2.25,
        },
    )
    states.async_set(
        replay,
        "1.5",
        {
            "unit_of_measurement": "AUD",
            "days": 9,
            "actual": 11.0,
            "planned": 9.5,
            "note": "Perfect forecasts only.",
        },
    )
    text = _words(house, page)
    for phrase in (
        "2026-06-08",
        "2.00 AUD",
        "2.25 AUD",
        "0.25 AUD more",
        "Compared 23 hours",
        "9 days",
        "Perfect forecasts only.",
    ):
        assert phrase in text
    states.async_set(
        trial,
        "0",
        {
            "unit_of_measurement": "AUD",
            "day": "2026-06-09",
            "paid": 0,
            "hecs_would_have_paid": 0,
        },
    )
    assert "0.00 AUD" in _words(house, page)
    states.async_set(trial, "unavailable")
    states.async_set(replay, "unknown")
    assert "AUD" not in _words(house, page)


def test_now_is_the_measured_level_not_the_end_of_the_first_slot() -> None:
    slots = [slot(0, soc=80), slot(1, soc=90)]
    root = read(draw(slots, has_battery=True, current_soc=20))
    line = next(p for p in root.iter(f"{SVG}path") if p.get("class") == "battery line")
    assert line.get("d", "").startswith("M52.0,116.8 L418.0,59.2")
    # An offline meter leaves the interval empty until a projected level exists.
    unknown = read(draw(slots, has_battery=True, currency="AUD"))
    line = next(
        p for p in unknown.iter(f"{SVG}path") if p.get("class") == "battery line"
    )
    assert line.get("d", "").startswith("M418.0,59.2")
    assert any(t.text == "AUD/kWh" for t in unknown.iter(f"{SVG}text"))


async def test_watching_explains_saved_settings_and_hides_commands(
    house: House,
) -> None:
    await house.add_inverter()
    await house.start(
        {**FRONIUS, "watch_only": True},
        [part("car", "car", "Test car", CAR)],
    )
    stage = house.entity("sensor", "stage")
    switch = house.entity("switch", "control")
    for action in ("hecs.get_dashboard", "hecs.get_control_card"):
        view = yaml.safe_load((await house.call(action))["yaml"])
        assert "saved for planning" in _words(house, view)
        shown = _shown_when(view)
        assert _condition(shown[switch], stage)["state_not"] == ["watching"]
        for key in ("car_charge_now", "charge_battery"):
            assert (
                _condition(shown[house.entity("button", key)], switch)["state"] == "on"
            )
    cars = yaml.safe_load((await house.call("hecs.get_dashboard", view="cars"))["yaml"])
    assert "saved for planning" in _words(house, cars)
    house.hass.states.async_set(stage, "unavailable")
    assert "HECS is not reporting right now." in _words(house, cars)
    assert house.sent() == []


async def test_regenerated_view_preserves_a_renamed_sensor(house: House) -> None:
    """A saved view is static. A new one must resolve the current entity ID."""
    await house.start()
    old_id = house.entity("sensor", "test_run_saving")
    new_id = "sensor.renamed_battery_estimate"
    registry = er.async_get(house.hass)
    registry.async_update_entity(old_id, new_entity_id=new_id)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    generated = (await house.call("hecs.get_dashboard"))["yaml"]
    assert old_id not in generated
    assert new_id in _shown_when(yaml.safe_load(generated))
    assert any(
        new_id in c.get("content", "") for c in _cards(yaml.safe_load(generated))
    )


async def test_monitor_only_cars_have_no_spurious_charging_instructions(
    house: House,
) -> None:
    watched = {k: v for k, v in CAR.items() if k not in ("switch", "current")}
    await house.start({"watch_only": True}, [part("car", "car", "Test car", watched)])
    cars = yaml.safe_load((await house.call("hecs.get_dashboard", view="cars"))["yaml"])
    words = _words(house, cars)
    assert "Charge now" not in words
    assert "No charger control" in words
    assert "saved for planning" in words
    page = yaml.safe_load((await house.call("hecs.get_dashboard"))["yaml"])
    assert "test_control" not in _keys(house, page)
    assert "battery_action" not in _keys(house, page)
