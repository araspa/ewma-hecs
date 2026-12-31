# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The set-up wizard, the settings menu, and the forms for cars, loads and plans."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import replace
from math import isfinite
from typing import Any, Literal, cast, override

import probatio as vol
from homeassistant.components.ai_task.const import AITaskEntityFeature
from homeassistant.components.climate.const import ClimateEntityFeature
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import (
    ATTR_SUPPORTED_FEATURES,
    PERCENTAGE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowHandler, section
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector as sel
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import IntegrationNotFound
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from . import detect, plan_lookup, readings, second_opinion
from .care import car_mapping_conflicts
from .const import (  # v2 X2 adds the demand charge and the sun lost alert
    ALERT_SUN_LOST,
    ALERTS,
    ALL_DAY_TIME,
    CDR_KIND_WORDS,
    CONF_AI_BUDGET,
    CONF_AI_CALENDAR,
    CONF_AI_CALL_COST,
    CONF_AI_FREE,
    CONF_AI_MONTHLY_CALLS,
    CONF_AI_REVIEW,
    CONF_AI_SEEN,
    CONF_AI_TASK,
    CONF_AI_VOTE,
    CONF_ALARMS,
    CONF_ALERTS,
    CONF_ALWAYS_ON_FROM,
    CONF_ALWAYS_ON_UNTIL,
    CONF_ARRAYS,
    CONF_BASE_RATE,
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_FLIP,
    CONF_BATTERY_LAYOUT,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_BOOST,
    CONF_CAPACITY,
    CONF_CAR_KWH,
    CONF_COOL_TO,
    CONF_CURRENT,
    CONF_CURTAIL,
    CONF_DAILY_MINUTES,
    CONF_DEMAND_DAYS,
    CONF_DEMAND_END,
    CONF_DEMAND_KEEP_UNDER,
    CONF_DEMAND_RATE,
    CONF_DEMAND_START,
    CONF_DEVICE,
    CONF_DONE,
    CONF_DRIVER,
    CONF_EMPTY_SUN,
    CONF_ENTITY,
    CONF_EXPORT_CONTROL,
    CONF_EXPORT_LIMIT,
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_EXPORT_RATE,
    CONF_FORECAST_ENTRIES,
    CONF_FROM,
    CONF_FROM_BATTERY,
    CONF_GRID_BOUGHT,
    CONF_GRID_EXPORT,
    CONF_GRID_FLIP,
    CONF_GRID_IMPORT,
    CONF_GRID_LAYOUT,
    CONF_GRID_OFF,
    CONF_GRID_POWER,
    CONF_GRID_SENSOR,
    CONF_GRID_SOC,
    CONF_GRID_SOLD,
    CONF_GUST_WEATHER,
    CONF_HAS_BATTERY,
    CONF_HAS_SOLAR,
    CONF_HEAT_TO,
    CONF_HOME_TEMP,
    CONF_HOST,
    CONF_IMPORT_LIMIT,
    CONF_INDOOR,
    CONF_INVERTER,
    CONF_INVERTER_ACTIONS,
    CONF_INVERTER_ROLES,
    CONF_KIND,
    CONF_KW,
    CONF_LEARN_READY,
    CONF_LIMIT_ENTITY,
    CONF_LINKS,
    CONF_LIVE_EXPORT,
    CONF_LIVE_EXTRA,
    CONF_LIVE_IMPORT,
    CONF_LOAD_POWER,
    CONF_MAX_AMPS,
    CONF_MAX_CHARGE,
    CONF_MAX_DISCHARGE,
    CONF_MIN_AMPS,
    CONF_MIN_OFF,
    CONF_MIN_ON,
    CONF_MIN_SOC,
    CONF_NAME,
    CONF_NO_EXPORT,
    CONF_NOTIFY,
    CONF_OPEN_METEO,
    CONF_OUTDOOR,
    CONF_PASSWORD,
    CONF_PHASE_CONTROL,
    CONF_PHASE_LIMIT,
    CONF_PHASE_MARGIN,
    CONF_PHASES,
    CONF_PLAN,
    CONF_PLAN_NAME,
    CONF_PLAN_TYPE,
    CONF_PLUG_AT,
    CONF_PLUGGED,
    CONF_PORT,
    CONF_POWER,
    CONF_PRESENCE,
    CONF_PRICE_UNIT,
    CONF_PUSH_TOPICS,
    CONF_QUIET_END,
    CONF_QUIET_START,
    CONF_REPORT_AT,
    CONF_ROUND_TRIP,
    CONF_SHARE_EARLY,
    CONF_SHARE_FROM,
    CONF_SHARE_FULL,
    CONF_SHORT_STEPS,
    CONF_SKIP,
    CONF_SOC,
    CONF_SOLAR_LIMIT,
    CONF_SOLAR_POWER,
    CONF_SOLAR_STRINGS,
    CONF_SPARE_ORDER,
    CONF_START,
    CONF_START_FAN,
    CONF_STOP,
    CONF_STORM,
    CONF_SUN_SHARE,
    CONF_SUPPLY,
    CONF_SWITCH,
    CONF_TIMER_END,
    CONF_TIMER_START,
    CONF_TO,
    CONF_TOO_COLD,
    CONF_TOO_HOT,
    CONF_TRACKER,
    CONF_UNIT,
    CONF_USER,
    CONF_VOLTS,
    CONF_WAKE,
    CONF_WARNING_ENTITIES,
    CONF_WATCH_ONLY,
    CONF_WATER_TEMP,
    CONF_WEAR,
    CONF_WEATHER,
    CONF_WINDOWS,
    CONF_WORKDAY,
    DEFAULT_ALERTS,
    DEFAULT_PLUG_AT,
    DEFAULT_REPORT_AT,
    DEFAULT_TOPICS,
    DEMAND_END,
    DEMAND_KEEP_UNDER,
    DEMAND_KEYS,
    DEMAND_START,
    DOMAIN,
    FIND_COUNTRY,
    FIND_PLAN,
    KIND_AC,
    KIND_HOT_WATER,
    KIND_POOL,
    KINDS,
    LAYOUT_NET,
    LAYOUT_SPLIT,
    LEGACY_TOPICS,
    PHASE_MARGIN_A,
    PLAN_FLAT,
    PLAN_LIVE,
    PLAN_TOU,
    SUB_APPLIANCE,
    SUB_CAR,
    SUB_LOAD,
    SUB_PLAN,
    TOPICS,
    UNIT_SMALL,
    UNIT_WHOLE,
)
from .core import bill, ev, payback
from .core.allowance import MOST_LIMIT_KWH
from .core.baseload import MIN_HOURS, NIGHT_HOURS
from .core.cdr import Listed, plans_for, to_plan
from .core.grid import NO_ANSWER, off_states
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .foresight import demand_spec  # v2 X2
from .inverters import CUSTOM, DIRECT, NONE, PRESETS, Role, Step, match_option
from .link import (
    DRIVERS,
    Found,
    LinkAuthError,
    LinkConfig,
    LinkError,
    Reading,
    probe,
    scan,
)
from .links import (
    Links,
    controllable,
    covered,
    home_networks,
    inverters,
    limits,
    same_place,
    to_option,
    try_out,
)
from .meters import Meters, makes_power, read_meters
from .plans import DARWIN, PERTH, TEMPLATES
from .price_feed import suggest_live
from .sensor import _plan_costs

_LOGGER = logging.getLogger(__name__)

Input = dict[str, Any] | None

AUTO = "auto"  # find out which kind of inverter it is
PROBE_WITHIN_S = 60

CURRENT_PLAN = "current"
BILL_PLAN = "bill"
BACK_TO_PLANS = "back"  # from the Synergy plans to the full list
NO_EXPORT_CREDIT = "no_export_credit"
_PRICE = sel.NumberSelector(sel.NumberSelectorConfig(min=-10, max=1000, step="any"))
BILL_STRUCTURE = vol.Schema(
    {
        vol.Required("plan_name", description="Name of the plan"): sel.TextSelector(),
        vol.Required(
            "base_rate", description="Price of one kWh outside every period"
        ): _PRICE,
        vol.Required(
            "export_rate", description="Price paid for one kWh sent to the grid"
        ): _PRICE,
        vol.Required("supply", description="Fixed charge for one day"): _PRICE,
        vol.Required(
            "periods", description="JSON list of the price periods"
        ): sel.TextSelector(),
    }
)
DOLLARS = {"AUD", "CAD", "CHF", "EUR", "GBP", "NZD", "USD"}
ARRAY_KEYS = ("kwp", "tilt", "azimuth")
# For the unit check: the least a price can be in cents, the most in whole units.
# A charge by the day is bigger than a price per kWh. An extra per kWh can be a
# fee of a fraction of a cent, so only too big is caught.
PRICE_LIMITS = {CONF_SUPPLY: (5.0, 20.0), CONF_LIVE_EXTRA: (0.0, 5.0)}
MAX_ARRAYS = 6
MAX_PLACES = 10  # places in the order of who gets the spare sun
USUAL_ORDER = "usual"
SUPPLY_PHASE = "supply_phase"
PHASE_LIMIT = CONF_PHASE_LIMIT
PHASE_LINES = (1, 2, 3)


# ------------------------------------------------------------------- selectors


def _number(
    low: float,
    high: float,
    step: float | Literal["any"] = "any",
    unit: str | None = None,
) -> sel.NumberSelector:
    config = sel.NumberSelectorConfig(
        min=low, max=high, step=step, mode=sel.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return sel.NumberSelector(config)


def _entity(
    *domains: str,
    device_class: str | list[str] | None = None,
    units: list[str] | None = None,
    multiple: bool = False,
) -> sel.EntitySelector:
    """An entity picker. With a class and units, either one is enough."""
    base: dict[str, Any] = {"domain": list(domains)} if domains else {}
    filters: list[Any] = []
    if device_class:
        filters.append({**base, "device_class": device_class})
    if units:
        filters.append({**base, "unit_of_measurement": units})
    if not filters and base:
        filters.append(base)
    return sel.EntitySelector(
        sel.EntitySelectorConfig(filter=filters, multiple=multiple)
    )


# A flexible-export limit is read as power. Anything else is ignored.
LIMIT_UNITS: list[str] = [
    UnitOfPower.WATT,
    UnitOfPower.KILO_WATT,
    UnitOfPower.MEGA_WATT,
]


def _grid_error(answers: dict[str, Any]) -> str | None:
    """A grid sensor needs a meaning, one the kind of sensor can actually say."""
    if not (entity := answers.get(CONF_GRID_SENSOR)):
        answers.pop(CONF_GRID_OFF, None)
        return None
    states = off_states(answers.get(CONF_GRID_OFF))
    if not states or states.intersection(NO_ANSWER):  # no answer is never off
        return "grid_state_needed"
    if not entity.startswith("sensor.") and states not in ({"on"}, {"off"}):
        return "grid_state_on_off"
    return None


def _power(*, multiple: bool = True) -> sel.EntitySelector:
    units: list[str] = [UnitOfPower.WATT, UnitOfPower.KILO_WATT]
    return _entity("sensor", device_class="power", units=units, multiple=multiple)


def _counter() -> sel.EntitySelector:
    """The meter's own energy counters. A two-rate meter has one for each rate."""
    units: list[str] = [
        UnitOfEnergy.WATT_HOUR,
        UnitOfEnergy.KILO_WATT_HOUR,
        UnitOfEnergy.MEGA_WATT_HOUR,
    ]
    return _entity("sensor", device_class="energy", units=units, multiple=True)


def _temperature(other: str, *, multiple: bool = False) -> sel.EntitySelector:
    """A thermometer, or another kind of entity that knows the temperature."""
    return sel.EntitySelector(
        sel.EntitySelectorConfig(
            filter=[
                {"domain": "sensor", "device_class": "temperature"},
                {"domain": other},
            ],
            multiple=multiple,
        )
    )


def _soc() -> sel.EntitySelector:
    return _entity("sensor", device_class="battery", units=[PERCENTAGE])


def _choice(
    options: list[str], key: str, *, multiple: bool = False, as_list: bool = False
) -> sel.SelectSelector:
    """A choice whose labels are in the translations."""
    return sel.SelectSelector(
        sel.SelectSelectorConfig(
            options=options,
            translation_key=key,
            multiple=multiple,
            mode=sel.SelectSelectorMode.LIST
            if as_list
            else sel.SelectSelectorMode.DROPDOWN,
        )
    )


def _labelled(
    options: Mapping[str, str], *, multiple: bool = False, custom: bool = False
) -> sel.SelectSelector:
    """A choice whose labels are names, which are the same in every language."""
    return sel.SelectSelector(
        sel.SelectSelectorConfig(
            options=[
                sel.SelectOptionDict(value=value, label=label)
                for value, label in options.items()
            ],
            multiple=multiple,
            custom_value=custom,
            mode=sel.SelectSelectorMode.DROPDOWN,
        )
    )


YES = sel.BooleanSelector()
PASSWORD = sel.TextSelector(sel.TextSelectorConfig(type=sel.TextSelectorType.PASSWORD))
TEXT = sel.TextSelector()
TIME = sel.TimeSelector()
ACTIONS = sel.ActionSelector()


def _clean(data: Mapping[str, Any]) -> dict[str, Any]:
    """Drop empty answers, so a missing key always means 'not set'."""
    return {k: v for k, v in data.items() if v not in (None, "", [], {})}


def _boost_without_thermostat(data: Mapping[str, Any]) -> bool:
    """Extra heat asked for, but nothing whose temperature HECS can set."""
    entity = str(data.get(CONF_ENTITY) or "")
    return bool(data.get(CONF_BOOST)) and not entity.startswith(
        ("water_heater.", "climate.")
    )


_AI_HELP = "https://www.home-assistant.io/integrations/"
_AI_SKIP = "Skip and use local forecasts"
_AI_GUIDES = {
    "ollama": (
        "Ollama",
        "Run Ollama on a computer at home, install a model and note your server URL. Choose a local model to keep requests on your network.",
    ),
    "openai_conversation": (
        "OpenAI",
        "Create a paid API key on the OpenAI platform and check your billing limits. A ChatGPT subscription does not cover API charges.",
    ),
    "anthropic": (
        "Anthropic",
        "Set up API billing in the Anthropic Console and create an API key for Claude. Check the spending limits before using it.",
    ),
    "google_generative_ai_conversation": (
        "Google Gemini",
        "Check Google's [Gemini API terms](https://ai.google.dev/gemini-api/terms) for developer eligibility, region and billing. If eligible, create a key in Google AI Studio. Keep personal data out of unpaid services.",
    ),
}


def _ai_comparison(status: Mapping[str, Any]) -> str:
    """Report matched forecast errors separately, without making a bill claim."""
    days = status.get("comparison_days")
    parts: list[str] = []
    if isinstance(days, int) and not isinstance(days, bool) and days > 0:
        for label, key in (
            ("Solar", "solar_error_change_pct"),
            ("House use", "load_error_change_pct"),
        ):
            value = status.get(key)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not isfinite(value)
            ):
                continue
            change = round(value, 1)
            if change:
                direction = "lower" if change > 0 else "higher"
                parts.append(f"{label} error was {abs(change):g}% {direction}.")
            else:
                parts.append(f"{label} error was unchanged (0%).")
        if parts:
            unit = "day" if days == 1 else "days"
            stage = "Early results" if days < 10 else "Your results"
            return (
                f"**{stage} · AI compared with local forecasts over {days} matched {unit}**\n\n"
                + " ".join(parts)
            )
    return (
        "No reliable percentage for your home yet. "
        "**Example only** — if the local forecast misses by 5 kWh and AI misses by 4 kWh, "
        "the forecast error is 20% lower. Your bill could stay the same."
    )


_AI_SHARING = (CONF_AI_REVIEW, CONF_AI_CALENDAR)
_AI_COSTS = (CONF_AI_MONTHLY_CALLS, CONF_AI_FREE, CONF_AI_CALL_COST, CONF_AI_BUDGET)
_AI_KEYS = (CONF_AI_TASK, CONF_AI_VOTE, *_AI_SHARING, *_AI_COSTS)


def _ai_cost_errors(data: Mapping[str, Any]) -> dict[str, str]:
    """A monetary cap needs a price. Never count unknown charges as free."""
    calls = data[CONF_AI_MONTHLY_CALLS]
    price = data[CONF_AI_CALL_COST]
    budget = data[CONF_AI_BUDGET]
    errors: dict[str, str] = {}
    if not 0 <= calls <= 100 or int(calls) != calls:
        errors[CONF_AI_MONTHLY_CALLS] = "ai_calls"
    if not 0 <= price <= 1_000_000 or (price and data.get(CONF_AI_FREE)):
        errors[CONF_AI_CALL_COST] = "ai_price"
    if not 0 <= budget <= 1_000_000 or (
        budget and not price and not data.get(CONF_AI_FREE)
    ):
        errors[CONF_AI_BUDGET] = "ai_budget"
    return errors


# The hours HECS learns the always-on use from, unless the owner chooses others.
_ALWAYS_ON_HOURS = {
    CONF_ALWAYS_ON_FROM: NIGHT_HOURS[0],
    CONF_ALWAYS_ON_UNTIL: NIGHT_HOURS[-1] + 1,
}
_DEMAND_GROUP = {"demand": DEMAND_KEYS}
_RUN_GROUP = {"schedule": (CONF_FROM, CONF_TO, CONF_MIN_ON, CONF_MIN_OFF)}
_SECTIONS: dict[str, Mapping[str, tuple[str, ...]]] = {
    "house": {
        "grid_limits": (
            CONF_IMPORT_LIMIT,
            CONF_EXPORT_LIMIT,
            CONF_EXPORT_LIMIT_ENTITY,
            CONF_EXPORT_CONTROL,
            CONF_CURTAIL,
        ),
        "comfort": (
            CONF_WEATHER,
            CONF_OUTDOOR,
            CONF_INDOOR,
            CONF_WORKDAY,
            CONF_PRESENCE,
        ),
        "warnings": (
            CONF_STORM,
            CONF_WARNING_ENTITIES,
            CONF_GUST_WEATHER,
            CONF_ALARMS,
            CONF_GRID_SENSOR,
            CONF_GRID_OFF,
        ),
        "always_on": tuple(_ALWAYS_ON_HOURS),
    },
    "alerts": {
        "timing": (CONF_QUIET_START, CONF_QUIET_END, CONF_REPORT_AT, CONF_PLUG_AT),
    },
    "ai_settings": {
        "sharing": _AI_SHARING,
        "costs": _AI_COSTS,
    },
    "plan_rates": _DEMAND_GROUP,
    "plan_live": _DEMAND_GROUP,
    "phase_monitoring": {
        "voltage": tuple(f"phase_voltage_{n}" for n in PHASE_LINES),
        "power": tuple(f"phase_power_{n}" for n in PHASE_LINES),
    },
    "charger": {
        "electrical": (
            CONF_MIN_AMPS,
            CONF_MAX_AMPS,
            CONF_PHASES,
            SUPPLY_PHASE,
            CONF_VOLTS,
        ),
        "charging": (
            CONF_FROM_BATTERY,
            CONF_GRID_SOC,
            CONF_SUN_SHARE,
            CONF_LEARN_READY,
            CONF_LIMIT_ENTITY,
        ),
        "driver": (CONF_WAKE, CONF_START, CONF_STOP, CONF_TIMER_START, CONF_TIMER_END),
    },
    "details": _RUN_GROUP,
    "aircon": _RUN_GROUP,
}


def _grouped(step: str, schema: vol.Schema, errors: Mapping[str, str]) -> vol.Schema:
    """Fold related optional fields without changing the stored keys or defaults."""
    fields = dict(schema.schema)
    for name, keys in _SECTIONS.get(step, {}).items():
        group = {k: v for k, v in fields.items() if k in keys}
        if not group:
            continue
        for key in group:
            del fields[key]
        # Keep corrections and the hardware limits for charging in view.
        collapsed = name != "electrical" and not set(errors).intersection(group)
        # Home Assistant uses a parent default instead of the nested values.
        # Leave it unset so unopened sections keep existing values and defaults.
        fields[vol.Required(name)] = section(
            vol.Schema(group), {"collapsed": collapsed}
        )
    return vol.Schema(fields)


def _answers(step: str, submitted: dict[str, Any]) -> dict[str, Any]:
    """Return flat answers for persistence, including cleared form sections."""
    answers = submitted.copy()
    for name in _SECTIONS[step]:
        answers.update(answers.pop(name, {}))
    return answers


def _hhmm(value: Any) -> str:
    return str(value)[:5]


def _kw(value: float | None) -> str:
    return "no reading" if value is None else f"{value:.2f} kW"


def _payback_errors(answers: Mapping[str, Any], today: str) -> dict[str, str]:
    """A cost needs a start day, and a start day is not in the future."""
    errors = {
        key: "payback_date_future"
        for key in (payback.SOLAR_SINCE, payback.BATTERY_SINCE)
        if answers.get(key) and str(answers[key]) > today
    }
    pairs = (
        (payback.SOLAR_COST, payback.SOLAR_SINCE),
        (payback.BATTERY_COST, payback.BATTERY_SINCE),
    )
    if answers.get(payback.BOTH_COST):
        if any(answers.get(cost) for cost, _ in pairs):
            errors[payback.BOTH_COST] = "payback_one_or_both"
        elif not any(answers.get(since) for _, since in pairs):
            errors[payback.BOTH_COST] = "payback_date_needed"
        return errors
    for cost, since in pairs:
        if answers.get(cost) and not answers.get(since):
            errors[since] = "payback_date_needed"
    return errors


# ------------------------------------------------------------------ power plan


class PlanSteps(FlowHandler[Any, Any, Any]):
    """The questions about a power plan. Used for your plan and for comparisons."""

    plan: dict[str, Any]
    _unit = UNIT_SMALL
    _no_export_credit = False
    # Set once an AI has filled the prices from a bill: the boxes already asked about.
    _bill_asked: set[str] | None = None
    _drafts: list[dict[str, Any]]
    _kept: list[dict[str, Any]]

    async def _plan_done(self) -> Any:
        raise NotImplementedError

    # v2 X2: a demand charge. Only the house's own plan asks for one.
    _demand = False

    def _price_unit(self) -> str:
        """The price scale chosen on the preceding screen, including on retries."""
        if self._unit == UNIT_WHOLE:
            return self.hass.config.currency
        return "p" if self.hass.config.currency == "GBP" else "c"

    def _demand_fields(self) -> dict[Any, Any]:
        """The demand charge questions, or none."""
        if not self._demand:
            return {}
        return {
            vol.Optional(CONF_DEMAND_RATE): _number(0, 100000, unit=self._price_unit()),
            vol.Optional(CONF_DEMAND_START): TIME,
            vol.Optional(CONF_DEMAND_END): TIME,
            vol.Optional(CONF_DEMAND_DAYS): _choice(
                ["all", "weekdays", "weekends"], "days"
            ),
            vol.Optional(CONF_DEMAND_KEEP_UNDER): _number(0, 100, 0.1, "kW"),
        }

    def _demand_answer(
        self, user_input: Mapping[str, Any], errors: dict[str, str]
    ) -> dict[str, Any]:
        """The demand charge as stored. Empty when there is none or it is wrong."""
        if not self._demand or not user_input.get(CONF_DEMAND_RATE):
            return {}
        rate = user_input[CONF_DEMAND_RATE]
        filled = self.plan.get(CONF_DEMAND_RATE)
        if problem := self._check_rate(rate, filled, box=CONF_DEMAND_RATE):
            errors[CONF_DEMAND_RATE] = problem
            return {}
        found = {
            CONF_DEMAND_RATE: self._stored(rate),
            CONF_DEMAND_START: _hhmm(user_input.get(CONF_DEMAND_START) or DEMAND_START),
            CONF_DEMAND_END: _hhmm(user_input.get(CONF_DEMAND_END) or DEMAND_END),
            CONF_DEMAND_DAYS: user_input.get(CONF_DEMAND_DAYS) or "all",
            CONF_DEMAND_KEEP_UNDER: float(
                user_input.get(CONF_DEMAND_KEEP_UNDER, DEMAND_KEEP_UNDER)
            ),
        }
        try:
            demand_spec(found)
        except ValueError:
            errors[CONF_DEMAND_RATE] = "demand_bad"
            return {}
        return found

    def _demand_shown(self, shown: dict[str, Any]) -> dict[str, Any]:
        """The stored demand rate in the unit the person types in."""
        if shown.get(CONF_DEMAND_RATE) is not None:
            shown[CONF_DEMAND_RATE] = self._shown(shown[CONF_DEMAND_RATE])
        return shown

    def _shown(self, rate: Any) -> float | None:
        """A stored price in the unit the person types in."""
        if rate is None:
            return None
        # An edit to buyback terms must round-trip fixed import prices and
        # daily charges at the same precision as _stored, even in whole units.
        digits = 4 if self.plan.get(CONF_PLAN_TYPE) == PLAN_LIVE else 7
        return round(float(rate) * (100 if self._unit == UNIT_SMALL else 1), digits)

    def _stored(self, rate: Any) -> float:
        return round(float(rate or 0) / (100 if self._unit == UNIT_SMALL else 1), 7)

    def _check_rate(
        self,
        rate: Any,
        filled: Any = None,
        least: float = 1.0,
        most: float = 5.0,
        *,
        box: str,
    ) -> str | None:
        """Catch dollars typed as cents, and the other way round.

        `filled` is the stored price HECS put in the box. Left as it was, it was
        not typed in the wrong unit: some selling prices are far below a cent.
        A figure an AI read from a bill can be wrong all the same, so it is asked
        about once, under the name of its `box`.
        """
        value = float(rate or 0)
        if self.hass.config.currency not in DOLLARS:
            return None
        left = value == self._shown(filled)
        if left and (self._bill_asked is None or box in self._bill_asked):
            return None
        problem = None
        # A small negative price in cents is real: a few hours of paid-to-use power.
        if self._unit == UNIT_SMALL and 0 < value < least:
            problem = "price_too_small"
        elif self._unit == UNIT_WHOLE and abs(value) > most:
            problem = "price_too_big"
        if problem and left and self._bill_asked is not None:
            self._bill_asked.add(box)
            return "price_from_bill"
        return problem

    def _check_prices(
        self, answers: Mapping[str, Any], keys: tuple[str, ...], errors: dict[str, str]
    ) -> None:
        """Run the unit check over the prices of one page."""
        for key in keys:
            limits = PRICE_LIMITS.get(key, ())
            if problem := self._check_rate(
                answers.get(key), self.plan.get(key), *limits, box=key
            ):
                errors[key] = problem

    def _data_tasks(self) -> dict[str, str]:
        """Only active tasks offering structured data. An unused task may be unknown."""
        registry = er.async_get(self.hass)
        tasks: dict[str, str] = {}
        for state in self.hass.states.async_all("ai_task"):
            entity = registry.async_get(state.entity_id)
            flags = state.attributes.get(ATTR_SUPPORTED_FEATURES)
            if (
                state.state != STATE_UNAVAILABLE
                and (entity is None or not entity.disabled)
                and isinstance(flags, int)
                and flags & AITaskEntityFeature.GENERATE_DATA
            ):
                tasks[state.entity_id] = f"{state.name} ({state.entity_id})"
        return tasks

    async def async_step_plan(self, user_input: Input = None) -> Any:
        """Pick a plan to start from."""
        plan = getattr(self, "plan", {})
        if user_input is not None:
            self._unit = user_input[CONF_PRICE_UNIT]
            choice = user_input["template"]
            if choice == FIND_PLAN:  # v2 Y2
                self.plan = {**plan, CONF_PRICE_UNIT: self._unit}
                return await self.async_step_plan_find()
            if choice == BILL_PLAN:
                self.plan = {**plan, CONF_PRICE_UNIT: self._unit}
                return await self.async_step_plan_bill()
            if choice != CURRENT_PLAN:
                template = TEMPLATES[choice]
                buying, selling = plan.get(CONF_LIVE_IMPORT), plan.get(CONF_LIVE_EXPORT)
                if template.source:
                    # The company's own integration made these sensors.
                    found = suggest_live(self.hass, template.source)
                    buying, selling = found[0] or buying, found[1] or selling
                plan = {
                    CONF_PLAN_TYPE: template.kind,
                    CONF_PLAN_NAME: template.name,
                    CONF_BASE_RATE: template.base
                    if template.base is not None
                    else plan.get(CONF_BASE_RATE),
                    CONF_EXPORT_RATE: template.export,
                    CONF_SUPPLY: template.supply,
                    CONF_LIVE_IMPORT: buying,
                    CONF_LIVE_EXPORT: selling,
                    CONF_WINDOWS: [p.draft() for p in template.periods],
                }
            self.plan = {**plan, CONF_PRICE_UNIT: self._unit}
            if self.plan.get(CONF_PLAN_TYPE) == PLAN_LIVE:
                return await self.async_step_plan_live()
            return await self.async_step_plan_rates()
        options = list(TEMPLATES)
        if self._data_tasks():
            options.append(BILL_PLAN)  # only offered when there is an AI to read it
        if self.hass.config.country == FIND_COUNTRY:  # v2 Y2: published plans
            options.append(FIND_PLAN)
        if plan.get(CONF_PLAN_TYPE):
            options.insert(0, CURRENT_PLAN)
        installed = next(
            (
                key
                for key, t in TEMPLATES.items()
                if t.source and suggest_live(self.hass, t.source)[0]
            ),
            "peak_offpeak",
        )
        default = options[0] if CURRENT_PLAN in options else installed
        unit = plan.get(CONF_PRICE_UNIT, UNIT_SMALL)
        return self.async_show_form(
            step_id="plan",
            data_schema=vol.Schema(
                {
                    vol.Required("template", default=default): _choice(
                        options, "template"
                    ),
                    vol.Required(CONF_PRICE_UNIT, default=unit): _choice(
                        [UNIT_SMALL, UNIT_WHOLE], "price_unit", as_list=True
                    ),
                }
            ),
            errors=self._lookup_error(),  # v2 Y2
        )

    async def async_step_plan_bill(self, user_input: Input = None) -> Any:
        """Paste a bill and let an AI find the prices. The person checks them next."""
        errors: dict[str, str] = {}
        tasks = self._data_tasks()
        if not tasks:
            return await self.async_step_plan()
        if user_input is not None and user_input[CONF_AI_TASK] not in tasks:
            errors[CONF_AI_TASK] = "bill_unread"
        elif user_input is not None:
            lines = bill.rate_lines(user_input["bill"])
            found = await self._read_bill(user_input[CONF_AI_TASK], lines)
            if found is None:
                errors["base"] = "bill_unread"
            else:
                self.plan = {
                    **found,
                    CONF_LIVE_IMPORT: None,
                    CONF_PRICE_UNIT: self._unit,
                }
                self._bill_asked = set()
                return await self.async_step_plan_rates()
        schema = vol.Schema(
            {
                vol.Required(CONF_AI_TASK): _labelled(tasks),
                vol.Required("bill"): sel.TextSelector(
                    sel.TextSelectorConfig(multiline=True)
                ),
            }
        )
        chosen = getattr(self, "options", {}).get(CONF_AI_TASK)
        # The provider may have rejected sensitive input. Never echo a full
        # bill back in the form response, even as a suggested value.
        chosen = (user_input or {}).get(CONF_AI_TASK, chosen)
        shown = {CONF_AI_TASK: chosen} if chosen in tasks else {}
        return self.async_show_form(
            step_id="plan_bill",
            data_schema=self.add_suggested_values_to_schema(schema, shown),
            errors=errors,
        )

    async def _read_bill(self, entity_id: str, lines: str) -> dict[str, Any] | None:
        """Ask the AI. It is sent the price lines of the bill and nothing else."""
        if not lines:
            return None
        from homeassistant.components.ai_task import (  # noqa: PLC0415
            async_generate_data,
        )

        try:
            async with asyncio.timeout(second_opinion.PROVIDER_WAIT_S):
                result = await async_generate_data(
                    self.hass,
                    task_name="HECS power plan",
                    entity_id=entity_id,
                    instructions=bill.question(lines),
                    structure=BILL_STRUCTURE,
                )
        except Exception as err:  # a provider can raise its own errors
            _LOGGER.warning("The AI could not read the bill (%s)", type(err).__name__)
            return None
        if not isinstance(result.data, Mapping):
            return None
        return bill.read_plan(result.data, self.hass.config.currency in DOLLARS)

    async def async_step_plan_live(self, user_input: Input = None) -> Any:
        """Prices that come from another integration."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _answers("plan_live", user_input)
            data = _clean(user_input)
            amounts = (CONF_BASE_RATE, CONF_EXPORT_RATE, CONF_SUPPLY, CONF_LIVE_EXTRA)
            self._check_prices(data, amounts, errors)
            if data.get(CONF_BASE_RATE) is None:
                errors[CONF_BASE_RATE] = "price_needed"
            demand = self._demand_answer(data, errors)  # v2 X2
            if not errors:
                for key in DEMAND_KEYS:
                    data.pop(key, None)
                data.update(demand)
                if not data.get(CONF_SHORT_STEPS):
                    data.pop(CONF_SHORT_STEPS, None)
                for key in amounts:
                    data[key] = self._stored(data.get(key))
                self.plan = {
                    CONF_PLAN_TYPE: PLAN_LIVE,
                    CONF_PRICE_UNIT: self._unit,
                    CONF_WINDOWS: [],
                    **data,
                }
                return await self._plan_done()
        prices = _entity("sensor", "event", "input_number")
        money = _number(-1000, 100000, unit=self._price_unit())
        schema = vol.Schema(
            {
                vol.Required(CONF_PLAN_NAME): TEXT,
                vol.Required(CONF_LIVE_IMPORT): prices,
                vol.Optional(CONF_LIVE_EXPORT): prices,
                vol.Optional(CONF_LIVE_EXTRA): money,
                vol.Optional(CONF_BASE_RATE): money,
                vol.Optional(CONF_EXPORT_RATE): money,
                vol.Optional(CONF_SUPPLY): money,
                **self._step_fields(),
                **self._demand_fields(),  # v2 X2
            }
        )
        return self.async_show_form(
            step_id="plan_live",
            data_schema=_grouped(
                "plan_live",
                self.add_suggested_values_to_schema(
                    schema, user_input or self._plan_shown()
                ),
                errors,
            ),
            errors=errors,
        )

    def _step_fields(self) -> dict[Any, Any]:
        """Only the home's own plan steers the battery, not one to compare with."""
        return {vol.Optional(CONF_SHORT_STEPS, default=False): sel.BooleanSelector()}

    def _plan_shown(self) -> dict[str, Any]:
        shown = dict(self.plan)
        for key in (CONF_BASE_RATE, CONF_EXPORT_RATE, CONF_SUPPLY, CONF_LIVE_EXTRA):
            shown[key] = self._shown(shown.get(key))
        return _clean(self._demand_shown(shown))  # v2 X2

    async def async_step_plan_rates(self, user_input: Input = None) -> Any:
        """Prices that apply outside any special period."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _answers("plan_rates", user_input)
            self._no_export_credit = user_input.get(NO_EXPORT_CREDIT, False)
            rates = (
                {**user_input, CONF_EXPORT_RATE: 0.0}
                if self._no_export_credit
                else user_input
            )
            self._check_prices(
                rates, (CONF_BASE_RATE, CONF_EXPORT_RATE, CONF_SUPPLY), errors
            )
            if user_input.get(CONF_BASE_RATE) is None:
                errors[CONF_BASE_RATE] = "price_needed"
            demand = self._demand_answer(user_input, errors)  # v2 X2
            if not errors:
                for key in DEMAND_KEYS:
                    self.plan.pop(key, None)
                self.plan.update(demand)
                self.plan[CONF_PLAN_NAME] = user_input[CONF_PLAN_NAME]
                self._notes = ()  # v2 Y2
                for key in (CONF_BASE_RATE, CONF_EXPORT_RATE, CONF_SUPPLY):
                    self.plan[key] = self._stored(rates.get(key))
                drafts = list(self.plan.get(CONF_WINDOWS) or ())
                self._drafts = self._applicable_periods(drafts)
                # A blank custom plan needs its first period. A template whose
                # only periods were for selling becomes a flat plan instead.
                needs_period = not drafts and self.plan.get(CONF_PLAN_TYPE) == PLAN_TOU
                self._kept = []
                if self._drafts or needs_period:
                    return await self.async_step_plan_window()
                return await self._finish_windows()
        money = _number(-1000, 100000, unit=self._price_unit())
        schema = vol.Schema(
            {
                vol.Required(CONF_PLAN_NAME): TEXT,
                vol.Optional(CONF_BASE_RATE): money,
                vol.Optional(CONF_EXPORT_RATE): money,
                vol.Optional(NO_EXPORT_CREDIT, default=False): YES,
                vol.Optional(CONF_SUPPLY): money,
                **self._demand_fields(),  # v2 X2
            }
        )
        return self.async_show_form(
            step_id="plan_rates",
            data_schema=_grouped(
                "plan_rates",
                self.add_suggested_values_to_schema(
                    schema, user_input or self._plan_shown()
                ),
                errors,
            ),
            errors=errors,
            description_placeholders={"notes": self._notes_text()},  # v2 Y2
        )

    async def async_step_plan_window(self, user_input: Input = None) -> Any:
        """One price period at a time."""
        errors: dict[str, str] = {}
        extra = not self._drafts  # a period the person is adding
        draft: dict[str, Any] = self._drafts[0] if self._drafts else {}
        if user_input is not None:
            another = user_input.get("another", False)
            if not user_input.get("remove"):
                if user_input.get("rate") is None:
                    errors["rate"] = "price_needed"
                elif problem := self._check_rate(
                    user_input["rate"],
                    draft.get("rate"),
                    box=f"period {len(self._drafts)}",  # each period on its own
                ):
                    errors["rate"] = problem
                elif (
                    _hhmm(user_input["start"])
                    == _hhmm(user_input["end"])
                    != (
                        ALL_DAY_TIME  # v2 Y2: 00:00 to 00:00 is all day
                    )
                ):
                    errors["end"] = "same_time"
                elif limit := self._check_limit(user_input, draft):
                    errors[limit[0]] = limit[1]
                else:
                    self._kept.append(
                        {
                            "name": user_input["name"],
                            "rate": self._stored(user_input["rate"]),
                            "start": _hhmm(user_input["start"]),
                            "end": _hhmm(user_input["end"]),
                            "days": user_input["days"],
                            "months": [int(m) for m in user_input.get("months") or ()],
                            "direction": user_input["direction"],
                            **self._limit_kept(user_input),
                        }
                    )
            if not errors:
                if self._drafts:
                    self._drafts.pop(0)
                if self._drafts or another:
                    return await self.async_step_plan_window()
                return await self._finish_windows()
        # The period's own days and direction are the defaults, not only the
        # suggestions: a client that leaves them out must not turn a buyback
        # period into an import one.
        fields: dict[Any, Any] = {
            vol.Required("name"): TEXT,
            vol.Optional("rate"): _number(-1000, 100000, unit=self._price_unit()),
            vol.Required("start"): TIME,
            vol.Required("end"): TIME,
            vol.Required("days", default=draft.get("days") or "all"): _choice(
                ["all", "weekdays", "weekends"], "days"
            ),
            vol.Required(
                "direction", default=draft.get("direction") or "import"
            ): _choice(
                ["import"] if self._no_export_credit else ["import", "export"],
                "direction",
            ),
            vol.Optional("months"): _choice(
                [str(m) for m in range(1, 13)], "months", multiple=True
            ),
        }
        if self.plan.get(CONF_PLAN_TYPE) != PLAN_LIVE:
            fields[vol.Optional("limit_kwh")] = _number(0, 100000, unit="kWh")
            fields[vol.Optional("after_rate")] = _number(
                -1000, 100000, unit=self._price_unit()
            )
        if not extra or self._kept:
            fields[vol.Optional("remove", default=False)] = YES
        if len(self._drafts) <= 1:
            fields[vol.Optional("another", default=False)] = YES
        shown = {
            **draft,
            "rate": self._shown(draft.get("rate")),
            "limit_kwh": draft.get("limit"),
            "after_rate": self._shown(draft.get("after")),
            "months": [str(m) for m in draft.get("months") or ()],
        }
        return self.async_show_form(
            step_id="plan_window",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields),
                user_input or {k: v for k, v in shown.items() if v is not None},
            ),
            errors=errors,
            description_placeholders={
                "periods": self._periods(),
                "remaining": str(max(0, len(self._drafts) - 1)),
            },
        )

    def _check_limit(
        self, answers: Mapping[str, Any], draft: Mapping[str, Any]
    ) -> tuple[str, str] | None:
        """What is wrong with the daily limit of a price period: box and error."""
        limit, after = answers.get("limit_kwh"), answers.get("after_rate")
        if limit is None:
            return None if after is None else ("limit_kwh", "limit_needed")
        if not (isfinite(limit) and 0 < limit <= MOST_LIMIT_KWH):
            return "limit_kwh", "limit_range"
        if answers["direction"] == "export":
            return "limit_kwh", "limit_buying"
        if after is not None and (
            problem := self._check_rate(
                after, draft.get("after"), box=f"after {len(self._drafts)}"
            )
        ):
            return "after_rate", problem
        return None

    def _limit_kept(self, answers: Mapping[str, Any]) -> dict[str, float]:
        """The daily limit as saved; nothing without a limit."""
        if answers.get("limit_kwh") is None:
            return {}
        kept = {"limit": float(answers["limit_kwh"])}
        if answers.get("after_rate") is not None:
            kept["after"] = self._stored(answers["after_rate"])
        return kept

    def _periods(self) -> str:
        """What has been entered so far, as a Markdown list."""
        # 52c per kWh, or 0.52 per kWh: the way the price was typed, with its unit.
        spacing = " " if self._unit == UNIT_WHOLE else ""
        unit = f"{spacing}{self._price_unit()} per kWh"
        if not self._kept:
            return ""
        rows = (
            f"- {w['name']}: {'selling' if w.get('direction') == 'export' else 'buying'}, "
            f"{w['start']} to {w['end']}, "
            f"{self._shown(w['rate']):.10g}{unit}"
            + (f", for the first {w['limit']:g} kWh a day" if "limit" in w else "")
            + (f", then {self._shown(w['after']):.10g}{unit}" if "after" in w else "")
            for w in self._kept
        )
        return "\n".join(["So far:", *rows]) + "\n\n"

    def _applicable_periods(
        self, periods: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Enforce the choice on both the initial drafts and the final edits."""
        if self._no_export_credit:
            return [w for w in periods if w.get("direction") != "export"]
        return periods

    async def _finish_windows(self) -> Any:
        self._kept = self._applicable_periods(self._kept)
        if self._no_export_credit:
            self.plan.pop(CONF_LIVE_EXPORT, None)
        self.plan[CONF_WINDOWS] = self._kept
        if self._kept:
            self.plan[CONF_PLAN_TYPE] = PLAN_TOU
        elif self.plan.get(CONF_PLAN_TYPE) == PLAN_TOU:
            self.plan[CONF_PLAN_TYPE] = PLAN_FLAT
        self.plan = {k: v for k, v in self.plan.items() if v is not None}
        self.plan.pop(CONF_LIVE_IMPORT, None)
        return await self._plan_done()

    # ------------------------------------------- v2 Y2: find my plan (Australia)

    _retailers: dict[str, str] | None = None  # name to address, fetched once
    _retailer = ""  # the chosen retailer's address
    _plans_found: dict[str, str]  # plan id to label
    _notes: tuple[str, ...] = ()  # what the published plan could not carry over
    _lookup_problem = ""

    def _lookup_error(self) -> dict[str, str]:
        """The error for the plan step after a failed lookup, shown once."""
        problem, self._lookup_problem = self._lookup_problem, ""
        return {"base": problem} if problem else {}

    async def _by_hand(self, err: plan_lookup.PlanLookupError) -> Any:
        """Back to the plan step with one plain error. Nothing is changed."""
        plan_lookup.log_failure(err)
        self._lookup_problem = "lookup_failed"
        return await self.async_step_plan()

    def _notes_text(self) -> str:
        if not self._notes:
            return ""
        return "\n".join(["Check these:", *(f"- {n}" for n in self._notes)]) + "\n\n"

    async def async_step_plan_find(self, user_input: Input = None) -> Any:
        """Pick the retailer and type the postcode. The postcode stays here."""
        # The published plans leave out these two places, so nothing is fetched.
        # Home Assistant keeps a zone's old name, and Eucla is Western Australia too.
        if self.hass.config.time_zone in (PERTH, "Australia/West", "Australia/Eucla"):
            return await self.async_step_plan_synergy()
        if self.hass.config.time_zone in (DARWIN, "Australia/North"):
            self._lookup_problem = "not_published"
            return await self.async_step_plan()
        session = async_get_clientsession(self.hass)
        if not self._retailers:
            try:
                self._retailers = await plan_lookup.retailers(session)
            except plan_lookup.PlanLookupError as err:
                return await self._by_hand(err)
        errors: dict[str, str] = {}
        if user_input is not None:
            postcode = str(user_input.get("postcode") or "").strip()
            base = self._retailers.get(user_input.get("retailer") or "")
            if len(postcode) != 4 or not postcode.isdigit():
                errors["postcode"] = "postcode_needed"
            elif base is not None:
                try:
                    pages = await plan_lookup.plan_pages(session, base)
                except plan_lookup.PlanLookupError as err:
                    return await self._by_hand(err)
                found = plans_for(pages, postcode)  # filtered here, never sent
                if found:
                    self._retailer = base
                    self._plans_found = {p.plan_id: _plan_label(p) for p in found}
                    return await self.async_step_plan_pick()
                errors["base"] = "no_plans"
        schema = vol.Schema(
            {
                vol.Required("retailer"): _labelled({n: n for n in self._retailers}),
                vol.Required("postcode"): TEXT,
            }
        )
        return self.async_show_form(
            step_id="plan_find",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_plan_pick(self, user_input: Input = None) -> Any:
        """Pick one plan. Its prices fill the normal form, to check and save."""
        errors: dict[str, str] = {}
        problem = ""
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            try:
                detail = await plan_lookup.plan_detail(
                    session, self._retailer, user_input["plan"]
                )
            except plan_lookup.PlanLookupError as err:
                return await self._by_hand(err)
            try:
                parsed = to_plan(detail, on=dt_util.now().date())
            except ValueError as err:
                errors["base"] = "plan_unreadable"
                problem = f"{err}\n\n"
            else:
                self.plan = {**parsed.options, CONF_PRICE_UNIT: self._unit}
                self._notes = parsed.notes
                return await self.async_step_plan_rates()
        return self.async_show_form(
            step_id="plan_pick",
            data_schema=vol.Schema(
                {vol.Required("plan"): _labelled(self._plans_found)}
            ),
            errors=errors,
            description_placeholders={"problem": problem},
        )

    async def async_step_plan_synergy(self, user_input: Input = None) -> Any:
        """Western Australia: the ready-made Synergy plans, or prices by hand."""
        if user_input is not None:
            if user_input["plan"] == BACK_TO_PLANS:
                return await self.async_step_plan()
            return await self.async_step_plan(
                {"template": user_input["plan"], CONF_PRICE_UNIT: self._unit}
            )
        here = [key for key, t in TEMPLATES.items() if t.checked and t.zone == PERTH]
        return self.async_show_form(
            step_id="plan_synergy",
            data_schema=vol.Schema(
                {
                    vol.Required("plan"): _choice(
                        [*here, "own", BACK_TO_PLANS], "plan_synergy", as_list=True
                    )
                }
            ),
            description_placeholders={"costs": self._synergy_costs()},
        )

    def _synergy_costs(self) -> str:
        """What each Synergy plan would have cost on the use HECS has recorded."""
        # No comparison runs for a home in Eucla, so nothing is said about one.
        if self.hass.config.time_zone == "Australia/Eucla":
            return ""
        entry: ConfigEntry | None = None
        if isinstance(self, OptionsFlow):
            entry = self.config_entry
        elif isinstance(self, ConfigSubentryFlow):
            entry = self._get_entry()
        hub = getattr(entry, "runtime_data", None)
        data = getattr(hub, "data", None)
        # The figures of the Cheapest power plan sensor, which are cheapest first.
        found = _plan_costs(hub, data) if hub and data else {}
        days = found.get("days_compared")
        if not hub or not days:
            return (
                "HECS compares these plans by itself. After one full day of recorded "
                "use, the **Cheapest power plan** sensor and the **Costs** tab show "
                "which one would have been cheapest for you."
            )
        own = hub.tariff.name
        shown = {own, *(t.name for t in TEMPLATES.values() if t.zone == PERTH)}
        rows = []
        for name, cost in found["last_30_days"].items():
            if name not in shown:
                continue
            known = isinstance(cost, (int, float))
            # Adding 0.0 takes the minus sign off a cost that rounded to zero.
            price = f"{cost + 0.0:.2f} {self.hass.config.currency}" if known else ""
            now = " (your plan now)" if name == own else ""
            rows.append(f"- {name}: {price or 'cost not known'}{now}")
        span = "1 full day" if days == 1 else f"{days} full days"
        return "\n".join(
            [
                "**What each plan would have cost you, cheapest first**",
                "",
                *rows,
                "",
                f"This is an estimate from at least {span} of your own use in the "
                "last 30 days, with the feed-in price of your plan now. It is not a "
                "promise of your next bill. A small gap can turn around next month.",
            ]
        )


def _plan_label(plan: Listed) -> str:
    """A plan's name, its kind and the network it is sold on."""
    extra = [CDR_KIND_WORDS.get(plan.kind, ""), ", ".join(plan.distributors)]
    shown = ", ".join(e for e in extra if e)
    return f"{plan.name} ({shown})" if shown else plan.name


# ---------------------------------------------------------------- house wizard


class HouseSteps(PlanSteps):
    """Every question about the house. `queue` holds the steps still to come."""

    _demand = True  # v2 X2

    options: dict[str, Any]
    queue: list[str]
    found: dict[str, Any]
    prefs: dict[str, Any]

    async def _finish(self) -> Any:
        raise NotImplementedError

    async def _next(self) -> Any:
        if not self.queue:
            return await self._finish()
        step = self.queue.pop(0)
        return await getattr(self, f"async_step_{step}")()

    def _keep(self, keys: Mapping[Any, Any], data: Mapping[str, Any]) -> None:
        """Save the answers of one form. Emptied fields are forgotten."""
        for key in keys:
            self.options.pop(str(key), None)
        self.options.update(_clean(data))

    def _form(
        self,
        step: str,
        schema: Any,
        user_input: Input,
        errors: dict[str, str],
        **placeholders: str,
    ) -> Any:
        shown = {**self.found, **self.options} if user_input is None else user_input
        return self.async_show_form(
            step_id=step,
            data_schema=_grouped(
                step, self.add_suggested_values_to_schema(schema, shown), errors
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    def _needs_number(self, data: Mapping[str, Any], *keys: str) -> dict[str, str]:
        """Errors for chosen meters that do not read as a number right now."""
        return {
            key: "no_reading"
            for key in keys
            for entity_id in data.get(key) or ()
            if not self._could_be_number(entity_id)
        }

    def _could_be_number(self, entity_id: str) -> bool:
        """A number, or a sleeping sensor: many solar meters go quiet at night."""
        state = self.hass.states.get(entity_id)
        if state is None:
            return False
        if state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return True
        return readings.number(self.hass, entity_id) is not None

    async def _look(self) -> None:
        """Find answers in what the owner already told Home Assistant."""
        self.prefs = await detect.energy_preferences(self.hass)
        self.found = detect.from_energy(self.hass, self.prefs)

    # ------------------------------------------- connecting to an inverter

    _scan: asyncio.Task[list[Found]] | None = None
    _seen: tuple[Found, ...] = ()
    _todo: tuple[Found, ...] = ()

    async def async_step_connect(self, user_input: Input = None) -> Any:
        """Let HECS talk to the inverter itself, or use what is already there."""
        saved = self.options.get(CONF_LINKS) or ()
        return self.async_show_menu(
            step_id="connect",
            menu_options=[
                "scan",
                "address",
                *(["disconnect"] if saved else []),
                "connect_done",
            ],
            description_placeholders={
                "connected": "\n".join(
                    f"- **{s['model']}** ({s['host']}): "
                    + ("read and control" if s["modes"] else "read only")
                    + (f". {note}" if (note := s.get("note")) else "")
                    for s in saved
                )
                or "- Nothing yet",
                "others": detect.other_ways(self.hass),
            },
        )

    async def async_step_connect_done(self, user_input: Input = None) -> Any:
        """On to the next question."""
        self._after_connect()
        return await self._next()

    def _after_connect(self) -> None:
        """Change the questions to come to fit what was found."""

    async def async_step_scan(self, user_input: Input = None) -> Any:
        """Look for inverters on the home network."""
        if self._scan is None:
            networks = await home_networks(self.hass)
            self._scan = self.hass.async_create_task(
                scan(networks, self.async_update_progress), "hecs scan"
            )
        if not self._scan.done():
            return self.async_show_progress(
                step_id="scan", progress_action="scan", progress_task=self._scan
            )
        task, self._scan = self._scan, None
        try:
            found = task.result()
        except (LinkError, OSError) as err:
            _LOGGER.warning("Looking for inverters failed: %s", err)
            found = []
        saved = self.options.get(CONF_LINKS) or ()
        self._seen = tuple(
            f
            for f in found
            if not any(same_place(f.config.as_dict(), other) for other in saved)
        )
        return self.async_show_progress_done(
            next_step_id="devices" if self._seen else "nothing"
        )

    @callback
    def async_remove(self) -> None:
        """Stop looking when the window is closed."""
        if self._scan is not None:
            self._scan.cancel()

    async def async_step_nothing(self, user_input: Input = None) -> Any:
        """The scan found no inverter."""
        return self.async_show_menu(
            step_id="nothing", menu_options=["scan", "address", "connect"]
        )

    async def async_step_devices(self, user_input: Input = None) -> Any:
        """Choose which of the inverters that were found to use."""
        names = {
            str(i): f"{f.model} ({f.config.host})" for i, f in enumerate(self._seen)
        }
        # A scan that ends at once hands over the menu choice, not an answer.
        if user_input is not None and "devices" in user_input:
            self._todo = tuple(self._seen[int(i)] for i in user_input["devices"])
            return await self._connect_next()
        return self.async_show_form(
            step_id="devices",
            data_schema=vol.Schema(
                {
                    vol.Required("devices", default=list(names)): _labelled(
                        names, multiple=True
                    )
                }
            ),
        )

    async def _connect_next(self) -> Any:
        """Connect to the chosen inverters one by one."""
        while self._todo:
            if self._todo[0].needs_login:
                return await self.async_step_login()
            error = await self._connect(self._todo[0])
            if error:
                return await self.async_step_login(error=error)
            self._todo = self._todo[1:]
        return await self.async_step_connect()

    async def _connect(self, found: Found) -> str:
        """Take a reading and remember the inverter. Returns an error key or ''."""
        try:
            reading = await try_out(found.config)
        except LinkAuthError:
            return "wrong_login"
        except (LinkError, TimeoutError, OSError) as err:
            _LOGGER.warning("%s did not answer: %s", found.model, err)
            return "no_answer"
        new = to_option(found, reading)
        saved = self.options.get(CONF_LINKS) or ()
        self.options[CONF_LINKS] = [
            *(s for s in saved if not same_place(s, new)),
            new,
        ]
        return ""

    async def async_step_login(
        self, user_input: Input = None, *, error: str = ""
    ) -> Any:
        """The name and password of one inverter."""
        found = self._todo[0]
        errors = {"base": error} if error else {}
        if user_input is not None:
            if user_input.get("skip"):
                self._todo = self._todo[1:]
                return await self._connect_next()
            config = replace(
                found.config,
                user=user_input.get(CONF_USER, "").strip(),
                password=user_input.get(CONF_PASSWORD, ""),
            )
            result = await self._probe(config)
            problem = result if isinstance(result, str) else await self._connect(result)
            if not problem:
                self._todo = self._todo[1:]
                return await self._connect_next()
            errors["base"] = problem
        driver = DRIVERS.get(found.config.driver)
        return self.async_show_form(
            step_id="login",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_USER): sel.TextSelector(),
                        vol.Optional(CONF_PASSWORD): PASSWORD,
                        vol.Optional("skip", default=False): YES,
                    }
                ),
                {CONF_USER: (user_input or {}).get(CONF_USER, found.config.user)},
            ),
            errors=errors,
            description_placeholders={
                "model": found.model,
                "host": found.config.host,
                "hint": driver.hint if driver else "",
            },
        )

    async def _probe(self, config: LinkConfig) -> Found | str:
        """What is at this address, or an error key."""
        try:
            async with asyncio.timeout(PROBE_WITHIN_S):
                return await probe(config)
        except LinkAuthError:
            return "wrong_login"
        except (LinkError, TimeoutError, OSError, ValueError) as err:
            _LOGGER.warning("No inverter at %s: %s", config.host, err)
            return "no_answer"

    async def async_step_address(self, user_input: Input = None) -> Any:
        """Connect to an inverter the owner knows the address of."""
        errors: dict[str, str] = {}
        if user_input is not None:
            result = await self._probe(
                LinkConfig(
                    driver=user_input[CONF_DRIVER],
                    host=user_input[CONF_HOST].strip(),
                    port=int(user_input.get(CONF_PORT) or 0),
                    unit=int(user_input.get(CONF_UNIT) or 0),
                    user=user_input.get(CONF_USER, "").strip(),
                    password=user_input.get(CONF_PASSWORD, ""),
                )
            )
            if isinstance(result, Found):
                self._todo = (result,)
                return await self._connect_next()
            errors["base"] = result
        brands = {AUTO: "Work it out for me"} | {
            d.key: d.name for d in DRIVERS.values()
        }
        return self.async_show_form(
            step_id="address",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_DRIVER, default=AUTO): _labelled(brands),
                        vol.Required(CONF_HOST): sel.TextSelector(),
                        vol.Optional(CONF_PORT): _number(1, 65535, 1),
                        vol.Optional(CONF_UNIT): _number(1, 247, 1),
                        vol.Optional(CONF_USER): sel.TextSelector(),
                        vol.Optional(CONF_PASSWORD): PASSWORD,
                    }
                ),
                {k: v for k, v in (user_input or {}).items() if k != CONF_PASSWORD},
            ),
            errors=errors,
        )

    async def async_step_disconnect(self, user_input: Input = None) -> Any:
        """Forget a direct connection."""
        saved = self.options.get(CONF_LINKS) or []
        if user_input is not None:
            gone = user_input.get("devices") or ()
            self.options[CONF_LINKS] = [
                s for i, s in enumerate(saved) if str(i) not in gone
            ]
            if self.options.get(CONF_INVERTER) == DIRECT and not controllable(
                self.options
            ):
                self.options[CONF_INVERTER] = NONE
            return await self.async_step_connect()
        names = {str(i): f"{s['model']} ({s['host']})" for i, s in enumerate(saved)}
        return self.async_show_form(
            step_id="disconnect",
            data_schema=vol.Schema(
                {vol.Optional("devices"): _labelled(names, multiple=True)}
            ),
        )

    async def async_step_extras(self, user_input: Input = None) -> Any:
        """Things worth installing first."""
        if user_input is not None:
            await self._look()
            return await self._next()
        text = detect.checklist(
            self.hass, solar=bool(self.options.get(CONF_HAS_SOLAR)), prefs=self.prefs
        )
        return self.async_show_form(
            step_id="extras",
            data_schema=vol.Schema({}),
            description_placeholders={"checklist": text},
        )

    async def async_step_grid(self, user_input: Input = None) -> Any:
        """Where to read the grid meter."""
        errors: dict[str, str] = {}
        schema = vol.Schema(
            {
                vol.Required(CONF_GRID_LAYOUT, default=LAYOUT_NET): _choice(
                    [LAYOUT_NET, LAYOUT_SPLIT], "layout", as_list=True
                ),
                vol.Optional(CONF_GRID_POWER): _power(),
                vol.Optional(CONF_GRID_IMPORT): _power(),
                vol.Optional(CONF_GRID_EXPORT): _power(),
                vol.Optional(CONF_NO_EXPORT, default=False): sel.BooleanSelector(),
                vol.Optional(CONF_LOAD_POWER): _power(),
                vol.Optional(CONF_GRID_BOUGHT): _counter(),
                vol.Optional(CONF_GRID_SOLD): _counter(),
            }
        )
        if user_input is not None:
            split = user_input[CONF_GRID_LAYOUT] == LAYOUT_SPLIT
            needed = CONF_GRID_IMPORT if split else CONF_GRID_POWER
            if not user_input.get(needed) and "grid" not in covered(self.options):
                errors[needed] = "meter_needed"
            # With solar or a battery, export that no sensor measures is unknown.
            if (
                split
                and user_input.get(CONF_GRID_IMPORT)
                and not user_input.get(CONF_GRID_EXPORT)
                and not user_input.get(CONF_NO_EXPORT)
                and makes_power(self.options)
            ):
                errors[CONF_GRID_EXPORT] = "meter_needed"
            errors |= self._needs_number(
                user_input,
                CONF_GRID_POWER,
                CONF_GRID_IMPORT,
                CONF_GRID_EXPORT,
                CONF_LOAD_POWER,
                CONF_GRID_BOUGHT,
                CONF_GRID_SOLD,
            )
            if not errors:
                if not makes_power(self.options):
                    # Solar or a battery may come later, and then HECS has to ask.
                    user_input = {**user_input, CONF_NO_EXPORT: False}
                self._keep(schema.schema, user_input)
                return await self._next()
        return self._form("grid", schema, user_input, errors)

    async def async_step_solar(self, user_input: Input = None) -> Any:
        """Where to read the panels."""
        errors: dict[str, str] = {}
        schema = vol.Schema(
            {
                vol.Optional(CONF_SOLAR_POWER): _power(),
                vol.Optional(CONF_SOLAR_STRINGS): _power(),
                vol.Optional(CONF_SOLAR_LIMIT): _number(0.5, 500, unit="kW"),
            }
        )
        if user_input is not None:
            errors = self._needs_number(
                user_input, CONF_SOLAR_POWER, CONF_SOLAR_STRINGS
            )
            if not (user_input.get(CONF_SOLAR_POWER) or "pv" in covered(self.options)):
                errors[CONF_SOLAR_POWER] = "meter_needed"
            if not errors:
                self._keep(schema.schema, user_input)
                return await self._next()
        return self._form("solar", schema, user_input, errors)

    async def async_step_battery(self, user_input: Input = None) -> Any:
        """Where to read the battery, and how big it is."""
        errors: dict[str, str] = {}
        direct = {"soc", "battery"} <= covered(self.options) and not any(
            self.options.get(key)
            for key in (
                CONF_BATTERY_SOC,
                CONF_BATTERY_POWER,
                CONF_BATTERY_CHARGE,
                CONF_BATTERY_DISCHARGE,
            )
        )
        meters: dict[Any, Any] = {
            vol.Required(CONF_BATTERY_SOC): _soc(),
            vol.Required(CONF_BATTERY_LAYOUT, default=LAYOUT_NET): _choice(
                [LAYOUT_NET, LAYOUT_SPLIT], "layout", as_list=True
            ),
            vol.Optional(CONF_BATTERY_POWER): _power(),
            vol.Optional(CONF_BATTERY_CHARGE): _power(),
            vol.Optional(CONF_BATTERY_DISCHARGE): _power(),
        }
        schema = vol.Schema(
            {
                **({} if direct else meters),
                # Not Required: Home Assistant would fill in the smallest number.
                vol.Optional(CONF_CAPACITY): _number(0.5, 1000, unit="kWh"),
                vol.Optional(CONF_MAX_CHARGE): _number(0.1, 500, unit="kW"),
                vol.Optional(CONF_MAX_DISCHARGE): _number(0.1, 500, unit="kW"),
                vol.Required(CONF_MIN_SOC, default=10): _number(0, 95, 1, "%"),
                vol.Required(CONF_ROUND_TRIP, default=90): _number(50, 100, 1, "%"),
                vol.Required(CONF_WEAR, default=0): _number(0, 100),
            }
        )
        if user_input is not None:
            needed: tuple[str, ...] = (CONF_BATTERY_POWER,)
            if user_input.get(CONF_BATTERY_LAYOUT) == LAYOUT_SPLIT:
                needed = (CONF_BATTERY_CHARGE, CONF_BATTERY_DISCHARGE)
            sizes = (CONF_CAPACITY, CONF_MAX_CHARGE, CONF_MAX_DISCHARGE)
            for key in sizes if direct else (*needed, *sizes):
                if not user_input.get(key):
                    errors[key] = "meter_needed"
            errors |= self._needs_number(
                user_input,
                CONF_BATTERY_POWER,
                CONF_BATTERY_CHARGE,
                CONF_BATTERY_DISCHARGE,
            )
            if not errors:
                # Typed in cents or pence; stored like every other price.
                data = {**user_input, CONF_WEAR: user_input[CONF_WEAR] / 100}
                self._keep(schema.schema, data)
                return await self._next()
        if user_input is None:
            sizes_read = limits(self.options)
            # The sizes of only some batteries are not the size of all of them.
            if any(
                not saved.get("capacity")
                and (saved.get("modes") or "soc" in saved["reads"])
                for saved in inverters(self.options)
            ):
                sizes_read.pop(CONF_CAPACITY, None)
            shown = {**self.found, **sizes_read, **self.options}
            shown[CONF_WEAR] = round(float(shown.get(CONF_WEAR) or 0) * 100, 4)
            return self._form("battery", schema, shown, errors)
        return self._form("battery", schema, user_input, errors)

    async def async_step_check(self, user_input: Input = None) -> Any:
        """Show the live readings, so a wrong sign is caught before it matters."""
        net_grid = (
            bool(self.options.get(CONF_GRID_POWER))
            and self.options.get(CONF_GRID_LAYOUT) == LAYOUT_NET
        )
        net_battery = (
            bool(self.options.get(CONF_HAS_BATTERY))
            and bool(self.options.get(CONF_BATTERY_POWER))
            and self.options.get(CONF_BATTERY_LAYOUT) == LAYOUT_NET
        )
        flips = [
            key
            for key, wanted in (
                (CONF_GRID_FLIP, net_grid),
                (CONF_BATTERY_FLIP, net_battery),
            )
            if wanted
        ]
        if user_input is not None:
            changed = False
            for key in flips:
                value = bool(user_input.get(key))
                changed = changed or value != bool(self.options.get(key))
                self.options[key] = value
            if not changed:
                return await self._next()
        else:
            for key in flips:
                self.options.setdefault(key, bool(self.found.get(key, False)))
        return self.async_show_form(
            step_id="check",
            data_schema=vol.Schema(
                {vol.Optional(k, default=self.options[k]): YES for k in flips}
            ),
            description_placeholders={
                "readings": self._readings(await self._link_reading())
            },
        )

    async def _link_reading(self) -> Reading | None:
        """One reading of the direct connections."""
        links = Links(self.options)
        try:
            return await links.async_read()
        finally:
            await links.async_close()

    def _readings(self, link: Reading | None) -> str:
        """The house right now in words, as a Markdown list."""
        m = read_meters(self.hass, self.options, link)
        lines = []
        if m.grid_in is not None and m.grid_out is None:
            lines.append(
                f"- **Grid**: buying {_kw(m.grid_in)}, no sensor for what you sell"
            )
        elif m.grid_in is None or m.grid_out is None:
            lines.append("- **Grid**: no reading right now")
        elif m.grid_in == m.grid_out == 0:
            lines.append("- **Grid**: idle (0 kW)")
        elif m.grid_in and m.grid_out:
            lines.append(
                f"- **Grid**: buying {_kw(m.grid_in)}, selling {_kw(m.grid_out)}"
            )
        elif m.grid_out > m.grid_in:
            lines.append(f"- **Grid**: selling {_kw(m.grid_out)}")
        else:
            lines.append(f"- **Grid**: buying {_kw(m.grid_in)}")
        if self.options.get(CONF_HAS_SOLAR):
            lines.append(
                "- **Solar**: no reading"
                if m.pv is None
                else f"- **Solar**: making {_kw(m.pv)}"
            )
        if self.options.get(CONF_HAS_BATTERY):
            level = "unknown" if m.soc is None else f"{m.soc:.0f}%"
            if m.batt_in is None or m.batt_out is None:
                lines.append(f"- **Battery**: {level}, no power reading right now")
            elif m.batt_in == m.batt_out == 0:
                lines.append(f"- **Battery**: {level}, idle (0 kW)")
            elif m.batt_in and m.batt_out:
                lines.append(
                    f"- **Battery**: {level}, charging at {_kw(m.batt_in)}, discharging at {_kw(m.batt_out)}"
                )
            elif m.batt_out > m.batt_in:
                lines.append(f"- **Battery**: {level}, giving out {_kw(m.batt_out)}")
            else:
                lines.append(f"- **Battery**: {level}, filling at {_kw(m.batt_in)}")
        if m.load is None:
            lines.append("- **House**: no reading")
        else:
            estimated = not m.independent_load and (not link or link.load is None)
            source = "calculated" if estimated else "metered"
            lines.append(f"- **House**: using {_kw(m.load)} ({source})")
        if m.missing:
            lines.append(
                "\n**Check your meters.** Missing or stale readings can prevent control."
            )
        if self._sums_wrong(m):
            lines.append(
                "\n**Check:** these numbers do not add up to a house that uses power. "
                "Check the meter selection and the direction of each power flow."
            )
        return "\n".join(lines)

    @staticmethod
    def _sums_wrong(m: Meters) -> bool:
        if None in (m.pv, m.grid_in, m.grid_out, m.batt_in, m.batt_out):
            return False
        into = (m.pv or 0) + (m.grid_in or 0) + (m.batt_out or 0)
        return into - (m.grid_out or 0) - (m.batt_in or 0) < -0.1

    async def async_step_forecast(self, user_input: Input = None) -> Any:
        """The panels, and which forecasts to trust."""
        errors: dict[str, str] = {}
        entries = await detect.forecast_entries(self.hass)
        names = {e.entry_id: await detect.label(self.hass, e) for e in entries}
        wanted = {**self.found, **self.options}.get(CONF_FORECAST_ENTRIES)
        # A forecast already chosen stays on the page while it is not loaded, or
        # saving the page would drop it without a word.
        for entry_id in wanted or ():
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry_id in names:
                continue
            try:
                names[entry_id] = await detect.label(self.hass, entry)
            except IntegrationNotFound:  # uninstalled, its entry left behind
                names[entry_id] = entry.title
        arrays = [dict(a) for a in self.options.get(CONF_ARRAYS) or ()]
        fields: dict[Any, Any] = {
            vol.Required(CONF_OPEN_METEO, default=True): YES,
        }
        if names:
            fields[vol.Optional(CONF_FORECAST_ENTRIES)] = _labelled(
                names, multiple=True
            )
        fields |= {
            vol.Optional("kwp"): _number(0.1, 500, unit="kWp"),
            vol.Required("tilt", default=22): _number(0, 90, 1, "°"),
            vol.Required(
                "azimuth", default=0 if self.hass.config.latitude < 0 else 180
            ): _number(0, 360, 1, "°"),
            vol.Optional("more_panels", default=len(arrays) > 1): YES,
        }
        if user_input is not None:
            picked = user_input.get(CONF_FORECAST_ENTRIES) or []
            if not user_input[CONF_OPEN_METEO] and not picked:
                errors["base"] = "forecast_needed"
            elif user_input[CONF_OPEN_METEO] and not user_input.get("kwp"):
                errors["kwp"] = "size_needed"
            else:
                self.options[CONF_OPEN_METEO] = user_input[CONF_OPEN_METEO]
                self.options[CONF_FORECAST_ENTRIES] = picked
                first = self._array(user_input, 1)
                # Clearing the first size removes that group, not the later ones.
                head = [first] if first else []
                self.options[CONF_ARRAYS] = [*head, *arrays[1:]]
                if self.options[CONF_ARRAYS] and user_input.get("more_panels"):
                    self._index = len(head)
                    return await self.async_step_panels()
                self.options[CONF_ARRAYS] = head
                return await self._next()
            shown = user_input
        else:
            shown = {
                CONF_OPEN_METEO: self.options.get(CONF_OPEN_METEO, True),
                CONF_FORECAST_ENTRIES: [
                    e for e in (names if wanted is None else wanted) if e in names
                ],
                **(arrays[0] if arrays else {}),
            }
        return self._form("forecast", vol.Schema(fields), shown, errors)

    _index = 1

    @staticmethod
    def _array(data: Mapping[str, Any], number: int) -> dict[str, Any] | None:
        if not data.get("kwp"):
            return None
        return {
            "name": f"Panels {number}",
            **{key: float(data[key]) for key in ARRAY_KEYS},
        }

    async def async_step_panels(self, user_input: Input = None) -> Any:
        """Another group of panels with its own tilt and direction."""
        arrays = self.options[CONF_ARRAYS]
        if user_input is not None:
            array = self._array(user_input, self._index + 1)
            arrays[self._index : self._index + 1] = [array] if array else []
            if array:
                self._index += 1
            # After a cleared group the next one has moved into its place.
            left = array or self._index < len(arrays)
            if user_input.get("more_panels") and left and self._index < MAX_ARRAYS:
                return await self.async_step_panels()
            del arrays[self._index :]
            return await self._next()
        schema = vol.Schema(
            {
                vol.Optional("kwp"): _number(0.1, 500, unit="kWp"),
                vol.Required("tilt", default=22): _number(0, 90, 1, "°"),
                vol.Required("azimuth", default=90): _number(0, 360, 1, "°"),
                vol.Optional("more_panels", default=len(arrays) > self._index + 1): YES,
            }
        )
        shown = arrays[self._index] if self._index < len(arrays) else {}
        return self._form(
            "panels", schema, dict(shown), {}, number=str(self._index + 1)
        )

    async def async_step_inverter(self, user_input: Input = None) -> Any:
        """Who controls the battery."""
        detected = detect.detect_preset(self.hass)
        if user_input is not None:
            choice = user_input[CONF_INVERTER]
            if choice != self.options.get(CONF_INVERTER):
                self.options.pop(CONF_INVERTER_ROLES, None)
            self.options[CONF_INVERTER] = choice
            if choice == CUSTOM:
                return await self.async_step_inverter_actions()
            if choice not in (NONE, DIRECT):
                return await self.async_step_inverter_entities()
            self.options.pop(CONF_INVERTER_ROLES, None)
            return await self._next()
        names = {NONE: "Just watch: do not control my battery"}
        direct = controllable(self.options)
        if direct:
            names[DIRECT] = "The inverter HECS is connected to"
        names |= {p.key: p.name for p in PRESETS.values()}
        default = self.options.get(CONF_INVERTER) or (
            DIRECT if direct else detected or NONE
        )
        return self.async_show_form(
            step_id="inverter",
            data_schema=vol.Schema(
                {vol.Required(CONF_INVERTER, default=default): _labelled(names)}
            ),
            description_placeholders={
                "detected": PRESETS[detected].name if detected else "nothing"
            },
        )

    @staticmethod
    def _role_selector(role: Role, integration: str) -> Any:
        if role.domains == ("device",):
            return sel.DeviceSelector(sel.DeviceSelectorConfig(integration=integration))
        return _entity(*role.domains, multiple=role.multiple)

    async def async_step_inverter_entities(self, user_input: Input = None) -> Any:
        """The entities the chosen preset works with."""
        preset = PRESETS[self.options[CONF_INVERTER]]
        errors: dict[str, str] = {}
        problem = ""
        if user_input is not None:
            roles = _clean(user_input)
            for step in (s for steps in preset.modes.values() for s in steps):
                if not isinstance(step, Step) or not isinstance(step.value, tuple):
                    continue
                for entity_id in cv.ensure_list(roles.get(step.role)):
                    state = self.hass.states.get(entity_id)
                    options = state.attributes.get("options") if state else None
                    if options and match_option(options, step.value) is None:
                        errors[step.role] = "wrong_options"
                        problem = (
                            "\n\nOption names HECS looked for and did not find: "
                            + " / ".join(step.value)
                        )
            if not errors:
                self.options[CONF_INVERTER_ROLES] = roles
                self.options.pop(CONF_INVERTER_ACTIONS, None)
                return await self._next()
        guess = detect.guess_roles(self.hass, preset)
        saved = self.options.get(CONF_INVERTER_ROLES) or {}
        schema = vol.Schema(
            {
                (vol.Optional if role.optional else vol.Required)(
                    role.key
                ): self._role_selector(role, preset.integration)
                for role in preset.roles
            }
        )
        return self.async_show_form(
            step_id="inverter_entities",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or {**guess, **saved}
            ),
            errors=errors,
            description_placeholders={
                "inverter": preset.name,
                "modes": ", ".join(
                    {
                        CHARGE: "fill from the grid",
                        HOLD: "hold",
                        EXPORT: "sell to the grid",
                        SELF_USE: "normal",
                    }[m]
                    for m in preset.modes
                ),
                "wanted": problem,
            },
        )

    async def async_step_inverter_actions(self, user_input: Input = None) -> Any:
        """The owner's own actions for each mode."""
        errors: dict[str, str] = {}
        modes = (SELF_USE, HOLD, CHARGE, EXPORT)
        if user_input is not None:
            actions = _clean(user_input)
            errors = _bad_actions(actions)
            if actions and not actions.get(SELF_USE):
                errors[SELF_USE] = "way_back_needed"
            if not actions:
                errors["base"] = "actions_needed"
            if not errors:
                self.options[CONF_INVERTER_ACTIONS] = actions
                self.options.pop(CONF_INVERTER_ROLES, None)
                return await self._next()
        return self.async_show_form(
            step_id="inverter_actions",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Optional(mode): ACTIONS for mode in modes}),
                user_input or self.options.get(CONF_INVERTER_ACTIONS) or {},
            ),
            errors=errors,
        )

    async def async_step_plan(self, user_input: Input = None) -> Any:
        """Your power plan, starting from what is already known."""
        if user_input is None:
            known: dict[str, Any] = {
                k: self.found[k]
                for k in (CONF_BASE_RATE, CONF_LIVE_IMPORT)
                if k in self.found
            }
            self.plan = {**known, **(self.options.get(CONF_PLAN) or {})}
        return await super().async_step_plan(user_input)

    @override
    async def _plan_done(self) -> Any:
        self.options[CONF_PLAN] = self.plan
        return await self._next()

    async def async_step_house(self, user_input: Input = None) -> Any:
        """The building, the weather and the limits of the connection."""
        schema = vol.Schema(
            {
                vol.Optional(CONF_WEATHER): _entity("weather"),
                vol.Optional(CONF_OUTDOOR): _temperature("weather"),
                vol.Optional(CONF_INDOOR): _temperature("climate", multiple=True),
                vol.Optional(CONF_WORKDAY): _entity("binary_sensor"),
                vol.Optional(CONF_PRESENCE): _entity(
                    "zone", "group", "person", "binary_sensor", "input_boolean"
                ),
                vol.Optional(CONF_STORM): _entity("binary_sensor", "input_boolean"),
                vol.Optional(CONF_ALARMS): _entity(
                    "binary_sensor", "input_boolean", multiple=True
                ),
                vol.Optional(CONF_GRID_SENSOR): _entity(
                    "binary_sensor", "sensor", "switch", "input_boolean"
                ),
                vol.Optional(CONF_GRID_OFF): sel.SelectSelector(
                    sel.SelectSelectorConfig(
                        options=["on", "off"],
                        custom_value=True,
                        translation_key=CONF_GRID_OFF,
                        mode=sel.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_IMPORT_LIMIT): _number(1, 500, unit="kW"),
                vol.Optional(CONF_EXPORT_LIMIT): _number(0, 500, unit="kW"),
                vol.Optional(CONF_EXPORT_LIMIT_ENTITY): _entity(
                    "sensor", "number", device_class="power", units=LIMIT_UNITS
                ),
                vol.Optional(CONF_WATCH_ONLY, default=False): YES,
                vol.Optional(CONF_WARNING_ENTITIES): _entity(
                    "sensor", "binary_sensor", "weather", multiple=True
                ),
                vol.Optional(CONF_GUST_WEATHER): _entity("weather"),
                vol.Optional(CONF_EXPORT_CONTROL): _entity("number", "input_number"),
                vol.Optional(CONF_CURTAIL, default=False): YES,
            }
        )
        first = not isinstance(self, OptionsFlow)
        if not self.options.get(CONF_HAS_SOLAR):
            # Without solar there is no sun forecast page, so the switch is here.
            schema = schema.extend({vol.Required(CONF_OPEN_METEO, default=False): YES})
        if first:  # v2 N: nothing here is needed to start
            schema = schema.extend({vol.Optional(CONF_SKIP, default=False): YES})
        else:
            schema = schema.extend(
                {
                    vol.Required(key, default=self.options.get(key, usual)): _number(
                        0, 23, 1
                    )
                    for key, usual in _ALWAYS_ON_HOURS.items()
                }
            )
        if user_input is not None:
            user_input = _answers("house", user_input)
            if user_input.pop(CONF_SKIP, False):
                # Skipping optional details must never discard Watch only,
                # nor the answer about the forecast, on or off.
                if user_input.get(CONF_WATCH_ONLY):
                    self.options[CONF_WATCH_ONLY] = True
                if CONF_OPEN_METEO in user_input:  # only on the page without solar
                    self.options[CONF_OPEN_METEO] = user_input[CONF_OPEN_METEO]
                return await self._next()
            if error := _grid_error(user_input):
                return self._form("house", schema, user_input, {CONF_GRID_OFF: error})
            if not first:
                start, end = (user_input[key] for key in _ALWAYS_ON_HOURS)
                if start % 1 or end % 1 or end - start < MIN_HOURS:
                    errors = {CONF_ALWAYS_ON_UNTIL: "always_on_hours"}
                    return self._form("house", schema, user_input, errors)
                for key, usual in _ALWAYS_ON_HOURS.items():
                    hour = int(user_input[key])
                    user_input[key] = None if hour == usual else hour
            self._keep(schema.schema, user_input)
            for key in (CONF_WATCH_ONLY, CONF_CURTAIL):
                if not self.options.get(key):
                    self.options.pop(key, None)  # off is the normal case
            return await self._next()
        guess = {
            CONF_WEATHER: detect.first_entity(self.hass, "weather"),
            CONF_WORKDAY: detect.first_entity(self.hass, "binary_sensor", "workday"),
        }
        shown = {**_clean(guess), **self.options} if first else self.options
        return self._form("house", schema, dict(shown), {})

    async def async_step_alerts(self, user_input: Input = None) -> Any:
        """Phone alerts: who to tell, about what, and when not to."""
        first = not isinstance(self, OptionsFlow)
        schema = self._alerts_schema(first)
        if user_input is not None:
            user_input = _answers("alerts", user_input)
            if user_input.get(CONF_SKIP):
                # As a house set up before phone alerts: notes in Home Assistant.
                self.options[CONF_ALERTS] = list(DEFAULT_ALERTS)
                self.options[CONF_QUIET_START] = "21:30"
                self.options[CONF_QUIET_END] = "06:30"
                return await self._next()
            data = {k: v for k, v in user_input.items() if k != CONF_SKIP}
            self._keep(schema.schema, data)
            # Saved even when empty: an empty list means "none", a missing one
            # means "set up before topics existed".
            self.options[CONF_PUSH_TOPICS] = user_input.get(CONF_PUSH_TOPICS) or []
            self.options[CONF_ALERTS] = (
                list(ALERTS) if first else user_input.get(CONF_ALERTS) or []
            )
            for key in (CONF_QUIET_START, CONF_QUIET_END, CONF_REPORT_AT, CONF_PLUG_AT):
                if user_input.get(key):
                    self.options[key] = _hhmm(user_input[key])
            return await self._next()
        return self._form("alerts", schema, self._alerts_shown(first), {})

    # v2 N: phone alerts in the wizard and in Configure.
    def _alerts_schema(self, first: bool) -> Any:
        """The first time: no fine list and a way to skip. Later: everything."""
        fields: dict[Any, Any] = {
            vol.Optional(CONF_NOTIFY): _labelled(
                self._notify_targets(), multiple=True, custom=True
            ),
            vol.Optional(CONF_PUSH_TOPICS): _choice(
                list(TOPICS), "push_topics", multiple=True, as_list=True
            ),
        }
        if not first:
            fields[vol.Optional(CONF_ALERTS)] = _choice(
                [*ALERTS, ALERT_SUN_LOST],  # v2 X2: sun lost is opt-in
                "alerts",
                multiple=True,
                as_list=True,
            )
        fields |= {
            vol.Required(CONF_QUIET_START, default="21:30:00"): TIME,
            vol.Required(CONF_QUIET_END, default="06:30:00"): TIME,
            vol.Required(CONF_REPORT_AT, default=DEFAULT_REPORT_AT): TIME,
        }
        if not first:
            fields[vol.Required(CONF_PLUG_AT, default=DEFAULT_PLUG_AT)] = TIME
        if first:
            fields[vol.Optional(CONF_SKIP, default=False)] = YES
        return vol.Schema(fields)

    def _alerts_shown(self, first: bool) -> dict[str, Any]:
        """What the form starts with. An older house sees what it hears today."""
        if first:
            phones = [t for t in self._notify_targets() if _is_phone(t)]
            shown: dict[str, Any] = {
                CONF_PUSH_TOPICS: list(DEFAULT_TOPICS),
                CONF_REPORT_AT: DEFAULT_REPORT_AT,
            }
            if len(phones) == 1:
                shown[CONF_NOTIFY] = phones
            return {**shown, **self.options}
        chosen = CONF_PUSH_TOPICS in self.options
        return {
            CONF_ALERTS: DEFAULT_ALERTS,
            CONF_PUSH_TOPICS: list(DEFAULT_TOPICS if chosen else LEGACY_TOPICS),
            CONF_REPORT_AT: DEFAULT_REPORT_AT if chosen else "21:00",
            CONF_PLUG_AT: DEFAULT_PLUG_AT,
            **self.options,
        }

    _ai_selected: str
    _ai_tested: bool

    async def async_step_ai(self, user_input: Input = None) -> Any:
        """Offer an optional comparison without selecting a provider for anyone."""
        tasks = self._data_tasks()
        current = self.options.get(CONF_AI_TASK)
        default = "keep" if current else "skip"
        choices = (
            {"keep": f"Keep current settings ({current})", "off": "Turn off AI"}
            if current
            else {"skip": _AI_SKIP}
        )
        choices.update(tasks)
        choices.update({key: f"Set up {name}" for key, (name, _) in _AI_GUIDES.items()})
        choices["refresh"] = "Check again for AI tasks"
        errors: dict[str, str] = {}
        choice = default
        if user_input is not None:
            choice = user_input["ai_choice"]
            test = user_input.get("ai_test", False)
            if choice in (default, "off"):
                if choice == "off":
                    for key in _AI_KEYS:
                        self.options.pop(key, None)
                self.options[CONF_AI_SEEN] = True
                return await self._next()
            if choice in _AI_GUIDES:
                self._ai_guide = choice
                return await self.async_step_ai_guide()
            if choice in tasks:
                if not test or await second_opinion.async_test_ai_task(
                    self.hass, choice
                ):
                    self._ai_selected = choice
                    self._ai_tested = test
                    return await self.async_step_ai_settings()
                errors["ai_test"] = "ai_test_failed"
            elif choice != "refresh":
                errors["ai_choice"] = "ai_unavailable"
        fields: dict[Any, Any] = {
            vol.Required("ai_choice", default=default): _labelled(choices)
        }
        if tasks:
            fields[vol.Optional("ai_test", default=False)] = YES
        # Failed tests never retry or commit changes on the next submit.
        shown = {"ai_choice": choice} if errors and choice in tasks else {}
        hub = (
            getattr(self.config_entry, "runtime_data", None)
            if isinstance(self, OptionsFlow)
            else None
        )
        comparison = getattr(hub, "comparison", None)
        return self._form(
            "ai",
            vol.Schema(fields),
            shown,
            errors,
            count=str(len(tasks)),
            task_url=f"{_AI_HELP}ai_task/",
            comparison=_ai_comparison(comparison.status() if comparison else {}),
        )

    _ai_guide: str

    async def async_step_ai_guide(self, user_input: Input = None) -> Any:
        """Guide setup outside HECS, then refresh tasks without making a request."""
        if user_input is not None:
            if user_input["ai_return"] == "skip":
                self.options[CONF_AI_SEEN] = True
                return await self._next()
            return await self.async_step_ai()
        provider, prepare = _AI_GUIDES[self._ai_guide]
        skip = "Keep current settings" if self.options.get(CONF_AI_TASK) else _AI_SKIP
        fields = {
            vol.Required("ai_return", default="refresh"): _labelled(
                {
                    "refresh": "Return and check for AI tasks",
                    "skip": skip,
                }
            )
        }
        return self._form(
            "ai_guide",
            vol.Schema(fields),
            {},
            {},
            provider=provider,
            prepare=prepare,
            provider_url=f"{_AI_HELP}{self._ai_guide}/",
        )

    async def async_step_ai_settings(self, user_input: Input = None) -> Any:
        """Obtain consent for the selected task and each optional data source."""
        task = self._ai_selected
        previous = self.options if self.options.get(CONF_AI_TASK) == task else {}
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _answers("ai_settings", user_input)
            if data.pop("ai_back", False):
                return await self.async_step_ai()
            if task not in self._data_tasks():
                errors["base"] = "ai_unavailable"
            if not data.pop("ai_consent", False):
                errors["ai_consent"] = "ai_consent"
            calendar = data.get(CONF_AI_CALENDAR)
            if calendar and (
                not calendar.startswith("calendar.")
                or not self.hass.states.get(calendar)
            ):
                errors[CONF_AI_CALENDAR] = "ai_bad_calendar"
            errors.update(_ai_cost_errors(data))
            if not errors:
                data[CONF_AI_MONTHLY_CALLS] = int(data[CONF_AI_MONTHLY_CALLS])
                for key in _AI_KEYS:
                    self.options.pop(key, None)
                self.options.update(_clean(data))
                self.options[CONF_AI_TASK] = task
                self.options[CONF_AI_SEEN] = True
                return await self._next()
            previous = data
        currency = self.hass.config.currency
        schema = vol.Schema(
            {
                vol.Optional("ai_consent", default=False): YES,
                vol.Optional(CONF_AI_VOTE, default=False): YES,
                vol.Optional(CONF_AI_REVIEW, default=False): YES,
                vol.Optional(CONF_AI_CALENDAR): _entity("calendar"),
                vol.Required(CONF_AI_MONTHLY_CALLS, default=31): _number(0, 100, 1),
                vol.Optional(CONF_AI_FREE, default=False): YES,
                vol.Required(CONF_AI_CALL_COST, default=0): _number(
                    0, 1_000_000, unit=currency
                ),
                vol.Required(CONF_AI_BUDGET, default=0): _number(
                    0, 1_000_000, unit=currency
                ),
                vol.Optional("ai_back", default=False): YES,
            }
        )
        return self._form(
            "ai_settings",
            schema,
            dict(previous),
            errors,
            task=task,
            check="Connection test passed. " if self._ai_tested else "",
        )

    def _notify_targets(self) -> dict[str, str]:
        """Every notify action and entity, phones first, and any saved before."""
        skip = {"send_message", "persistent_notification", "notify"}
        names = sorted(self.hass.services.async_services_for_domain("notify"))
        targets = {
            f"notify.{name}": _target_label(name)
            for name in sorted(names, key=lambda n: not n.startswith("mobile_app_"))
            if name not in skip
        } | {
            state.entity_id: state.name
            for state in self.hass.states.async_all("notify")
        }
        targets |= {
            t: t for t in self.options.get(CONF_NOTIFY) or () if t not in targets
        }
        return targets


def _is_phone(target: str) -> bool:
    """The Home Assistant phone app."""
    return target.startswith("notify.mobile_app_")


def _target_label(name: str) -> str:
    """A notify action in words. The phone app's actions say which phone."""
    if name.startswith("mobile_app_"):
        phone = name.removeprefix("mobile_app_").replace("_", " ")
        return f"Phone: {phone}"
    return name.replace("_", " ").capitalize()


def _bad_actions(actions: Mapping[str, Any]) -> dict[str, str]:
    """Errors for action lists that Home Assistant would refuse to run."""
    errors = {}
    for key, sequence in actions.items():
        try:
            cv.SCRIPT_SCHEMA(sequence)
        except vol.Invalid:
            errors[key] = "bad_actions"
    return errors


def _add_parts(options: dict[str, Any]) -> set[str]:
    """Tick solar and battery when a connected inverter has them. Returns the new."""
    reads = covered(options)
    new = {
        key
        for key, quantity in ((CONF_HAS_SOLAR, "pv"), (CONF_HAS_BATTERY, "soc"))
        if quantity in reads and not options.get(key)
    }
    options.update(dict.fromkeys(new, True))
    return new


def _steps_for(options: Mapping[str, Any], *, first: bool = False) -> list[str]:
    """Every question that fits what the house has.

    The first time, skip the meters that a direct connection already reads.
    """
    solar, battery = options.get(CONF_HAS_SOLAR), options.get(CONF_HAS_BATTERY)
    known = covered(options) if first else set()
    return [
        *(["grid"] if "grid" not in known else []),
        *(["solar"] if solar and "pv" not in known else []),
        *(["battery"] if battery else []),
        "check",
        *(["forecast"] if solar else []),
        *(["inverter"] if battery else []),
        "plan",
        "house",
        "alerts",
        "ai",
    ]


class HecsConfigFlow(HouseSteps, ConfigFlow, domain=DOMAIN):
    """First-time set-up."""

    VERSION = 1

    def __init__(self) -> None:
        """Start with a blank sheet."""
        self.options = {}
        self.queue = []
        self.found = {}
        self.prefs = {}
        self.plan = {}

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> HecsOptionsFlow:
        """The settings menu."""
        return HecsOptionsFlow()

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Things there can be several of."""
        return {
            SUB_CAR: CarFlow,
            SUB_LOAD: LoadFlow,
            SUB_APPLIANCE: ApplianceFlow,
            SUB_PLAN: PlanFlow,
        }

    async def async_step_user(self, user_input: Input = None) -> ConfigFlowResult:
        """What the house has."""
        if user_input is not None:
            self.options.update(user_input)
            solar_or_battery = any(user_input.values())
            self.queue = ["connect"] if solar_or_battery else self._questions()
            return cast("ConfigFlowResult", await self._next())
        await self._look()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(key, default=bool(self.found.get(key, True))): YES
                    for key in (CONF_HAS_SOLAR, CONF_HAS_BATTERY)
                }
            ),
        )

    @override
    def async_show_form(self, **form: Any) -> ConfigFlowResult:
        """Label the button Next until the last page."""
        if form["step_id"] not in ("ai", "ai_settings"):
            form["last_step"] = False
        return super().async_show_form(**form)

    def _questions(self) -> list[str]:
        return ["extras", *_steps_for(self.options, first=True)]

    @override
    def _after_connect(self) -> None:
        _add_parts(self.options)
        self.queue = self._questions()

    @override
    async def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(title="HECS", data={}, options=self.options)


class HecsOptionsFlow(HouseSteps, OptionsFlow):
    """Change any answer later, one section at a time."""

    def __init__(self) -> None:
        """Nothing is loaded until the menu opens."""
        self.options = {}
        self.queue = []
        self.found = {}
        self.prefs = {}
        self.plan = {}

    async def async_step_init(self, user_input: Input = None) -> ConfigFlowResult:
        """The menu."""
        self._original_options = self.config_entry.options
        self.options = {**self._original_options}
        menu = [s for s in _steps_for(self.options) if s != "check"]
        menu.insert(menu.index("grid") + 1, "phase_monitoring")
        if self.options.get(CONF_HAS_SOLAR) or self.options.get(CONF_HAS_BATTERY):
            menu.insert(menu.index("plan") + 1, "payback")
        if len(self._takers()) > 1:
            menu.insert(menu.index("plan"), "order")
        return cast(
            "ConfigFlowResult",
            self.async_show_menu(
                step_id="init", menu_options=["parts", "connect", *menu]
            ),
        )

    async def async_step_phase_monitoring(
        self, user_input: Input = None
    ) -> ConfigFlowResult:
        """Grid currents to watch, and the limit per phase when turned on."""
        selectors: dict[Any, Any] = {
            vol.Optional(f"phase_{role}_{n}"): _entity("sensor", units=units)
            for role, units in detect.PHASE_UNITS.items()
            for n in PHASE_LINES
        }
        selectors[vol.Optional(PHASE_LIMIT)] = _number(1, 1000, unit="A")
        selectors[vol.Optional(CONF_PHASE_CONTROL)] = sel.BooleanSelector()
        selectors[vol.Optional(CONF_PHASE_MARGIN)] = _number(0, 100, unit="A")
        errors: dict[str, str] = {}
        if user_input is None:
            # Never repopulate channels deliberately omitted from a saved setup.
            if not self.options.keys() & selectors.keys():
                self.found = detect.guess_phases(self.hass, self.options)
        else:
            user_input = _answers("phase_monitoring", user_input)
            data = _clean(user_input)
            seen: set[str] = set()
            for n in PHASE_LINES:
                current = f"phase_current_{n}"
                for role in detect.PHASE_UNITS:
                    key = f"phase_{role}_{n}"
                    if not (entity_id := data.get(key)):
                        continue
                    if current not in data:
                        errors[current] = "phase_needs_current"
                    if entity_id in seen:
                        errors[key] = "phase_duplicate"
                    elif not detect.phase_readable(self.hass, entity_id, role):
                        errors[key] = "phase_reading"
                    seen.add(entity_id)
            if PHASE_LIMIT in data:
                limit = float(data[PHASE_LIMIT])
                if not seen or not isfinite(limit) or not 1 <= limit <= 1000:
                    errors[PHASE_LIMIT] = "phase_limit"
                data[PHASE_LIMIT] = limit
            if data.get(CONF_PHASE_CONTROL):
                margin = float(data.get(CONF_PHASE_MARGIN, PHASE_MARGIN_A))
                if data.get(PHASE_LIMIT, 0) <= margin:
                    errors[CONF_PHASE_CONTROL] = "phase_control"
            else:
                data.pop(CONF_PHASE_CONTROL, None)  # off is the same as not set
            if not errors:
                self._keep(selectors, data)
                return await self._finish()
        return cast(
            "ConfigFlowResult",
            self._form("phase_monitoring", vol.Schema(selectors), user_input, errors),
        )

    def _takers(self) -> dict[str, str]:
        """Everything that can take spare sun, by key, in the order of today."""
        parts = self.config_entry.subentries.values()
        cars = {p.subentry_id: p.title for p in parts if p.subentry_type == SUB_CAR}
        loads = {p.subentry_id: p.title for p in parts if p.subentry_type == SUB_LOAD}
        order = ev.spare_order(
            self.options.get(CONF_SPARE_ORDER),
            list(cars),
            list(loads),
            battery=bool(self.options.get(CONF_HAS_BATTERY)),
        )
        names = {ev.BATTERY: "Home battery", **cars, **loads}
        return {key: names[key] for key in order}

    async def async_step_order(self, user_input: Input = None) -> ConfigFlowResult:
        """Who gets the spare sun first, and how the home battery hands it over."""
        takers = self._takers()
        places = [f"order_{n}" for n in range(1, min(len(takers), MAX_PLACES) + 1)]
        battery = ev.BATTERY in takers
        errors: dict[str, str] = {}
        if user_input is not None:
            picked = [user_input[place] for place in places]
            if len(set(picked)) < len(picked):
                errors["base"] = "order_twice"
            low = float(user_input.get(CONF_SHARE_FROM, ev.SHARE_FROM))
            high = float(user_input.get(CONF_SHARE_FULL, ev.SHARE_FULL))
            if high < low:
                errors[CONF_SHARE_FULL] = "share_backwards"
            if not errors:
                # What is usual is not saved, so a missing key means 'the usual'.
                # A list left as it was shown stays the usual one too, or a change
                # to a level alone would pin the cars in the order of today.
                saved = self.options.get(CONF_SPARE_ORDER)
                usual = user_input[USUAL_ORDER] or (
                    not saved and picked == list(takers)[: len(places)]
                )
                # More than fit on the page: the rest stay where they were shown.
                picked += [key for key in takers if key not in picked]
                kept = {
                    CONF_SPARE_ORDER: None if usual else picked,
                    CONF_SHARE_FROM: None if low == ev.SHARE_FROM else low,
                    CONF_SHARE_FULL: None if high == ev.SHARE_FULL else high,
                    CONF_SHARE_EARLY: None
                    if user_input.get(CONF_SHARE_EARLY, True)
                    else False,
                }
                self._keep(kept, kept)
                return await self._finish()
        choice = sel.SelectSelector(
            sel.SelectSelectorConfig(
                options=[
                    sel.SelectOptionDict(value=key, label=name)
                    for key, name in takers.items()
                ],
                translation_key="spare_order",
                mode=sel.SelectSelectorMode.DROPDOWN,
            )
        )
        fields: dict[Any, Any] = {
            vol.Required(place, default=key): choice
            for place, key in zip(places, takers, strict=False)
        }
        if battery:
            options = self.options
            fields |= {
                vol.Required(
                    CONF_SHARE_FROM, default=options.get(CONF_SHARE_FROM, ev.SHARE_FROM)
                ): _number(0, 100, 1, PERCENTAGE),
                vol.Required(
                    CONF_SHARE_FULL, default=options.get(CONF_SHARE_FULL, ev.SHARE_FULL)
                ): _number(0, 100, 1, PERCENTAGE),
                vol.Required(
                    CONF_SHARE_EARLY, default=options.get(CONF_SHARE_EARLY, True)
                ): YES,
            }
        fields[vol.Required(USUAL_ORDER, default=False)] = YES
        return cast(
            "ConfigFlowResult",
            self.async_show_form(
                step_id="order",
                data_schema=self.add_suggested_values_to_schema(
                    vol.Schema(fields), user_input or {}
                ),
                errors=errors,
            ),
        )

    async def async_step_payback(self, user_input: Input = None) -> ConfigFlowResult:
        """What solar and battery cost, to see how far they have paid off."""
        solar = bool(self.options.get(CONF_HAS_SOLAR))
        battery = bool(self.options.get(CONF_HAS_BATTERY))
        money = _number(0, 1e12, unit=self.hass.config.currency)
        day = sel.DateSelector()
        fields: dict[Any, Any] = {}
        for has, keys in (
            (solar, (payback.SOLAR_COST, payback.SOLAR_SINCE, payback.SOLAR_SAVED)),
            (
                battery,
                (payback.BATTERY_COST, payback.BATTERY_SINCE, payback.BATTERY_SAVED),
            ),
        ):
            if has:
                cost, since, saved = keys
                fields[vol.Optional(cost)] = money
                fields[vol.Optional(since)] = day
                fields[vol.Optional(saved)] = money
        if solar and battery:
            fields[vol.Optional(payback.BOTH_COST)] = money
        schema = vol.Schema(fields)
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _payback_errors(user_input, dt_util.now().date().isoformat())
            if not errors:
                self._keep(schema.schema, user_input)
                return await self._finish()
        return cast(
            "ConfigFlowResult",
            self.async_show_form(
                step_id="payback",
                data_schema=self.add_suggested_values_to_schema(
                    schema, self.options if user_input is None else user_input
                ),
                errors=errors,
            ),
        )

    async def async_step_parts(self, user_input: Input = None) -> ConfigFlowResult:
        """Solar or a battery added since the first set-up."""
        keys = (CONF_HAS_SOLAR, CONF_HAS_BATTERY)
        if user_input is not None:
            new = {k for k in keys if user_input[k] and not self.options.get(k)}
            self.options.update(user_input)
            self._ask_about(new)
            if new:
                self._ask_to_sell()
            return cast("ConfigFlowResult", await self._next())
        schema = vol.Schema(
            {vol.Required(k, default=bool(self.options.get(k))): YES for k in keys}
        )
        return cast(
            "ConfigFlowResult",
            self.async_show_form(step_id="parts", data_schema=schema),
        )

    def _ask_about(self, new: set[str]) -> None:
        if CONF_HAS_SOLAR in new:
            self.queue += ["solar", "forecast"]
        if CONF_HAS_BATTERY in new:
            self.queue += ["battery", "check", "inverter"]

    @override
    def _after_connect(self) -> None:
        """Questions about new parts, or only who controls the battery."""
        new = _add_parts(self.options)
        self._ask_about(new)
        if not new and controllable(self.options):
            self.queue = ["inverter"]
        if missing := self._lost_meters():
            # The check page then shows what the chosen sensors read.
            rest = [s for s in self.queue if s not in (*missing, "check")]
            self.queue = [*missing, "check", *rest]
        if new:
            self._ask_to_sell()

    def _ask_to_sell(self) -> None:
        """Solar or a battery can sell, so the second grid meter is now needed."""
        saved = self.options.get
        if (
            saved(CONF_GRID_LAYOUT) == LAYOUT_SPLIT
            and saved(CONF_GRID_IMPORT)
            and not saved(CONF_GRID_EXPORT)
            and not saved(CONF_NO_EXPORT)
        ):
            # The grid page clears the queue when no check follows it.
            if "check" not in self.queue:
                self.queue.insert(1, "check")
            self.queue.insert(0, "grid")

    def _lost_meters(self) -> list[str]:
        """Meter pages for readings that a forgotten connection took with it."""
        lost = covered(self._original_options) - covered(self.options)
        saved = self.options.get
        grid = saved(CONF_GRID_POWER) or saved(CONF_GRID_IMPORT)
        battery = saved(CONF_BATTERY_SOC) and (
            saved(CONF_BATTERY_POWER) or saved(CONF_BATTERY_CHARGE)
        )
        needed = {
            "grid": "grid" in lost and not grid,
            "solar": saved(CONF_HAS_SOLAR)
            and "pv" in lost
            and not saved(CONF_SOLAR_POWER),
            "battery": saved(CONF_HAS_BATTERY)
            and lost & {"soc", "battery"}
            and not battery,
        }
        return [step for step, wanted in needed.items() if wanted]

    @override
    async def _link_reading(self) -> Reading | None:
        """Most inverters talk to one program at a time, so ask HECS if it runs."""
        hub = getattr(self.config_entry, "runtime_data", None)
        if hub and hub.links.saved == inverters(self.options):
            return cast("Reading | None", hub.links.reading)
        return await super()._link_reading()

    @override
    async def async_step_grid(self, user_input: Input = None) -> Any:
        """The grid meter, then look at the readings again."""
        if user_input is None and "check" not in self.queue:
            self.queue = ["check"]
        return await super().async_step_grid(user_input)

    @override
    async def async_step_battery(self, user_input: Input = None) -> Any:
        """The battery, then look at the readings again."""
        if user_input is None and "check" not in self.queue:
            # Pages already waiting, such as who controls it, still come after.
            self.queue.insert(0, "check")
        return await super().async_step_battery(user_input)

    @override
    async def _finish(self) -> ConfigFlowResult:
        if self.config_entry.options != self._original_options:
            return cast("ConfigFlowResult", self.async_abort(reason="options_changed"))
        return cast("ConfigFlowResult", self.async_create_entry(data=self.options))


# ------------------------------------------------- cars, loads, appliances, plans


class _Part(ConfigSubentryFlow):
    """Shared by the small forms."""

    data: dict[str, Any]

    def __init__(self) -> None:
        self.data = {}

    def _save(self, data: dict[str, Any], title: str) -> SubentryFlowResult:
        if self.source == "reconfigure":
            return self.async_update_and_abort(
                self._get_entry(),
                self._get_reconfigure_subentry(),
                title=title,
                data=data,
            )
        return self.async_create_entry(title=title, data=data)

    def _load(self) -> None:
        self.data = dict(self._get_reconfigure_subentry().data)

    def _shared(self, mine: Mapping[str, Any]) -> set[str]:
        """The fields of this car or load that switch what another one switches."""
        me = (
            self._get_reconfigure_subentry().subentry_id
            if self.source == "reconfigure"
            else ""
        )
        others: dict[str, Mapping[str, Any]] = {}
        for sub in self._get_entry().subentries.values():
            if sub.subentry_type == SUB_CAR:
                others[sub.subentry_id] = sub.data
            elif sub.subentry_type == SUB_LOAD:
                # A load's one switch counts the same way as a car's charger switch.
                others[sub.subentry_id] = {CONF_SWITCH: sub.data.get(CONF_ENTITY)}
        return car_mapping_conflicts({**others, me: mine}).get(me, set())


class CarFlow(_Part):
    """Add or change a car."""

    async def async_step_user(self, user_input: Input = None) -> SubentryFlowResult:
        """A name, and the device to look for entities on."""
        if user_input is not None:
            devices = user_input.get(CONF_DEVICE) or []
            self.data = {
                **detect.guess_car(self.hass, devices),
                CONF_NAME: user_input[CONF_NAME],
            }
            return await self.async_step_charger()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME): TEXT,
                    vol.Optional(CONF_DEVICE): sel.DeviceSelector(
                        sel.DeviceSelectorConfig(multiple=True)
                    ),
                }
            ),
        )

    async def async_step_reconfigure(
        self, user_input: Input = None
    ) -> SubentryFlowResult:
        """Change an existing car."""
        self._load()
        return await self.async_step_charger()

    async def async_step_charger(self, user_input: Input = None) -> SubentryFlowResult:
        """How to read, start, stop and slow the charger."""
        errors: dict[str, str] = {}
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TEXT,
                vol.Required(CONF_CAR_KWH, default=60): _number(5, 300, unit="kWh"),
                vol.Optional(CONF_PLUGGED): _entity(
                    "binary_sensor", "sensor", "input_boolean"
                ),
                vol.Optional(CONF_SWITCH): _entity("switch", "input_boolean"),
                vol.Optional(CONF_CURRENT): _entity("number", "input_number"),
                vol.Required(CONF_MIN_AMPS, default=6): _number(1, 32, 1, "A"),
                vol.Required(CONF_MAX_AMPS, default=32): _number(1, 80, 1, "A"),
                vol.Required(CONF_PHASES, default="1"): _choice(["1", "3"], "phases"),
                vol.Required(SUPPLY_PHASE, default="unknown"): _choice(
                    ["unknown", "1", "2", "3"], SUPPLY_PHASE
                ),
                vol.Required(CONF_VOLTS, default=230): _number(100, 260, 1, "V"),
                vol.Optional(CONF_POWER): _power(multiple=False),
                vol.Optional(CONF_SOC): _soc(),
                vol.Optional(CONF_TRACKER): _entity("device_tracker", "binary_sensor"),
                vol.Optional(CONF_WAKE): _entity("button", "input_button"),
                vol.Optional(CONF_START): ACTIONS,
                vol.Optional(CONF_STOP): ACTIONS,
                vol.Optional(CONF_FROM_BATTERY, default=False): sel.BooleanSelector(),
                vol.Optional(CONF_GRID_SOC, default=100): _number(20, 100, 5, "%"),
                vol.Optional(CONF_SUN_SHARE, default=100): _number(25, 100, 5, "%"),
                vol.Optional(CONF_LEARN_READY, default=False): sel.BooleanSelector(),
                vol.Optional(CONF_LIMIT_ENTITY): _entity("number", "input_number"),
                vol.Optional(CONF_TIMER_START): _entity("time", "input_datetime"),
                vol.Optional(CONF_TIMER_END): _entity("time", "input_datetime"),
            }
        )
        if user_input is not None:
            user_input = _answers("charger", user_input)
            data = _clean(user_input)
            errors = _bad_actions(
                {k: data[k] for k in (CONF_START, CONF_STOP) if k in data}
            )
            if data.get(SUPPLY_PHASE, "unknown") == "unknown":
                data.pop(SUPPLY_PHASE, None)
            elif data[CONF_PHASES] != "1":
                errors[SUPPLY_PHASE] = "single_phase_only"
            else:
                data[SUPPLY_PHASE] = int(data[SUPPLY_PHASE])
            if data[CONF_MIN_AMPS] > data[CONF_MAX_AMPS]:
                errors[CONF_MIN_AMPS] = "min_above_max"
            if bool(data.get(CONF_START)) != bool(data.get(CONF_STOP)):
                errors[CONF_STOP] = "both_actions"
            if not (data.get(CONF_PLUGGED) or data.get(CONF_POWER)):
                errors[CONF_PLUGGED] = "plug_needed"
            tracker = data.get(CONF_TRACKER)
            if tracker and (
                not tracker.startswith(("device_tracker.", "binary_sensor."))
                or tracker == data.get(CONF_PLUGGED)
            ):
                errors[CONF_TRACKER] = "vehicle_location"
            if bool(data.get(CONF_TIMER_START)) != bool(data.get(CONF_TIMER_END)):
                errors[CONF_TIMER_END] = "both_timers"
            controls = any(
                data.get(k)
                for k in (CONF_SWITCH, CONF_START, CONF_LIMIT_ENTITY, CONF_TIMER_START)
            )
            if controls and not errors:
                if not tracker:
                    errors[CONF_TRACKER] = "vehicle_location"
                if not data.get(CONF_PLUGGED):
                    errors[CONF_PLUGGED] = "vehicle_plug"
            if not errors:
                errors.update(
                    dict.fromkeys(sorted(self._shared(data)), "vehicle_mapping")
                )
            if not errors:
                data[CONF_PHASES] = int(data[CONF_PHASES])
                return self._save(data, data[CONF_NAME])
        shown = dict(self.data)
        for key in (CONF_PHASES, SUPPLY_PHASE):
            if key in shown:
                shown[key] = str(shown[key])
        return self.async_show_form(
            step_id="charger",
            data_schema=_grouped(
                "charger",
                self.add_suggested_values_to_schema(schema, user_input or shown),
                errors,
            ),
            errors=errors,
        )


LOAD_DEFAULTS: dict[str, dict[str, Any]] = {
    KIND_POOL: {CONF_KW: 1.0, CONF_DAILY_MINUTES: 240, CONF_MIN_ON: 30},
    KIND_HOT_WATER: {CONF_KW: 3.0, CONF_DAILY_MINUTES: 120, CONF_MIN_ON: 15},
    KIND_AC: {CONF_KW: 2.0, CONF_MIN_ON: 20, CONF_MIN_OFF: 10},
}


class LoadFlow(_Part):
    """Add or change something that can run when there is spare sun."""

    pending: dict[str, Any]  # the air conditioner's answers, before its fan speed

    async def async_step_user(self, user_input: Input = None) -> SubentryFlowResult:
        """What it is."""
        if user_input is not None:
            self.data = {**LOAD_DEFAULTS.get(user_input[CONF_KIND], {}), **user_input}
            return await self.async_step_details()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NAME): TEXT,
                    vol.Required(CONF_KIND, default=KIND_POOL): _choice(
                        list(KINDS), "kind", as_list=True
                    ),
                }
            ),
        )

    async def async_step_reconfigure(
        self, user_input: Input = None
    ) -> SubentryFlowResult:
        """Change an existing load."""
        self._load()
        return await self.async_step_details()

    def _degrees(self, celsius: float) -> float:
        unit = self.hass.config.units.temperature_unit
        return round(TemperatureConverter.convert(celsius, "°C", unit), 1)

    async def async_step_details(self, user_input: Input = None) -> SubentryFlowResult:
        """How to switch it and when it may run. Air-con has its own form."""
        kind = self.data[CONF_KIND]
        if kind == KIND_AC:
            return await self.async_step_aircon(user_input)
        extra: dict[Any, Any] = {}
        if kind == KIND_HOT_WATER:
            unit = self.hass.config.units.temperature_unit
            extra[vol.Optional(CONF_BOOST, default=0)] = _number(0, 15, 1, unit)
        if kind == KIND_POOL:
            extra[vol.Optional(CONF_WATER_TEMP)] = _entity(
                "sensor", device_class="temperature"
            )
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TEXT,
                vol.Optional(CONF_ENTITY): _entity(
                    "switch", "input_boolean", "light", "water_heater", "fan"
                ),
                vol.Required(CONF_KW, default=1): _number(0.05, 50, unit="kW"),
                vol.Optional(CONF_POWER): _power(multiple=False),
                vol.Required(CONF_DAILY_MINUTES, default=0): _number(0, 1440, 1, "min"),
                vol.Required(CONF_FROM, default="00:00:00"): TIME,
                vol.Required(CONF_TO, default="00:00:00"): TIME,
                vol.Required(CONF_MIN_ON, default=15): _number(1, 480, 1, "min"),
                vol.Required(CONF_MIN_OFF, default=10): _number(1, 480, 1, "min"),
                vol.Optional(CONF_DONE): _entity("binary_sensor", "input_boolean"),
                **extra,
            }
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _answers("details", user_input)
            if not (user_input.get(CONF_ENTITY) or user_input.get(CONF_POWER)):
                errors["base"] = "switch_or_meter"
            elif _boost_without_thermostat(user_input):
                errors[CONF_BOOST] = "boost_needs_thermostat"
            elif self._shared({CONF_SWITCH: user_input.get(CONF_ENTITY)}):
                errors[CONF_ENTITY] = "switch_in_use"
            else:
                return self._save_load(user_input)
        return self.async_show_form(
            step_id="details",
            data_schema=_grouped(
                "details",
                self.add_suggested_values_to_schema(schema, user_input or self.data),
                errors,
            ),
            errors=errors,
        )

    async def async_step_aircon(self, user_input: Input = None) -> SubentryFlowResult:
        """Comfort limits for pre-cooling and pre-heating."""
        errors: dict[str, str] = {}
        unit = self.hass.config.units.temperature_unit
        ends = (32, 110) if unit == UnitOfTemperature.FAHRENHEIT else (5, 40)
        degrees = _number(*ends, 0.5, unit)
        comfort = {
            CONF_COOL_TO: 22.0,
            CONF_TOO_HOT: 26.0,
            CONF_HEAT_TO: 21.0,
            CONF_TOO_COLD: 18.0,
        }
        schema = vol.Schema(
            {
                vol.Required(CONF_NAME): TEXT,
                vol.Optional(CONF_ENTITY): _entity("climate", "switch"),
                vol.Required(CONF_KW, default=2): _number(0.05, 50, unit="kW"),
                vol.Optional(CONF_POWER): _power(multiple=False),
                **{vol.Required(key): degrees for key in comfort},
                vol.Optional(CONF_HOME_TEMP): degrees,
                vol.Required(CONF_FROM, default="00:00:00"): TIME,
                vol.Required(CONF_TO, default="00:00:00"): TIME,
                vol.Required(CONF_MIN_ON, default=20): _number(1, 480, 1, "min"),
                vol.Required(CONF_MIN_OFF, default=10): _number(1, 480, 1, "min"),
                vol.Optional(CONF_EMPTY_SUN, default=False): sel.BooleanSelector(),
                vol.Optional(CONF_BOOST, default=0): _number(0, 15, 1, unit),
            }
        )
        if user_input is not None:
            user_input = _answers("aircon", user_input)
            # Neither target may pass the limit that starts the other one, or one
            # room can be too hot and too cold at once.
            cold, hot = user_input[CONF_TOO_COLD], user_input[CONF_TOO_HOT]
            low = cold < user_input[CONF_HEAT_TO] <= hot
            high = cold <= user_input[CONF_COOL_TO] < hot
            home = user_input.get(CONF_HOME_TEMP)
            if not low or not high:
                errors["base"] = "comfort_order"
            elif home is not None and not cold <= home < hot:
                errors[CONF_HOME_TEMP] = "home_temp_range"
            elif not (user_input.get(CONF_ENTITY) or user_input.get(CONF_POWER)):
                errors["base"] = "switch_or_meter"
            elif _boost_without_thermostat(user_input):
                errors[CONF_BOOST] = "boost_needs_thermostat"
            elif self._shared({CONF_SWITCH: user_input.get(CONF_ENTITY)}):
                errors[CONF_ENTITY] = "switch_in_use"
            else:
                data = dict(user_input)
                for key in (*comfort, CONF_HOME_TEMP):
                    if data.get(key) is None:
                        continue
                    data[key] = round(
                        TemperatureConverter.convert(data[key], unit, "°C"), 2
                    )
                if self._fan_modes(data.get(CONF_ENTITY)):
                    self.pending = data
                    return await self.async_step_aircon_fan()
                # A unit that cannot be read now keeps the speed already chosen.
                if data.get(CONF_ENTITY) == self.data.get(CONF_ENTITY):
                    data[CONF_START_FAN] = self.data.get(CONF_START_FAN)
                return self._save_load(data)
        shown = {**self.data}
        for key, value in comfort.items():
            shown[key] = self._degrees(float(shown.get(key, value)))
        if shown.get(CONF_HOME_TEMP) is not None:
            shown[CONF_HOME_TEMP] = self._degrees(float(shown[CONF_HOME_TEMP]))
        return self.async_show_form(
            step_id="aircon",
            data_schema=_grouped(
                "aircon",
                self.add_suggested_values_to_schema(schema, user_input or shown),
                errors,
            ),
            errors=errors,
        )

    def _fan_modes(self, entity_id: str | None) -> list[str]:
        """The fan speeds a climate entity offers to be set."""
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or not str(entity_id).startswith("climate."):
            return []
        features = state.attributes.get("supported_features") or 0
        if not features & ClimateEntityFeature.FAN_MODE:
            return []
        return [str(mode) for mode in state.attributes.get("fan_modes") or ()]

    async def async_step_aircon_fan(
        self, user_input: Input = None
    ) -> SubentryFlowResult:
        """The fan speed to ask for while people are home."""
        if user_input is not None:
            return self._save_load({**self.pending, **user_input})
        modes = self._fan_modes(self.pending.get(CONF_ENTITY))
        saved = self.data.get(CONF_START_FAN)
        return self.async_show_form(
            step_id="aircon_fan",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_START_FAN): sel.SelectSelector(
                            sel.SelectSelectorConfig(options=modes)
                        )
                    }
                ),
                {CONF_START_FAN: saved} if saved in modes else {},
            ),
        )

    def _save_load(self, user_input: Mapping[str, Any]) -> SubentryFlowResult:
        data = _clean(user_input)
        data[CONF_KIND] = self.data[CONF_KIND]
        for key in (CONF_FROM, CONF_TO):
            data[key] = _hhmm(data[key])
        return self._save(data, data[CONF_NAME])


class ApplianceFlow(_Part):
    """Add or change an appliance whose running cost you want to know."""

    async def async_step_user(self, user_input: Input = None) -> SubentryFlowResult:
        """A name and a power sensor."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entity_id = user_input[CONF_POWER]
            state = self.hass.states.get(entity_id)
            # As on the meter pages, a sensor that is offline or asleep is fine.
            asleep = state is not None and state.state in (
                STATE_UNKNOWN,
                STATE_UNAVAILABLE,
            )
            if not asleep and readings.power(self.hass, [entity_id]) is None:
                errors[CONF_POWER] = "no_reading"
            else:
                return self._save(dict(user_input), user_input[CONF_NAME])
        return self.async_show_form(
            step_id="user" if self.source != "reconfigure" else "reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_NAME): TEXT,
                        vol.Required(CONF_POWER): _power(multiple=False),
                    }
                ),
                user_input or self.data,
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: Input = None
    ) -> SubentryFlowResult:
        """Change an existing appliance."""
        self._load()
        return await self.async_step_user(user_input)


class PlanFlow(PlanSteps, _Part):
    """Add or change a plan to compare yours with."""

    def __init__(self) -> None:
        """Start without a plan."""
        super().__init__()
        self.plan = {}

    async def async_step_user(self, user_input: Input = None) -> SubentryFlowResult:
        """Straight to the plan questions."""
        return cast("SubentryFlowResult", await self.async_step_plan())

    async def async_step_reconfigure(
        self, user_input: Input = None
    ) -> SubentryFlowResult:
        """Change an existing plan."""
        self.plan = dict(self._get_reconfigure_subentry().data)
        return cast("SubentryFlowResult", await self.async_step_plan())

    @override
    def _step_fields(self) -> dict[Any, Any]:
        return {}

    @override
    async def _plan_done(self) -> SubentryFlowResult:
        return self._save(self.plan, self.plan.get(CONF_PLAN_NAME) or "Plan")
