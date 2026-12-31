# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The wizard, the settings menu and the forms for cars, loads and plans.

Every page a test sees is also checked against the English texts: each field, error and
menu choice has words, and each placeholder in the words gets a value.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from ipaddress import IPv4Network
from pathlib import Path
from string import Formatter
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigSubentry,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hecs import config_flow
from custom_components.hecs.const import DOMAIN
from custom_components.hecs.link import (
    Found,
    LinkAuthError,
    LinkConfig,
    LinkError,
    Reading,
)

from .common import BASE, BATTERY, GRID, SOC, SOLAR, TOU

EN = json.loads(
    (Path(config_flow.__file__).parent / "translations" / "en.json").read_text(
        encoding="utf-8"
    )
)
Result = Any


def _check_fields(schema: Any, words: dict[str, Any], path: str) -> None:
    """Check the field label at its actual nesting level."""
    labels = words.get("data", {})
    assert not set(words.get("data_description", {})) - set(labels)
    for key, value in schema.schema.items():
        name = str(key)
        if isinstance(value, section):
            # The frontend stops looking for child defaults when a section
            # itself has a default, even an empty dictionary.
            assert not callable(key.default), f"{path}.{name} masks its fields"
            group = words["sections"][name]
            assert group["name"]
            _check_fields(value.schema, group, f"{path}.{name}")
        else:
            assert labels.get(name), f"{path}: no words for {name}"


def _words_fit(texts: dict[str, Any], result: Result) -> None:
    """Fail when the page has something without words, or words without a value."""
    if result["type"] not in (FlowResultType.FORM, FlowResultType.MENU):
        return
    step = texts["step"][result["step_id"]]
    given = set(result.get("description_placeholders") or ())
    words = [step["title"], step.get("description", "")]
    if result["type"] is FlowResultType.MENU:
        missing = set(result["menu_options"]) - set(step["menu_options"])
        assert not missing, f"{result['step_id']}: no words for {missing}"
    else:
        _check_fields(result["data_schema"], step, result["step_id"])
        for error in (result["errors"] or {}).values():
            assert error in texts["error"], error
    for text in words:
        wanted = {name for _, name, _, _ in Formatter().parse(text) if name}
        assert wanted <= given, f"{result['step_id']}: no value for {wanted - given}"


class Walk:
    """Fills in one page after another."""

    def __init__(self, manager: Any, texts: dict[str, Any], result: Result) -> None:
        """Start from the first page."""
        self.manager, self.texts, self.result = manager, texts, result
        _words_fit(texts, result)

    @property
    def step(self) -> str:
        """The page now shown."""
        return str(self.result["step_id"])

    @property
    def errors(self) -> dict[str, str]:
        """What is wrong with the last answers."""
        return dict(self.result["errors"] or {})

    def offered(self) -> dict[str, Any]:
        """The answers that are already filled in."""
        shown = {}
        fields = []
        for key, selector in self.result["data_schema"].schema.items():
            if isinstance(selector, section):
                fields.extend(selector.schema.schema)
            else:
                fields.append(key)
        for key in fields:
            hint = (key.description or {}).get("suggested_value")
            if hint is not None:
                shown[str(key)] = hint
            elif callable(key.default):
                value = key.default()
                if value is not None:
                    shown[str(key)] = value
        return shown

    async def answer(self, step: str, **answers: Any) -> Walk:
        """Change some answers on this page and go on."""
        assert self.step == step, f"on {self.step}, not {step}: {self.errors}"
        data = {k: v for k, v in (self.offered() | answers).items() if v is not None}
        for key, selector in self.result["data_schema"].schema.items():
            if isinstance(selector, section):
                data[str(key)] = {
                    str(k): data.pop(str(k))
                    for k in selector.schema.schema
                    if str(k) in data
                }
        return await self._go(data)

    async def choose(self, step: str, option: str) -> Walk:
        """Pick from a menu."""
        assert self.step == step
        return await self._go({"next_step_id": option})

    async def wait(self) -> Walk:
        """Let a progress page finish."""
        while self.result["type"] is FlowResultType.SHOW_PROGRESS:
            assert self.result["progress_action"] in self.texts["progress"]
            await self.manager.hass.async_block_till_done()
            await self._go(None)
        return self

    async def _go(self, data: dict[str, Any] | None) -> Walk:
        self.result = await self.manager.async_configure(self.result["flow_id"], data)
        _words_fit(self.texts, self.result)
        if self.result["type"] is FlowResultType.CREATE_ENTRY:
            # A saved answer restarts HECS: no test may end halfway through that.
            await self.manager.hass.async_block_till_done(wait_background_tasks=True)
        return self

    @property
    def done(self) -> dict[str, Any]:
        """The answers, when the last page is finished."""
        assert self.result["type"] is FlowResultType.CREATE_ENTRY, self.result
        return dict(self.result.get("options", self.result))


async def start(
    hass: HomeAssistant, *, solar: bool = True, battery: bool = True
) -> Walk:
    """The wizard, past the first page."""
    manager = hass.config_entries.flow
    walk = Walk(
        manager,
        EN["config"],
        await manager.async_init(DOMAIN, context={"source": SOURCE_USER}),
    )
    walk.manager.hass = hass
    return await walk.answer("user", has_solar=solar, has_battery=battery)


async def settings(hass: HomeAssistant, entry: MockConfigEntry) -> Walk:
    """The settings menu."""
    manager = hass.config_entries.options
    walk = Walk(manager, EN["options"], await manager.async_init(entry.entry_id))
    walk.manager.hass = hass
    return walk


async def part(hass: HomeAssistant, entry: MockConfigEntry, kind: str) -> Walk:
    """The form for a new car, load, appliance or plan."""
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (entry.entry_id, kind), context={"source": SOURCE_USER}
    )
    return Walk(manager, EN["config_subentries"][kind], result)


def meters(hass: HomeAssistant, grid: float = 1.2, battery: float = 2.0) -> None:
    """Sensors to pick from."""
    for entity_id, value in ((GRID, grid), (SOLAR, 3.4), (BATTERY, battery)):
        hass.states.async_set(
            entity_id,
            str(value),
            {"unit_of_measurement": "kW", "device_class": "power"},
        )
    hass.states.async_set(
        SOC, "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )


async def to_check(walk: Walk) -> Walk:
    """The meter pages with the sensors above."""
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("solar", solar_power=[SOLAR])
    return await walk.answer(
        "battery",
        battery_soc=SOC,
        battery_power=[BATTERY],
        capacity=10,
        max_charge=5,
        max_discharge=5,
    )


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """HECS, already set up but not running."""
    made = MockConfigEntry(domain=DOMAIN, title="HECS", options=dict(BASE))
    made.add_to_hass(hass)
    return made


@pytest.fixture(autouse=True)
def _do_not_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests are about the forms, not about running HECS."""

    async def started(*_: object) -> bool:
        return True

    monkeypatch.setattr("custom_components.hecs.async_setup_entry", started)
    monkeypatch.setattr("custom_components.hecs.async_unload_entry", started)


# ------------------------------------------------------------------ the wizard


async def test_whole_wizard(hass: HomeAssistant, place: str) -> None:
    """Sensors, a plan with hours, and everything else as offered."""
    meters(hass)
    walk = await to_check(await start(hass))
    readings = walk.result["description_placeholders"]["readings"]
    assert "buying 1.20 kW" in readings
    assert "making 3.40 kW" in readings
    assert "55%, filling at 2.00 kW" in readings
    assert "using 2.60 kW" in readings
    await walk.answer("check")
    await walk.answer("forecast", kwp=6.6, tilt=20, azimuth=350, more_panels=True)
    await walk.answer("panels", kwp=3, tilt=20, azimuth=90)
    await walk.answer("inverter")
    await walk.answer("plan", template="peak_offpeak", price_unit="small")
    await walk.answer("plan_rates", base_rate=30, export_rate=5, supply=110)
    assert walk.result["description_placeholders"]["periods"] == ""
    await walk.answer("plan_window", rate=55)
    so_far = walk.result["description_placeholders"]["periods"]
    assert so_far.startswith("So far:\n- Peak: ")
    assert so_far.rstrip().endswith(", 55c per kWh")
    await walk.answer("plan_window", rate=15)
    assert walk.result["last_step"] is False
    await walk.answer("house", import_limit=14)
    assert walk.result["last_step"] is False
    await walk.answer("alerts", quiet_start="22:00:00")
    await walk.answer("ai")
    saved = walk.done
    assert saved["grid_power"] == [GRID]
    assert saved["inverter"] == "none"
    assert saved["arrays"] == [
        {"name": "Panels 1", "kwp": 6.6, "tilt": 20.0, "azimuth": 350.0},
        {"name": "Panels 2", "kwp": 3.0, "tilt": 20.0, "azimuth": 90.0},
    ]
    plan = saved["plan"]
    assert (plan["base_rate"], plan["export_rate"], plan["supply"]) == (0.30, 0.05, 1.1)
    assert [(w["name"], w["rate"]) for w in plan["windows"]] == [
        ("Peak", 0.55),
        ("Off-peak", 0.15),
    ]
    assert saved["quiet_start"] == "22:00"


async def test_no_solar_no_battery(hass: HomeAssistant, place: str) -> None:
    """A house with only a meter gets a short wizard."""
    meters(hass)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("check")
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=0.31)
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done["plan"]["plan_type"] == "flat"


async def test_wrong_signs_are_caught(hass: HomeAssistant, place: str) -> None:
    """Ticking a box shows the readings again, the right way round."""
    meters(hass, grid=-1.2, battery=-2.0)
    walk = await to_check(await start(hass))
    assert "selling 1.20 kW" in walk.result["description_placeholders"]["readings"]
    await walk.answer("check", grid_flip=True, battery_flip=True)
    readings = walk.result["description_placeholders"]["readings"]
    assert "buying 1.20 kW" in readings
    assert "filling at 2.00 kW" in readings
    await walk.answer("check")
    assert walk.step == "forecast"


async def test_impossible_readings_are_flagged(hass: HomeAssistant, place: str) -> None:
    """More leaves the house than comes in."""
    meters(hass, grid=-6, battery=2)
    walk = await to_check(await start(hass))
    assert "do not add up" in walk.result["description_placeholders"]["readings"]


async def test_two_sensors_each(hass: HomeAssistant, place: str) -> None:
    """Separate sensors for each direction need no flip."""
    meters(hass)
    walk = await start(hass)
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    await walk.answer("grid", grid_layout="split")
    assert walk.errors == {"grid_import": "meter_needed"}
    await walk.answer("grid", grid_import=[GRID], grid_export=[SOLAR])
    await walk.answer("solar", solar_power=[SOLAR])
    await walk.answer(
        "battery",
        battery_soc=SOC,
        battery_layout="split",
        battery_charge=[BATTERY],
        capacity=10,
        max_charge=5,
        max_discharge=5,
    )
    assert walk.errors == {"battery_discharge": "meter_needed"}
    await walk.answer("battery", battery_discharge=[GRID], wear=2)
    assert walk.step == "check"
    assert not walk.result["data_schema"].schema


async def test_meter_must_be_a_number(hass: HomeAssistant, place: str) -> None:
    """A word is refused. A solar meter that sleeps at night is fine."""
    meters(hass)
    hass.states.async_set(GRID, "importing", {"device_class": "power"})
    hass.states.async_set(
        SOLAR, "unavailable", {"unit_of_measurement": "W", "device_class": "power"}
    )
    walk = await start(hass)
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    assert walk.errors == {"grid_power": "no_reading"}
    meters(hass)
    hass.states.async_set(
        SOLAR, "unavailable", {"unit_of_measurement": "W", "device_class": "power"}
    )
    await walk.answer("grid")
    await walk.answer("solar", solar_power=[SOLAR])
    assert walk.step == "battery"


# ------------------------------------------------------------------ the plan


async def to_plan(hass: HomeAssistant) -> Walk:
    """A small house, at the first page about the plan."""
    meters(hass)
    walk = await start(hass, solar=False, battery=False)
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    return await walk.answer("check")


BILL = """Mrs A Example, 12 Sample Street
Account number 123456789012
Anytime usage 31.5 c/kWh
Peak 3pm to 9pm weekdays 52.8 c/kWh
Solar feed-in 4 c/kWh
Daily supply charge 110.2 c/day
Total amount due $182.45"""


class Reader:
    """A pretend AI that reads a bill."""

    def __init__(self, answer: Any) -> None:
        """Remember what to say."""
        self.asked: list[dict[str, Any]] = []
        self.answer = answer

    async def __call__(self, _hass: HomeAssistant, **question: Any) -> Any:
        """Answer."""
        self.asked.append(question)
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(data=self.answer)


async def test_bill_is_only_offered_with_an_ai(hass: HomeAssistant, place: str) -> None:
    walk = await to_plan(hass)
    (template,) = [k for k in walk.result["data_schema"].schema if k == "template"]
    assert "bill" not in walk.result["data_schema"].schema[template].config["options"]


async def test_plan_from_a_bill(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the price lines go out, and the person checks what came back."""
    reader = Reader(
        {
            "plan_name": "Home plan",
            "base_rate": 31.5,
            "export_rate": 4,
            "supply": 110.2,
            "periods": json.dumps(
                [
                    {
                        "name": "Peak",
                        "rate": 52.8,
                        "start": "15:00",
                        "end": "21:00",
                        "days": "weekdays",
                        "direction": "import",
                    }
                ]
            ),
        }
    )
    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", reader)
    hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    walk = await to_plan(hass)
    await walk.answer("plan", template="bill", price_unit="small")
    await walk.answer("plan_bill", ai_task="ai_task.test", bill=BILL)
    (question,) = reader.asked
    assert question["entity_id"] == "ai_task.test"
    sent = question["instructions"]
    assert "52.8 c/kWh" in sent
    for secret in ("Example", "Sample Street", "123456789012", "182.45"):
        assert secret not in sent
    assert walk.offered() == {
        "plan_name": "Home plan",
        "base_rate": pytest.approx(31.5),
        "export_rate": pytest.approx(4),
        "no_export_credit": False,
        "supply": pytest.approx(110.2),
    }
    await walk.answer("plan_rates")
    shown = walk.offered()
    assert shown["name"] == "Peak"
    assert shown["rate"] == pytest.approx(52.8)
    assert shown["start"] == "15:00"
    assert shown["days"] == "weekdays"
    await walk.answer("plan_window")
    await walk.answer("house")


@pytest.mark.parametrize(
    "answer", [HomeAssistantError("Out of credit"), {}, None, {"base_rate": "dear"}]
)
async def test_a_bill_that_cannot_be_read(
    hass: HomeAssistant, place: str, monkeypatch: pytest.MonkeyPatch, answer: Any
) -> None:
    reader = Reader(answer)
    monkeypatch.setattr("homeassistant.components.ai_task.async_generate_data", reader)
    hass.states.async_set("ai_task.test", "unknown", {"supported_features": 1})
    walk = await to_plan(hass)
    await walk.answer("plan", template="bill", price_unit="small")
    await walk.answer("plan_bill", ai_task="ai_task.test", bill=BILL)
    assert walk.step == "plan_bill"
    assert "bill" not in walk.offered()
    assert walk.offered()["ai_task"] == "ai_task.test"
    assert walk.errors == {"base": "bill_unread"}
    await walk.answer("plan_bill", ai_task="ai_task.test", bill="Hello there")
    assert walk.errors == {"base": "bill_unread"}
    assert len(reader.asked) == 1  # nothing with a price in it, so nothing was sent


async def test_ready_made_plan(hass: HomeAssistant, place: str) -> None:
    """A template with checked prices needs only Next, and shows cents."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="synergy_ev", price_unit="small")
    assert walk.offered()["base_rate"] == pytest.approx(24.3431)
    await walk.answer("plan_rates")
    for _ in range(4):
        await walk.answer("plan_window")
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    windows = walk.done["plan"]["windows"]
    rates = [w["rate"] for w in windows]
    assert rates == [0.08852, 0.553253, 0.199172, 0.1]  # privacy: ok
    assert windows[-1]["direction"] == "export"


@pytest.mark.parametrize("unit", ["small", "whole"])
async def test_no_export_credit_keeps_template_imports(
    hass: HomeAssistant, place: str, unit: str
) -> None:
    """Removing buyback must preserve the full buying and daily charge precision."""
    template = config_flow.TEMPLATES["synergy_ev"].options()
    walk = await to_plan(hass)
    await walk.answer("plan", template="synergy_ev", price_unit=unit)
    assert walk.offered()["no_export_credit"] is False
    await walk.answer("plan_rates", no_export_credit=True)
    imports = [w for w in template["windows"] if w["direction"] == "import"]
    await _bare_windows(walk, len(imports))
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done["plan"] == {
        **template,
        "price_unit": unit,
        "export_rate": 0.0,
        "windows": imports,
    }


async def test_no_export_credit_custom_period(hass: HomeAssistant, place: str) -> None:
    """Starting from a blank plan must still ask for a buying period."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="own", price_unit="small")
    await walk.answer(
        "plan_rates", base_rate=30, export_rate=0.3, no_export_credit=True
    )
    await walk.answer("plan_window", name="Night", rate=12, start="01:00", end="06:00")
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    assert walk.done["plan"]["export_rate"] == 0
    assert walk.done["plan"]["windows"][0]["direction"] == "import"


async def test_price_mistakes(hass: HomeAssistant, place: str) -> None:
    """Dollars typed as cents, cents typed as dollars, and no price at all."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="own", price_unit="small")
    await walk.answer("plan_rates", base_rate=0.31)
    assert walk.errors == {"base_rate": "price_too_small"}
    await walk.answer("plan_rates", base_rate=31)
    assert walk.step == "plan_window"
    await walk.answer("plan_window", name="Peak", start="15:00:00", end="15:00:00")
    assert walk.errors["rate"] == "price_needed"
    await walk.answer("plan_window", rate=50, start="15:00:00", end="15:00:00")
    assert walk.errors == {"end": "same_time"}
    await walk.answer("plan_window", end="21:00:00", another=True)
    await walk.answer(
        "plan_window", name="Summer", rate=60, end="18:00:00", start="17:00:00",
        months=["12", "1"], days="weekdays",
    )  # fmt: skip
    assert walk.step == "house"
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    plan = walk.done["plan"]
    assert plan["plan_type"] == "tou"
    assert plan["windows"][1]["months"] == [12, 1]


async def test_a_small_negative_price_in_cents(hass: HomeAssistant, place: str) -> None:
    """Being paid half a cent to send power out is a real price, not a typo."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="own", price_unit="small")
    await walk.answer("plan_rates", base_rate=31, export_rate=-0.5)
    assert walk.step == "plan_window"


async def test_price_in_the_wrong_unit(hass: HomeAssistant, place: str) -> None:
    """Thirty-one dollars for a kWh is not right."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=31)
    assert walk.errors == {"base_rate": "price_too_big"}


async def test_nothing_is_filled_in_with_a_silly_number(
    hass: HomeAssistant, place: str
) -> None:
    """An empty size is asked for again, never guessed."""
    meters(hass)
    walk = await start(hass)
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    await walk.answer("grid", grid_power=[GRID])
    await walk.answer("solar", solar_power=[SOLAR])
    assert not {"capacity", "max_charge", "max_discharge"} & set(walk.offered())
    await walk.answer("battery", battery_soc=SOC, battery_power=[BATTERY])
    assert walk.errors == dict.fromkeys(
        ("capacity", "max_charge", "max_discharge"), "meter_needed"
    )


async def test_flat_plan_needs_a_price(hass: HomeAssistant, place: str) -> None:
    """Zero is a price. Nothing is not."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="flat", price_unit="small")
    assert "base_rate" not in walk.offered()
    await walk.answer("plan_rates")
    assert walk.errors == {"base_rate": "price_needed"}
    await walk.answer("plan_rates", base_rate=0)
    assert walk.step == "house"


async def test_live_plan_needs_a_normal_price(hass: HomeAssistant, place: str) -> None:
    """It is used when the price sensor is silent."""
    hass.states.async_set("sensor.price", "0.28", {"unit_of_measurement": "AUD/kWh"})
    walk = await to_plan(hass)
    await walk.answer("plan", template="live", price_unit="small")
    assert "no_export_credit" not in walk.result["data_schema"].schema
    await walk.answer("plan_live", live_import="sensor.price")
    assert walk.errors == {"base_rate": "price_needed"}


async def test_live_prices(hass: HomeAssistant, place: str) -> None:
    """Prices from a sensor."""
    hass.states.async_set("sensor.price", "0.28", {"unit_of_measurement": "AUD/kWh"})
    walk = await to_plan(hass)
    await walk.answer("plan", template="live", price_unit="small")
    await walk.answer(
        "plan_live", live_import="sensor.price", base_rate=30, live_extra=2
    )
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    plan = walk.done["plan"]
    assert plan["plan_type"] == "live"
    assert plan["live_import"] == "sensor.price"
    assert plan["live_extra"] == pytest.approx(0.02)


async def test_a_company_fills_in_its_own_sensors(
    hass: HomeAssistant, place: str
) -> None:
    """Amber's integration is installed: it is offered first, with its sensors."""
    amber = MockConfigEntry(domain="amberelectric", title="Amber")
    amber.add_to_hass(hass)
    registry = er.async_get(hass)
    for unique_id, name in (
        ("01SITE-forecasts-general", "general_forecast"),
        ("01SITE-forecasts-feed_in", "feed_in_forecast"),
        ("01SITE-current-general", "general_price"),
    ):
        registry.async_get_or_create(
            "sensor",
            "amberelectric",
            unique_id,
            suggested_object_id=name,
            config_entry=amber,
        )
    walk = await to_plan(hass)
    assert walk.offered()["template"] == "amber"
    await walk.answer("plan", price_unit="small")
    shown = walk.offered()
    assert shown["plan_name"] == "Amber Electric"
    assert shown["live_import"] == "sensor.general_forecast"
    assert shown["live_export"] == "sensor.feed_in_forecast"
    await walk.answer("plan_live", base_rate=30)
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    plan = walk.done["plan"]
    assert plan["plan_type"] == "live"
    assert plan["live_export"] == "sensor.feed_in_forecast"


async def test_a_company_without_its_integration_asks(
    hass: HomeAssistant, place: str
) -> None:
    walk = await to_plan(hass)
    assert walk.offered()["template"] == "peak_offpeak"
    await walk.answer("plan", template="octopus_agile", price_unit="small")
    assert walk.step == "plan_live"
    assert "live_import" not in walk.offered()


async def test_period_can_be_removed(hass: HomeAssistant, place: str) -> None:
    """A template period that the plan does not have."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="peak_offpeak", price_unit="small")
    await walk.answer("plan_rates", base_rate=30)
    await walk.answer("plan_window", remove=True)
    await walk.answer("plan_window", rate=12)
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    assert [w["name"] for w in walk.done["plan"]["windows"]] == ["Off-peak"]


# ------------------------------------------------------------- who controls


async def to_inverter(hass: HomeAssistant) -> Walk:
    """The page about the inverter."""
    meters(hass)
    walk = await to_check(await start(hass))
    await walk.answer("check")
    await walk.answer("forecast", kwp=5)
    assert walk.step == "inverter"
    return walk


async def test_every_brand_has_words(hass: HomeAssistant, place: str) -> None:
    """Each brand's page opens, with words for each thing it asks."""
    from custom_components.hecs.inverters import CUSTOM, PRESETS  # noqa: PLC0415

    for key in PRESETS:
        if key == CUSTOM:
            continue
        walk = await to_inverter(hass)
        await walk.answer("inverter", inverter=key)
        assert walk.step == "inverter_entities"
        hass.config_entries.flow.async_abort(walk.result["flow_id"])


async def test_wrong_entity_for_a_brand(hass: HomeAssistant, place: str) -> None:
    """The page names the options it looked for."""
    hass.states.async_set("select.wrong", "a", {"options": ["a", "b"]})
    for name in ("charge", "discharge"):
        hass.states.async_set(f"number.{name}", "0", {"min": 0, "max": 5})
    walk = await to_inverter(hass)
    await walk.answer("inverter", inverter="fronius_modbus")
    roles = {
        "mode": "select.wrong",
        "charge_power": "number.charge",
        "discharge_power": "number.discharge",
    }
    await walk.answer("inverter_entities", **roles)
    assert walk.errors == {"mode": "wrong_options"}
    assert walk.result["description_placeholders"]["wanted"] != "-"


async def test_own_actions(hass: HomeAssistant, place: str) -> None:
    """Own actions need a way back to normal."""
    walk = await to_inverter(hass)
    await walk.answer("inverter", inverter="custom")
    await walk.answer("inverter_actions")
    assert walk.errors["base"] == "actions_needed"
    press = [{"action": "input_boolean.turn_on", "target": {"entity_id": "a.b"}}]
    await walk.answer("inverter_actions", charge=press)
    assert walk.errors == {"self_use": "way_back_needed"}
    await walk.answer("inverter_actions", self_use=press)
    assert walk.step == "plan"


async def test_actions_home_assistant_cannot_run(
    hass: HomeAssistant, place: str
) -> None:
    """An action Home Assistant would refuse is caught on the page, not later."""
    walk = await to_inverter(hass)
    await walk.answer("inverter", inverter="custom")
    await walk.answer("inverter_actions", self_use=[{"not_an_action": 1}])
    assert walk.errors == {"self_use": "bad_actions"}


async def test_forecast_needs_a_source_and_a_size(
    hass: HomeAssistant, place: str
) -> None:
    """No forecast at all is refused, and Open-Meteo needs the panel size."""
    meters(hass)
    walk = await to_check(await start(hass))
    await walk.answer("check")
    await walk.answer("forecast", open_meteo=False)
    assert walk.errors == {"base": "forecast_needed"}
    await walk.answer("forecast", open_meteo=True)
    assert walk.errors == {"kwp": "size_needed"}
    await walk.answer("forecast", open_meteo=True, kwp=5)
    assert walk.step == "inverter"


async def test_only_one_hecs(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A second HECS is refused with a plain reason."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


# ------------------------------------------------------- connecting directly

PLACE = LinkConfig(driver="solax", host="10.0.0.20", port=502, unit=1)
HYBRID = Found(
    config=PLACE,
    model="SolaX X1 Hybrid",
    has_battery=True,
    capacity=11.6,
    max_charge=5.0,
    max_discharge=5.0,
    modes=("self_use", "hold", "charge", "export"),
    note="Every order runs out by itself.",
)
LOCKED = Found(
    config=LinkConfig(driver="huawei", host="10.0.0.21", port=6607, unit=1),
    model="iStore IS-HYB",
    needs_login=True,
)


class Network:
    """Pretend inverters."""

    def __init__(self) -> None:
        """Nothing there."""
        self.found: list[Found] = []
        self.password = "right"
        self.reading = Reading(pv=3.4, grid=1.2, battery=2.0, soc=55, load=2.6)

    async def scan(
        self, networks: Iterable[IPv4Network], progress: Callable[[float], None]
    ) -> list[Found]:
        """Report what is there."""
        progress(0.5)
        return self.found

    async def probe(self, config: LinkConfig) -> Found:
        """Check the password."""
        for found in self.found:
            if found.config.host == config.host:
                if found.needs_login and config.password != self.password:
                    raise LinkAuthError("no")
                return Found(config=config, model=found.model, has_battery=True)
        raise LinkError("nobody there")

    async def try_out(self, config: LinkConfig) -> Reading:
        """One reading."""
        return self.reading


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch) -> Network:
    """No real device is ever asked anything."""
    pretend = Network()

    async def link_reading(_: object) -> Reading:
        return pretend.reading

    monkeypatch.setattr(config_flow, "scan", pretend.scan)
    monkeypatch.setattr(config_flow, "probe", pretend.probe)
    monkeypatch.setattr(config_flow, "try_out", pretend.try_out)
    monkeypatch.setattr(config_flow.HouseSteps, "_link_reading", link_reading)
    return pretend


async def test_scan_connects_and_skips_the_meters(
    hass: HomeAssistant, place: str, network: Network
) -> None:
    """Found, ticked, read: no sensor has to be picked."""
    network.found = [HYBRID]
    walk = await (await (await start(hass)).choose("connect", "scan")).wait()
    await walk.answer("devices")
    connected = walk.result["description_placeholders"]["connected"]
    assert "SolaX X1 Hybrid" in connected
    assert "Every order runs out by itself." in connected
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    assert walk.step == "battery"
    offered = walk.offered()
    assert "battery_soc" not in offered
    assert offered["capacity"] == 11.6
    await walk.answer("battery")
    assert "using 2.60 kW" in walk.result["description_placeholders"]["readings"]
    assert not walk.result["data_schema"].schema
    await walk.answer("check")
    await walk.answer("forecast", kwp=5)
    assert walk.offered()["inverter"] == "direct"
    await walk.answer("inverter")
    await walk.answer("plan", template="flat", price_unit="small")
    await walk.answer("plan_rates", base_rate=30)
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    link = walk.done["links"][0]
    assert link["host"] == "10.0.0.20"
    assert sorted(link["reads"]) == ["battery", "grid", "load", "pv", "soc"]


async def test_login(hass: HomeAssistant, place: str, network: Network) -> None:
    """A wrong password can be corrected."""
    network.found = [LOCKED]
    walk = await (await (await start(hass)).choose("connect", "scan")).wait()
    await walk.answer("devices")
    await walk.answer("login", user="someone", password="wrong")
    assert walk.errors == {"base": "wrong_login"}
    assert "password" not in walk.offered()
    await walk.answer("login", password="right")
    assert walk.step == "connect"
    assert "iStore" in walk.result["description_placeholders"]["connected"]


async def test_skip_login(hass: HomeAssistant, place: str, network: Network) -> None:
    """Without the password, go on without it."""
    network.found = [LOCKED]
    walk = await (await (await start(hass)).choose("connect", "scan")).wait()
    await walk.answer("devices")
    await walk.answer("login", skip=True)
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    assert walk.step == "grid"


async def test_nothing_found(hass: HomeAssistant, place: str, network: Network) -> None:
    """The page after an empty scan leads on."""
    walk = await (await (await start(hass)).choose("connect", "scan")).wait()
    await walk.choose("nothing", "address")
    await walk.answer("address", host="10.0.0.9")
    assert walk.errors == {"base": "no_answer"}
    network.found = [HYBRID]
    await walk.answer("address", host=" 10.0.0.20 ")
    assert walk.step == "connect"


async def test_connection_adds_a_battery(
    hass: HomeAssistant, place: str, network: Network
) -> None:
    """A battery that was not ticked is noticed."""
    network.found = [HYBRID]
    walk = await start(hass, battery=False)
    await (await walk.choose("connect", "scan")).wait()
    await walk.answer("devices")
    await walk.choose("connect", "connect_done")
    await walk.answer("extras")
    assert walk.step == "battery"


async def test_disconnect(
    hass: HomeAssistant, place: str, network: Network, entry: MockConfigEntry
) -> None:
    """Forgetting the inverter also stops controlling it."""
    link = {
        **PLACE.as_dict(), "model": "SolaX", "modes": ["self_use", "charge"],
        "capacity": 10, "max_charge": 5, "max_discharge": 5, "reads": ["grid"],
    }  # fmt: skip
    hass.config_entries.async_update_entry(
        entry, options={**BASE, "links": [link], "inverter": "direct"}
    )
    walk = await (await settings(hass, entry)).choose("init", "connect")
    await walk.choose("connect", "disconnect")
    await walk.answer("disconnect", devices=["0"])
    await walk.choose("connect", "connect_done")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["links"] == []
    assert entry.options["inverter"] == "none"


# ---------------------------------------------------------------- settings


async def test_settings_change_one_thing(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """One page, then saved, with every other answer left alone."""
    walk = await (await settings(hass, entry)).choose("init", "house")
    await walk.answer("house", export_limit=5)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {**BASE, "export_limit": 5}


async def test_watch_only_is_kept_and_off_is_forgotten(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    walk = await (await settings(hass, entry)).choose("init", "house")
    await walk.answer("house", watch_only=True)
    assert entry.options == {**BASE, "watch_only": True}
    walk = await (await settings(hass, entry)).choose("init", "house")
    await walk.answer("house", watch_only=False)
    assert entry.options == BASE


def _takers(hass: HomeAssistant, entry: MockConfigEntry) -> tuple[str, str]:
    """A car and a pump beside the home battery. Gives the two keys."""
    keys = []
    for kind, title in (("car", "Test car"), ("load", "Test pump")):
        one = ConfigSubentry(
            data=MappingProxyType({"name": title}),
            subentry_type=kind,
            title=title,
            unique_id=None,
        )
        hass.config_entries.async_add_subentry(entry, one)
        keys.append(one.subentry_id)
    return keys[0], keys[1]


async def test_the_order_is_offered_only_with_two_to_put_in_order(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    walk = await settings(hass, entry)
    assert "order" not in walk.result["menu_options"]  # a battery alone
    _takers(hass, entry)
    walk = await settings(hass, entry)
    assert "order" in walk.result["menu_options"]


async def test_the_order_starts_as_battery_cars_then_the_rest(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """Saved without a change, nothing is kept: the usual order stays the usual."""
    car, pump = _takers(hass, entry)
    walk = await (await settings(hass, entry)).choose("init", "order")
    assert walk.offered() == {
        "order_1": "battery", "order_2": car, "order_3": pump,
        "share_from": 80, "share_full": 95, "share_early": True, "usual": False,
    }  # fmt: skip
    await walk.answer("order")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == BASE


async def test_a_level_alone_does_not_pin_the_order(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    _takers(hass, entry)
    walk = await (await settings(hass, entry)).choose("init", "order")
    await walk.answer("order", share_from=70, share_early=False)
    assert entry.options == {**BASE, "share_from": 70, "share_early": False}
    walk = await (await settings(hass, entry)).choose("init", "order")
    assert walk.offered()["share_from"] == 70
    await walk.answer("order", share_from=80, share_early=True)
    assert entry.options == BASE


async def test_an_order_is_kept_and_shown_again(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    car, pump = _takers(hass, entry)
    walk = await (await settings(hass, entry)).choose("init", "order")
    await walk.answer("order", order_1=pump, order_2="battery", order_3=car)
    assert entry.options == {**BASE, "spare_order": [pump, "battery", car]}
    walk = await (await settings(hass, entry)).choose("init", "order")
    assert [walk.offered()[f"order_{n}"] for n in (1, 2, 3)] == [pump, "battery", car]
    await walk.answer("order")  # saved again as it is, it stays
    assert entry.options["spare_order"] == [pump, "battery", car]
    walk = await (await settings(hass, entry)).choose("init", "order")
    await walk.answer("order", usual=True)
    assert entry.options == BASE


async def test_one_name_twice_is_asked_again(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    car, pump = _takers(hass, entry)
    walk = await (await settings(hass, entry)).choose("init", "order")
    await walk.answer("order", order_1=car, order_2=car, order_3=pump)
    assert walk.errors == {"base": "order_twice"}
    assert entry.options == BASE
    await walk.answer("order", order_1=car, order_2="battery", order_3=pump)
    assert entry.options["spare_order"] == [car, "battery", pump]


async def test_the_levels_cannot_be_backwards(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    _takers(hass, entry)
    walk = await (await settings(hass, entry)).choose("init", "order")
    await walk.answer("order", share_from=90, share_full=60)
    assert walk.errors == {"share_full": "share_backwards"}
    await walk.answer("order", share_from=60, share_full=60)  # one step is fine
    assert entry.options == {**BASE, "share_from": 60, "share_full": 60}


async def test_more_than_fit_on_the_page_keep_their_place(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """Ten places for twelve: the last two stay where they were shown."""
    keys = ["battery"]
    for number in range(11):
        one = ConfigSubentry(
            data=MappingProxyType({"name": f"Load {number}"}),
            subentry_type="load",
            title=f"Load {number}",
            unique_id=None,
        )
        hass.config_entries.async_add_subentry(entry, one)
        keys.append(one.subentry_id)
    walk = await (await settings(hass, entry)).choose("init", "order")
    assert len([k for k in walk.offered() if k.startswith("order_")]) == 10
    await walk.answer("order", order_1=keys[1], order_2="battery")
    assert entry.options["spare_order"] == [keys[1], "battery", *keys[2:]]


async def test_no_battery_no_levels(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """A house without a battery still puts its cars and loads in order."""
    car, pump = _takers(hass, entry)
    base = {**BASE, "has_battery": False}
    hass.config_entries.async_update_entry(entry, options=base)
    walk = await (await settings(hass, entry)).choose("init", "order")
    assert walk.offered() == {"order_1": car, "order_2": pump, "usual": False}
    await walk.answer("order", order_1=pump, order_2=car)
    assert entry.options == {**base, "spare_order": [pump, car]}


async def test_settings_meters_show_the_check(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """After the battery meters change, look at the numbers again."""
    meters(hass)
    walk = await (await settings(hass, entry)).choose("init", "battery")
    await walk.answer("battery", wear=3)
    await walk.answer("check", battery_flip=True)
    await walk.answer("check")
    assert entry.options["wear"] == pytest.approx(0.03)
    assert entry.options["battery_flip"] is True


async def test_settings_add_solar(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """New panels bring their own questions."""
    meters(hass)
    hass.config_entries.async_update_entry(entry, options={**BASE, "has_solar": False})
    walk = await (await settings(hass, entry)).choose("init", "parts")
    await walk.answer("parts", has_solar=True)
    await walk.answer("solar")
    await walk.answer("forecast")
    assert entry.options["has_solar"] is True


async def test_settings_keep_the_plan(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """Going through the plan without a change keeps it the same."""
    walk = await (await settings(hass, entry)).choose("init", "plan")
    await walk.answer("plan")
    await walk.answer("plan_rates")
    await walk.answer("plan_window")
    await walk.answer("plan_window")
    assert entry.options["plan"] == {**TOU, "price_unit": "small"}


async def _bare_windows(walk: Walk, count: int) -> None:
    """Answer each period with only the fields that must be there, as an app might."""
    for _ in range(count):
        given = walk.offered()
        await walk._go({k: given[k] for k in ("name", "rate", "start", "end")})


async def test_a_period_left_alone_keeps_its_direction(
    hass: HomeAssistant, place: str
) -> None:
    """A buyback period stays an export one when the form leaves it out."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="synergy_ev", price_unit="small")
    await walk.answer("plan_rates")
    await _bare_windows(walk, 4)
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    windows = walk.done["plan"]["windows"]
    assert windows[-1]["name"] == "Evening buyback"
    assert windows[-1]["direction"] == "export"


async def test_settings_keep_a_period_left_alone(
    hass: HomeAssistant, place: str
) -> None:
    """The same in the settings, for the days as well as the direction."""
    sold = {
        **TOU["windows"][1],
        "name": "Buyback",
        "days": "weekdays",
        "direction": "export",
    }
    plan = {**TOU, "windows": [TOU["windows"][0], sold]}
    entry = MockConfigEntry(domain=DOMAIN, options={**BASE, "plan": plan})
    entry.add_to_hass(hass)
    walk = await (await settings(hass, entry)).choose("init", "plan")
    await walk.answer("plan")
    await walk.answer("plan_rates")
    await _bare_windows(walk, 2)
    saved = entry.options["plan"]["windows"][1]
    assert (saved["days"], saved["direction"]) == ("weekdays", "export")


async def test_settings_no_export_credit_after_edits(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """Only buying periods remain available when editing or adding hours."""
    night, peak = TOU["windows"]
    sold = {**peak, "name": "Buyback", "direction": "export"}
    plan = {**TOU, "windows": [sold, night, {**sold, "days": "weekends"}, peak]}
    hass.config_entries.async_update_entry(entry, options={**BASE, "plan": plan})
    walk = await (await settings(hass, entry)).choose("init", "plan")
    await walk.answer("plan")
    assert walk.offered()["no_export_credit"] is False
    await walk.answer("plan_rates", base_rate=0.3, no_export_credit=True)
    assert walk.errors == {"base_rate": "price_too_small"}
    assert walk.offered()["no_export_credit"] is True
    assert walk.offered()["export_rate"] == 5
    await walk.answer("plan_rates", base_rate=30)
    assert walk.offered()["name"] == night["name"]
    await walk.answer("plan_window", rate=9)
    assert walk.offered()["name"] == peak["name"]
    await walk.answer("plan_window", another=True)
    assert walk.result["data_schema"].schema["direction"].config["options"] == [
        "import"
    ]
    await walk.answer("plan_window", name="Noon", start="12:00", end="13:00", rate=0)
    saved = entry.options["plan"]
    assert saved["export_rate"] == 0
    assert saved["windows"][:2] == [{**night, "rate": 0.09}, peak]
    assert [w["direction"] for w in saved["windows"]] == ["import"] * 3
    assert saved["windows"][2]["rate"] == 0
    assert plan["windows"][0] == sold


# ------------------------------------------- cars, loads, appliances, plans


async def test_add_car(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A car needs a way to start, and to know that it is there."""
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer("charger", switch="switch.charger")
    assert walk.errors == {"plugged": "plug_needed"}
    await walk.answer(
        "charger", plugged="binary_sensor.cable", min_amps=16, max_amps=10
    )
    assert walk.errors == {"min_amps": "min_above_max"}
    await walk.answer(
        "charger", min_amps=6, max_amps=16, phases="3", switch="switch.charger"
    )
    assert walk.errors == {"tracker": "vehicle_location"}
    await walk.answer("charger", tracker="binary_sensor.cable")
    assert walk.errors == {"tracker": "vehicle_location"}
    await walk.answer("charger", tracker="device_tracker.runabout")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["data"]["name"] == "Runabout"


async def test_power_alone_cannot_authorise_charging(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer(
        "charger",
        power="sensor.ev_power",
        tracker="device_tracker.runabout",
        switch="switch.charger",
    )
    assert walk.errors == {"plugged": "vehicle_plug"}


async def test_car_with_one_action(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Start without stop is refused."""
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer(
        "charger",
        plugged="binary_sensor.cable",
        start_actions=[{"action": "switch.turn_on"}],
    )
    assert walk.errors == {"stop_actions": "both_actions"}


@pytest.mark.parametrize("kind", ["pool", "hot_water", "other"])
async def test_add_load(hass: HomeAssistant, entry: MockConfigEntry, kind: str) -> None:
    """Something on a switch."""
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Pump", kind=kind)
    await walk.answer("details", entity="switch.pump")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["data"]["kind"] == kind


async def test_add_load_with_only_a_meter(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """A switch, a power sensor, or both. Nothing at all is refused."""
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Pump", kind="pool")
    await walk.answer("details")
    assert walk.errors == {"base": "switch_or_meter"}
    await walk.answer("details", power="sensor.pump_power")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert "entity" not in walk.result["data"]
    assert walk.result["data"]["power"] == "sensor.pump_power"


async def test_add_aircon(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Comfort limits have to make sense."""
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Lounge", kind="ac")
    await walk.answer("aircon", entity="climate.lounge", too_hot=20)
    assert walk.errors == {"base": "comfort_order"}
    await walk.answer("aircon", too_hot=26)
    assert walk.result["data"]["cool_to"] == 22.0


async def test_aircon_at_home_temperature_and_fan(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """Both are empty at first, saved when picked and gone when cleared."""
    hass.states.async_set(
        "climate.lounge",
        "off",
        {"fan_modes": ["low", "high"], "supported_features": 9},
    )
    walk = await part(hass, entry, "load")
    await walk.answer("user", name="Lounge", kind="ac")
    await walk.answer("aircon", entity="climate.lounge", home_temp=27)
    assert walk.errors == {"home_temp": "home_temp_range"}
    await walk.answer("aircon", home_temp=23.5)
    await walk.answer("aircon_fan", start_fan="low")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["data"]["home_temp"] == 23.5
    assert walk.result["data"]["start_fan"] == "low"

    sub = next(x for x in entry.subentries.values() if x.title == "Lounge")
    manager = hass.config_entries.subentries
    result = await entry.start_subentry_reconfigure_flow(hass, sub.subentry_id)
    walk = Walk(manager, EN["config_subentries"]["load"], result)
    await walk.answer("aircon", home_temp=None)
    await walk.answer("aircon_fan", start_fan=None)
    assert walk.result["type"] is FlowResultType.ABORT
    data = entry.subentries[sub.subentry_id].data
    assert "home_temp" not in data
    assert "start_fan" not in data


async def test_add_appliance(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A name and a power sensor."""
    walk = await part(hass, entry, "appliance")
    await walk.answer("user", name="Washer", power="sensor.washer")
    assert walk.errors == {"power": "no_reading"}
    hass.states.async_set("sensor.washer", "4", {"unit_of_measurement": "W"})
    await walk.answer("user")
    assert walk.result["data"] == {"name": "Washer", "power": "sensor.washer"}


async def test_change_an_appliance(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """The same page, filled in, and the change is kept."""
    for name in ("washer", "dryer"):
        hass.states.async_set(f"sensor.{name}", "4", {"unit_of_measurement": "W"})
    old = ConfigSubentry(
        data=MappingProxyType({"name": "Washer", "power": "sensor.washer"}),
        subentry_type="appliance",
        title="Washer",
        unique_id=None,
    )
    hass.config_entries.async_add_subentry(entry, old)
    manager = hass.config_entries.subentries
    result = await manager.async_init(
        (entry.entry_id, "appliance"),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": old.subentry_id},
    )
    walk = Walk(manager, EN["config_subentries"]["appliance"], result)
    assert walk.offered() == {"name": "Washer", "power": "sensor.washer"}
    await walk.answer("reconfigure", name="Dryer", power="sensor.dryer")
    assert walk.result["type"] is FlowResultType.ABORT
    assert walk.result["reason"] == "reconfigure_successful"
    changed = entry.subentries[old.subentry_id]
    assert (changed.title, dict(changed.data)) == (
        "Dryer",
        {"name": "Dryer", "power": "sensor.dryer"},
    )


async def test_add_plan_to_compare(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    """The same questions as for your own plan."""
    walk = await part(hass, entry, "plan")
    await walk.answer("plan", template="synergy_a1", price_unit="small")
    await walk.answer("plan_rates")
    await walk.answer("plan_window")
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    assert walk.result["title"] == "Synergy Home Plan (A1)"
    assert walk.result["data"]["export_rate"] == 0.02
    assert walk.result["data"]["windows"][0]["direction"] == "export"


@pytest.mark.parametrize("template", ["flat", "synergy_a1"])
async def test_no_export_credit_comparison_plan(
    hass: HomeAssistant, place: str, entry: MockConfigEntry, template: str
) -> None:
    """A plan without buying periods finishes without asking for an empty period."""
    walk = await part(hass, entry, "plan")
    await walk.answer("plan", template=template, price_unit="small")
    assert walk.offered()["no_export_credit"] is False
    await walk.answer("plan_rates", base_rate=32, export_rate=5, no_export_credit=True)
    assert walk.result["type"] is FlowResultType.CREATE_ENTRY
    saved = walk.result["data"]
    assert saved["plan_type"] == "flat"
    assert saved["export_rate"] == 0
    assert saved["windows"] == []
    assert entry.options["plan"] == TOU


# ------------------------------------------------------------------ the words


def test_both_menus_use_the_same_words() -> None:
    """The wizard and the settings say the same thing."""
    both = set(EN["config"]["step"]) & set(EN["options"]["step"])
    for step in both:
        assert EN["config"]["step"][step] == EN["options"]["step"][step]


def test_every_template_has_words() -> None:
    """Each ready-made plan can be chosen by name."""
    from custom_components.hecs.plans import TEMPLATES  # noqa: PLC0415

    known = {*TEMPLATES, "current", "bill", "find"}  # v2 Y2: find my plan
    assert known == set(EN["selector"]["template"]["options"])


async def test_watch_only_survives_skipping_optional_details(
    hass: HomeAssistant, place: str
) -> None:
    walk = await to_plan(hass)
    await walk.answer("plan", template="flat", price_unit="whole")
    await walk.answer("plan_rates", base_rate=0.27)
    await walk.answer("house", watch_only=True, skip=True)
    await walk.answer("alerts", skip=True)
    await walk.answer("ai")
    assert walk.done["watch_only"] is True
    assert "weather" not in walk.done
    assert "skip" not in walk.done


async def test_watch_only_is_visible_above_optional_fields(
    hass: HomeAssistant, place: str, entry: MockConfigEntry
) -> None:
    walk = await (await settings(hass, entry)).choose("init", "house")
    schema = walk.result["data_schema"].schema
    assert str(next(iter(schema))) == "watch_only"
    assert schema["grid_limits"].options["collapsed"]
    await walk.answer("house", watch_only=True, export_limit=0, presence="zone.home")
    assert entry.options["watch_only"]
    assert entry.options["export_limit"] == 0
    assert entry.options["presence"] == "zone.home"
    assert "grid_limits" not in entry.options
    walk = await (await settings(hass, entry)).choose("init", "house")
    assert walk.offered()["export_limit"] == 0
    await walk.answer("house", watch_only=False)
    assert entry.options["export_limit"] == 0
    assert entry.options["presence"] == "zone.home"


async def test_check_shows_zero_and_missing_separately(
    hass: HomeAssistant, place: str
) -> None:
    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 45})
    meters(hass, grid=0, battery=0)
    hass.states.async_set(SOLAR, "unavailable", {"unit_of_measurement": "W"})
    walk = await to_check(await start(hass))
    readings = walk.result["description_placeholders"]["readings"]
    assert "buying 0.00" not in readings
    assert "filling at 0.00" not in readings
    assert readings.count("idle") == 2
    assert "making no reading" not in readings
    assert "no reading" in readings


@pytest.mark.parametrize(
    ("unit", "suffix", "price"), [("small", "c", 25), ("whole", "AUD", 0.25)]
)
async def test_each_price_keeps_its_unit(
    hass: HomeAssistant, place: str, unit: str, suffix: str, price: float
) -> None:
    hass.config.currency = "AUD"
    walk = await to_plan(hass)
    await walk.answer("plan", template="peak_offpeak", price_unit=unit)
    schema = walk.result["data_schema"].schema
    assert schema["base_rate"].config["unit_of_measurement"] == suffix
    assert schema["supply"].config["unit_of_measurement"] == suffix
    await walk.answer("plan_rates", base_rate=price)
    assert (
        walk.result["data_schema"].schema["rate"].config["unit_of_measurement"]
        == suffix
    )
    await walk.answer("plan_window", rate=price)
    periods = walk.result["description_placeholders"]["periods"]
    assert "buying" in periods
    assert suffix in periods


async def test_unfinished_changes_cannot_overwrite_another_save(
    hass: HomeAssistant,
    entry: MockConfigEntry,
) -> None:
    walk = await (await settings(hass, entry)).choose("init", "house")
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "watch_only": True}
    )
    await walk.answer("house", export_limit=4)
    assert walk.result["type"] == FlowResultType.ABORT
    assert walk.result["reason"] == "options_changed"
    assert entry.options["watch_only"]
    assert entry.options.get("export_limit") != 4


async def test_charger_groups_keep_input_when_showing_an_error(
    hass: HomeAssistant,
    entry: MockConfigEntry,
) -> None:
    walk = await part(hass, entry, "car")
    await walk.answer("user", name="Runabout")
    await walk.answer(
        "charger", plugged="binary_sensor.cable", min_amps=16, max_amps=10, grid_soc=55
    )
    assert walk.errors == {"min_amps": "min_above_max"}
    assert walk.result["data_schema"].schema["electrical"].options["collapsed"] is False
    assert walk.offered()["grid_soc"] == 55
    await walk.answer("charger", min_amps=6)
    assert walk.result["data"]["grid_soc"] == 55
    assert "charging" not in walk.result["data"]


async def test_daily_limit_of_a_period(hass: HomeAssistant, place: str) -> None:
    """A limit is checked, saved with its period and left out when blank."""
    walk = await to_plan(hass)
    await walk.answer("plan", template="own", price_unit="small")
    await walk.answer("plan_rates", base_rate=30)
    free = {"name": "Free", "rate": 0, "start": "11:00", "end": "14:00"}
    await walk.answer("plan_window", **free, after_rate=25)
    assert walk.errors == {"limit_kwh": "limit_needed"}
    await walk.answer("plan_window", limit_kwh=0)
    assert walk.errors == {"limit_kwh": "limit_range"}
    await walk.answer("plan_window", limit_kwh=5000)
    assert walk.errors == {"limit_kwh": "limit_range"}
    await walk.answer("plan_window", limit_kwh=24, direction="export")
    assert walk.errors == {"limit_kwh": "limit_buying"}
    await walk.answer("plan_window", direction="import", after_rate=0.25)
    assert walk.errors == {"after_rate": "price_too_small"}
    await walk.answer("plan_window", after_rate=25, another=True)
    await walk.answer("plan_window", name="Night", rate=12, start="01:00", end="06:00")
    await walk.answer("house")
    await walk.answer("alerts")
    await walk.answer("ai")
    first, second = walk.done["plan"]["windows"]
    assert (first["limit"], first["after"]) == (24, 0.25)
    assert "limit" not in second
    assert "after" not in second


async def test_editing_a_plan_keeps_its_daily_limit(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    free = {**TOU["windows"][0], "rate": 0.0, "limit": 24.0, "after": 0.25}
    plan = {**TOU, "windows": [free, TOU["windows"][1]]}
    hass.config_entries.async_update_entry(entry, options={**BASE, "plan": plan})
    walk = await (await settings(hass, entry)).choose("init", "plan")
    await walk.answer("plan")
    await walk.answer("plan_rates")
    assert walk.offered()["limit_kwh"] == 24
    assert walk.offered()["after_rate"] == 25
    await walk.answer("plan_window")
    await walk.answer("plan_window")
    assert entry.options["plan"]["windows"][0] == free
    assert "limit" not in entry.options["plan"]["windows"][1]
