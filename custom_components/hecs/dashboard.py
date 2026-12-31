# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Build the interactive and standard dashboards from the same entity registry."""

from __future__ import annotations

import logging
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, Any

from homeassistant.components import frontend
from homeassistant.components.http.server import StaticPathConfig
from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.util.hass_dict import HassKey

from .const import (
    CONF_BATTERY_SOC,
    CONF_ENTITY,
    CONF_INDOOR,
    CONF_PLUGGED,
    CONF_POWER,
    CONF_SOC,
    DOMAIN,
    KIND_AC,
    KIND_HOT_WATER,
    KIND_POOL,
)

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

_LOGGER = logging.getLogger(__name__)

type Card = dict[str, Any]
VISUAL: HassKey[bool] = HassKey("hecs_visual")
APP_PATH: HassKey[str] = HassKey("hecs_app_path")
CARD_PATH = "/hecs-assets/overview.js"
POWER_FLOW_PATH = "/hecs-assets/power-flow.js"


ASSETS = (
    CARD_PATH,
    POWER_FLOW_PATH,
    "/hecs-assets/home.js",
    "/hecs-assets/navigation.js",
)


async def async_resources(hass: HomeAssistant, version: str | None) -> None:
    """Register versioned dashboard modules for clients that cached the HA shell."""
    lovelace = hass.data.get("lovelace")
    if getattr(lovelace, "resource_mode", None) != "storage":
        return
    resources = getattr(lovelace, "resources", None)
    if resources is None:
        return
    # Load through HA, without editing YAML, other integrations or foreign URLs.
    try:
        await resources.async_get_info()
        for path in ASSETS:
            known = [
                row
                for row in resources.async_items()
                if row.get("type") == "module"
                and row.get("url", "").partition("?")[0] == path
                and row.get("url", "").partition("?")[2].startswith("v=")
                and "&" not in row["url"]
            ]
            if not version:
                for row in known:
                    await resources.async_delete_item(row["id"])
                continue
            url = f"{path}?v={version}"
            if not known:
                await resources.async_create_item({"res_type": "module", "url": url})
            elif known[0]["url"] != url:
                await resources.async_update_item(known[0]["id"], {"url": url})
            for duplicate in known[1:]:
                await resources.async_delete_item(duplicate["id"])
    except (HomeAssistantError, OSError, ValueError):
        _LOGGER.warning(
            "Could not sync HECS dashboard resources. Refresh the Home Assistant frontend.",
            exc_info=True,
        )


async def async_install(hass: HomeAssistant) -> None:
    """Register the local modules if the HA frontend is installed. No remote resources."""
    if "frontend" not in hass.config.components or hass.data.get(VISUAL):
        return
    version = (await async_get_integration(hass, DOMAIN)).version
    paths = ASSETS
    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(url, str(Path(__file__).with_name(Path(url).name)), False)
            for url in paths
        ]
    )
    for url in paths:
        frontend.add_extra_js_url(hass, f"{url}?v={version}")
    hass.data[VISUAL] = True
    await async_resources(hass, str(version))


# The whole width of a section
FULL = {"grid_options": {"columns": "full"}}

FLOW_KEYS = (
    "flow_solar_house",
    "flow_solar_battery",
    "flow_solar_grid",
    "flow_battery_house",
    "flow_battery_grid",
    "flow_grid_house",
    "flow_grid_battery",
)


# Less than this much power is noise, and a tile for it says nothing.
FLOW_NOISE_KW = 0.05

# Shown only when they say something. A time that never comes, or a measure not
# learned yet, is "unknown", and a tile that says only that tells nobody anything.
ONLY_WHEN_KNOWN = (
    "runs_low_at",
    "backup_time",
    "next_price_change",
    "cheapest_plan",
    "round_trip",
    "cost_gap",
    "year_comparison",
    "review",
    "second_opinion",
    "solar_error",
    "load_error",
    "price_forecast_error",
    "house_holds",
    "plan_score",
    "missed_saving",
    "last_run_cost",
    "last_run_energy",
    "trial_ends",
    "always_on",
    "top_saving",
    "test_run_saving",
    "replay_saving",
    "charge_slowdown",
    "stored_value",
    "demand_peak",
    "demand_cost",
    "solar_caution",
    "last_charge",
)

# Shown only while they are on. A quiet "off" takes room and says nothing.
ONLY_WHEN_ON = ("stepped_aside", "storm_watch", "selling_stopped")

# Shown only when there is some: no sun lost is the usual, good news.
ONLY_WHEN_SOME = ("sun_lost_today",)

# Buttons and rows that only make sense while another entity is in one state.
# Each is (key, state) and all must hold. An entity the house lacks adds nothing.
ONLY_WHILE: dict[str, tuple[tuple[str, str], ...]] = {
    "take_back": (("stepped_aside", "on"),),
    "stop_test": (("control_test", "running"),),
}

# Starting a test or a trial can send inverter orders, even with Control off.
# Require a known stage and an idle test rather than treating missing as safe.
START_TEST = ["not_run", "passed", "failed", "unclear"]

# Shown only while another entity has a value: a trial can only end while it runs.
KNOWN_WHILE = {"end_trial": "trial_ends"}

# Sentences and labels that clip in the half-width tiles on phones.
WIDE = (
    "protect_peak",
    "demand_peak",
    "demand_cost",
    "next_price_change",
    "battery_action",
    "storm_reserve",
    "battery_goal_by",
    "test_control",
    "try_control",
    "charge_battery",
    "charge_now",
    "charge_for",
    "grid_limit",
    "morning_solar",
    "evening_solar",
    "car_mode",
    "load_mode",
    "back_to_auto",
    "trust",
    "cheap_power",
    "solar_tomorrow",
    "runs_low_at",
    "cheapest_plan",
    "stored_value",
    "grid_charging",
    "battery_export",
    "control_test",
    "load_error",
    "capacity",
    "missed_saving",
    "cost_gap",
    "car_status",
    "load_status",
    "comfort_advice",
    "review",
    "goal_status",
    "top_saving",
    "battery_spare",
    "saved_today",
    "saved_month",
    "test_run_saving",
    "replay_saving",
)


# Shorter names on the card, so a slider or a long value does not cut them off on
# a 320 px screen. The card's headings already say whose reserve and advice it is.
def _card_name(key: str) -> str | None:
    """The short name on the card, if this row has one."""
    if key == "reserve":
        return "Reserve"
    if key == "battery_spare":
        return "12 h battery surplus"
    if key == "backup_time":
        return "Backup estimate"
    if key == "battery_goal_by":
        return "Goal by"
    if key == "storm_reserve":
        return "Storm reserve"
    if key.endswith("_car_target"):
        return "Charge up to"
    if key.endswith("_ready_by"):
        return "Ready by"
    if key.endswith("_load_status"):
        return "Status"
    if key.endswith("comfort_advice"):
        return "Advice"
    return None


def _known(entity_id: str) -> list[Card]:
    """A condition: the entity has a value."""
    return [
        {
            "condition": "state",
            "entity": entity_id,
            "state_not": ["unknown", "unavailable", ""],
        }
    ]


def _conditions(key: str, ids: dict[str, str]) -> list[Card]:
    """When a tile or a row is shown. Empty means always. Flows are not here."""
    entity_id = ids[key]
    found: list[Card] = []
    if key.endswith(ONLY_WHEN_KNOWN):
        found += _known(entity_id)
    elif key.endswith(ONLY_WHEN_ON):
        found.append({"condition": "state", "entity": entity_id, "state": "on"})
    elif key.endswith(ONLY_WHEN_SOME):
        found.append({"condition": "numeric_state", "entity": entity_id, "above": 0})
    if key == "control" and "stage" in ids:
        # A user must still be able to switch off Control if a sensor drops out.
        found.append(
            {"condition": "state", "entity": ids["stage"], "state_not": ["watching"]}
        )
    if "stage" in ids and (
        key in ("battery_action", "back_to_auto", "take_back")
        or key.endswith("_car_mode")
        or _needs_control(key)
    ):
        found.append(
            {
                "condition": "state",
                "entity": ids["stage"],
                "state": ["learning", "ready", "control"],
            }
        )
    for other, state in ONLY_WHILE.get(key, ()):
        if other in ids:
            found.append({"condition": "state", "entity": ids[other], "state": state})
    if key in ("test_control", "try_control"):
        trial = key == "try_control"
        allowed = ["learning", "ready"] if trial else ["learning", "ready", "control"]
        found += [
            {"condition": "state", "entity": ids["stage"], "state": allowed},
            {"condition": "state", "entity": ids["control_test"], "state": START_TEST},
        ]
        if trial:
            found.append(
                {"condition": "state", "entity": ids["control"], "state": "off"}
            )
    if _needs_control(key):
        found.append({"condition": "state", "entity": ids["control"], "state": "on"})
    if (needs := KNOWN_WHILE.get(key)) and needs in ids:
        found += _known(ids[needs])
    return found


def _needs_control(key: str) -> bool:
    """The action itself refuses to run with Control off."""
    return key == "charge_battery" or key.endswith(
        ("_charge_now", "_charge_for", "_run_now")
    )


def _tile(ids: dict[str, str], key: str) -> Card:
    """One tile. The heading above it already says which device it is."""
    entity_id = ids[key]
    tile: Card = {"type": "tile", "entity": entity_id, "name": {"type": "entity"}}
    if key == "backup_time":
        tile["name"] = "Backup time estimate"
        tile.update(FULL)
    if entity_id.startswith("button."):
        tile["hide_state"] = True  # it would say "unknown" until the first press
    if entity_id.startswith(("switch.", "button.")):
        # Home Assistant makes the icon a one-tap toggle with no name a screen reader
        # can say. Tapping the tile still opens the switch or button on its own.
        tile["icon_tap_action"] = {"action": "none"}
    if key in FLOW_KEYS:
        tile["visibility"] = [
            {"condition": "numeric_state", "entity": entity_id, "above": FLOW_NOISE_KW}
        ]
    elif shown := _conditions(key, ids):
        tile["visibility"] = shown
    if key.endswith(WIDE):
        tile["grid_options"] = {"columns": "full"}
    return tile


def _watch_notice(ids: dict[str, str]) -> str:
    """A mode change while watching only updates the plan and future choices."""
    if "stage" not in ids:
        return ""
    return (
        "{% if not has_value('" + ids["stage"] + "') %}\n"
        "HECS is not reporting right now.\n"
        "{% elif is_state('" + ids["stage"] + "', 'watching') %}\n"
        "**Watch only.** Modes, targets and limits are saved for planning. "
        "Automatic control is disabled.\n{% endif %}\n"
    )


def _summary(ids: dict[str, str], *, include_stage: bool = False) -> str:
    """Give active battery exceptions priority over the general Control setting."""
    words = ""
    if "control_test" in ids:
        test = ids["control_test"]
        words += (
            "{% if is_state('" + test + "', 'running') %}\n"
            "**Battery test in progress.** HECS can send battery commands even with Control off.\n"
            "{% if state_attr('" + test + "', 'pending_trial') %}\n"
            "A 24-hour trial of control will start if the test passes. "
            "Stop the test to cancel both.\n{% endif %}\n{% else %}\n"
        )
    if "stepped_aside" in ids:
        words += (
            "{% if is_state('" + ids["stepped_aside"] + "', 'on') %}\n"
            "**HECS has stepped aside from battery control.**\n{% else %}\n"
        )
    if include_stage and "stage" in ids:
        words += STAGE_WORDS.format(stage=ids["stage"]) + "\n"
    else:
        words += _watch_notice(ids)
    if "why" in ids:
        why = ids["why"]
        words += f"{{% if has_value('{why}') %}}**{{{{ states('{why}') | e }}}}**{{% endif %}}\n"
    for key in ("stepped_aside", "control_test"):
        if key in ids:
            words += "{% endif %}\n"
    if "health" in ids or "problem" in ids:
        fault = (
            "is_state('" + ids["problem"] + "', 'on')" if "problem" in ids else "issues"
        )
        issues = (
            "state_attr('" + ids["health"] + "', 'problems') or []"
            if "health" in ids
            else "[]"
        )
        words += (
            "{% set issues = " + issues + " %}\n"
            "{% if " + fault + " %}\n"
            '<ha-alert alert-type="warning" title="Needs you">'
            "{{ (issues | join(' ') | e) if issues else 'Check HECS health.' }}</ha-alert>\n"
            "{% elif issues %}{{ issues | join(' ') | e }}\n{% endif %}\n"
        )
    if "review" in ids:
        review = ids["review"]
        words += (
            "{% if states('" + review + "') not in ['unknown', 'unavailable', ''] %}\n"
            "**Review {{ state_attr('" + review + "', 'day') or '' }}** "
            "{{ states('" + review + "') | e }}\n{% endif %}\n"
        )
    if "why" in ids:
        words += WEATHER_RISK.substitute(entity=ids["why"])
    return words


WEATHER_RISK = Template("""\
{% set risk = state_attr('$entity', 'weather_risk') %}
{% if has_value('$entity') and risk is mapping and risk.get('horizon_hours') is number and risk.horizon_hours > 0 %}
{% set shown = namespace(rows=[]) %}
{% for key, label, unit in [
    ('extra_import_kwh', 'Extra grid energy', 'kWh'),
    ('projected_peak_import_kwh', 'Projected peak import', 'kWh'),
    ('minimum_soc_pct', 'Lowest battery level', '%'),
    ('headroom_kwh', 'Room for solar input now (AC)', 'kWh'),
    ('spill_kwh', 'Unused solar energy', 'kWh')] %}
{% set value = risk.get(key) %}
{% if value is number and is_number(value) %}
{% set shown.rows = shown.rows + ['- ' ~ label ~ ' · ' ~ (value | round(2)) ~ ' ' ~ unit] %}
{% endif %}
{% endfor %}
{% if shown.rows %}

**Less sun and higher household demand · {{ risk.horizon_hours | round(2) }} h**

This scenario keeps the current plan and flexible loads unchanged.

{{ shown.rows | join('\\n') }}
{% endif %}
{% endif %}
""")


# Use one contract for both layouts. HA can expose attributes while the state
# is unknown, e.g. when every interval was rejected. Keep the explanation visible.
FIELD_SUMMARY = Template("""\
{% set e = '$entity' %}
{% set unit = state_attr(e, 'unit_of_measurement') %}
{% set measured = state_attr(e, 'measured_cost') %}
{% set modelled = state_attr(e, 'modelled_cost') %}
{% set matched = state_attr(e, 'matched_intervals') %}
{% set rejected = state_attr(e, 'rejected_intervals') %}
{% set hours = state_attr(e, 'hours') %}
{% set delta = states(e) | float(none) %}
{% set valid = is_number(delta) and unit and measured is number and modelled is number
    and is_number(measured) and is_number(modelled) and matched is number and matched > 0 %}
{% macro money(v) %}{{ ('%.2f' if v == v | round(2) else '%.4f') | format(v) }} {{ unit }}{% endmacro %}
**Five-minute comparison · last 30 local calendar days**

{% if valid %}
Metered household cost **{{ money(measured) }}**

HECS modelled cost **{{ money(modelled) }}**

{% if delta == 0 %}Both costs agree to the cent.
{% else %}**Modelled {{ 'saving' if delta > 0 else 'extra cost' }} of {{ money(delta | abs) }}**
{% endif %}
{% else %}
No cost comparison available yet.
{% endif %}

{% if not is_state(e, 'unavailable') %}
{% if matched is number %}{{ matched }} interval{{ 's' if matched != 1 }} matched{% if hours is number %} ({{ hours | round(2) }} h){% endif %}.{% endif %}
{% if rejected is number %}{{ rejected }} rejected.{% endif %}
{% if state_attr(e, 'status') %}{{ state_attr(e, 'status') | e }}{% endif %}
{% endif %}
Only matched intervals count. Fixed charges are excluded. Gaps and model assumptions can change the result.
""")

FIELD_DETAIL = """\
{% if not is_state(e, 'unavailable') %}
{% set action = state_attr(e, 'last_action') %}
{% set reason = state_attr(e, 'last_reason') %}
{% if action or reason %}

**Current HECS decision** {{ (action or '') | replace('_', ' ') | e }}

{{ (reason or '') | e }}
{% endif %}
{% set first = as_datetime(state_attr(e, 'first'), none) %}
{% set last = as_datetime(state_attr(e, 'last'), none) %}
{% if first and last and matched %}

**Coverage** · {{ first.strftime('%d %b %Y %H:%M') }} to {{ last.strftime('%d %b %Y %H:%M') }} local time.
{% endif %}
{% if valid %}

**How the HECS estimate is adjusted**

{% for key, label in [('raw_modelled_cost', 'Modelled energy cost'), ('stock_credit', 'Subtract ending battery energy credit'), ('wear_difference', 'Add difference in battery wear')] %}
{% set value = state_attr(e, key) %}
- {{ label }} · {{ money(value) if value is number and is_number(value) else 'unavailable' }}
{% endfor %}
{% for flow in ['import', 'export'] %}
{% set actual = state_attr(e, 'measured_' ~ flow ~ '_kwh') %}
{% set model = state_attr(e, 'modelled_' ~ flow ~ '_kwh') %}
{% if actual is number and model is number %}
- Grid {{ flow }} · {{ actual | round(3) }} kWh metered, {{ model | round(3) }} kWh modelled
{% endif %}
{% endfor %}
{% endif %}

**Meter checks and model inputs**

{% set direct = state_attr(e, 'independent_intervals') %}
{% if direct is number and matched %}
Independent house readings for {{ direct }} of {{ matched }} interval{{ 's' if matched != 1 }}.
{% if direct < matched %}A complete independent balance check is unavailable.{% endif %}
{% endif %}
{% if state_attr(e, 'calibration') %}Battery calibration confidence · {{ state_attr(e, 'calibration') | e }}.{% endif %}

{% for key, label, suffix in [('balance_error_kwh', 'Total absolute AC imbalance', 'kWh'), ('battery_error_kwh', 'Stored energy change, measured minus predicted', 'kWh'), ('capacity_kwh', 'Battery capacity', 'kWh'), ('round_trip_pct', 'Round-trip efficiency', '%')] %}
{% set value = state_attr(e, key) %}
- {{ label }} · {{ (value | round(3)) ~ ' ' ~ suffix if value is number and is_number(value) else 'unavailable' }}
{% endfor %}
{% set wear = state_attr(e, 'wear_per_kwh') %}
{% if valid and is_number(wear) %}
- Battery wear · {{ wear | round(4) }} {{ unit }}/kWh
{% endif %}
{% endif %}
"""

SOLAR_OVERLAP = """\
{% set overlap = state_attr(e, 'solar_headroom_kwh') %}
{% if matched and not is_state(e, 'unavailable') %}
{% if overlap is number and is_number(overlap) %}

**Solar overlap** · Later solar exports might have replaced up to {{ overlap | round(3) }} kWh of grid charging. The timing of demand and battery limits matter.
{% endif %}
{% set spill = state_attr(e, 'modelled_spill_kwh') %}
{% if spill is number %}Modelled solar left unused · {{ spill | round(3) }} kWh.{% endif %}
{% endif %}
"""

ROOMS = Template("""\
{% set rooms = state_attr('$entity', 'rooms') %}
{% if rooms is mapping and rooms and not is_state('$entity', 'unavailable') %}
{% for entity, room in rooms.items() if room is mapping %}
**{{ (state_attr(entity, 'friendly_name') or entity) | e }}**

Now {{ ('%.1f' | format(room.temperature)) ~ ' °C' if is_number(room.get('temperature')) else 'unavailable' }}.
{% if room.get('source') in ['model', 'persistence'] and is_number(room.get('forecast')) %}
{% set due = as_datetime(room.get('due'), none) %}
30-minute forecast{% if due %} for {{ as_local(due).strftime('%H:%M') }}{% endif %} **{{ '%.1f' | format(room.forecast) }} °C** ({{ 'learned model' if room.source == 'model' else 'initial temperature held steady' }}).
{% else %}No 30-minute forecast yet.{% endif %}
{% if room.get('samples') is number %}{{ room.samples }} sample{{ 's' if room.samples != 1 }}.{% endif %}
{% if room.get('scored') and is_number(room.get('mae')) %}
Model mean absolute error over {{ room.scored }} forecast{{ 's' if room.scored != 1 }} · {{ room.mae | round(2) }} °C.
{% if is_number(room.get('persistence_mae')) %}Holding steady · {{ room.persistence_mae | round(2) }} °C.{% endif %}
{% else %}Forecast accuracy pending.{% endif %}
{% if room.get('observed_hours') and is_number(room.get('hot_degree_hours')) and is_number(room.get('cold_degree_hours')) %}
Outside the comfort band over {{ room.observed_hours | round(1) }} h · {{ room.hot_degree_hours | round(2) }} °C·h above and {{ room.cold_degree_hours | round(2) }} °C·h below.
{% endif %}

{% endfor %}
{% else %}Waiting for room readings.{% endif %}
""")


# Both outcomes are simulations. A day with incomplete readings is skipped, so
# the latest day need not be yesterday. Missing money is never a zero. The
# difference is that of the two costs as shown, so the reader's own sum agrees.
COMPARISON = Template("""\
{% set entity = '$entity' %}
{% set delta = states(entity) | float(none) %}
{% set unit = state_attr(entity, 'unit_of_measurement') %}
{% set paid = state_attr(entity, '$paid') %}
{% set model = state_attr(entity, '$model') %}
{% if delta is not none and unit and paid is number and model is number %}
{% set gap = paid | round(2) - model | round(2) %}
**$title**

Metered energy cost {{ '%.2f' | format(paid) }} {{ unit }}.
HECS estimate {{ '%.2f' | format(model) }} {{ unit }}.
{% if gap != 0 %}
HECS would have cost {{ '%.2f' | format(gap | abs) }} {{ unit }} {{ 'less' if gap > 0 else 'more' }}.
{% else %}Both costs are equal to the cent.{% endif %}
$note
{% endif %}
""")


PAID_OFF = Template("""{% set e = '$entity' %}
{% set saved = state_attr(e, 'saved') %}
{% set unit = state_attr(e, 'currency') %}
{% set month = state_attr(e, 'paid_off_month') %}
{% set why = state_attr(e, 'why_no_month') %}
**$name**
{% if saved is number %}
{{ states(e) | float(0) | round(0) | int }}% paid off. {{ '%.0f' | format(saved) }} {{ unit }} saved, {{ '%.0f' | format(state_attr(e, 'left')) }} {{ unit }} to go.
{% if month %}
Paid off about {{ as_datetime(month ~ '-01').strftime('%B %Y') }}.
{% if state_attr(e, 'months_measured') < 12 %}
Only {{ state_attr(e, 'months_measured') }} of 12 months are measured, so this can be far out.
{% endif %}
{% elif why == 'too_little_data' %}
A month is named after {{ state_attr(e, 'days_needed') }} more measured days.
{% elif why == 'no_saving' %}
No month is named, because over a year nothing would be saved.
{% elif why == 'too_far' %}
No month is named, because at this rate it takes more than 50 years.
{% endif %}
{% if state_attr(e, 'days_not_measured') %}
Days not fully measured since the start: {{ state_attr(e, 'days_not_measured') }}.
{% endif %}
{% else %}
Nothing is measured yet.
{% endif %}""")


YEAR = Template("""{% set e = '$entity' %}
{% set new = state_attr(e, 'this_year') %}
{% set old = state_attr(e, 'last_year') %}
{% set rest = state_attr(e, 'rest_of_year') %}
{% set why = state_attr(e, 'why_no_range') %}
{% set unit = state_attr(e, 'currency') %}
{% set rows = [('bought_kwh', 'Bought', 'kWh'), ('sold_kwh', 'Sold', 'kWh'),
  ('used_kwh', 'Used', 'kWh'), ('solar_kwh', 'Solar made', 'kWh'),
  ('energy_cost', 'Energy cost', unit), ('saved', 'Saved', unit)] %}
{% if new and old %}
The same {{ state_attr(e, 'days_compared') }} days of both years.

| | This year | Last year |
| --- | ---: | ---: |
{% for key, label, u in rows if key in new -%}
| {{ label }} ({{ u }}) | {{ '%.0f' | format(new[key]) }} | {{ '%.0f' | format(old[key]) }} |
{% endfor %}

Energy cost is what was bought less what was sold, without the daily charge.
{% endif %}
{% if rest %}

**The rest of the year**, {{ state_attr(e, 'days_left') }} days

| | From | To |
| --- | ---: | ---: |
{% for key, label, u in rows if key in rest -%}
| {{ label }} ({{ u }}) | {{ '%.0f' | format(rest[key].low) }} | {{ '%.0f' | format(rest[key].high) }} |
{% endfor %}

From the same months last year, and how far months here have differed. It can fall outside.
{% elif why == 'last_year_months' %}

No range for the rest of the year: some of its months were not measured last year.
{% elif why == 'too_few_months' %}

No range for the rest of the year yet: it needs three months set against the year before.
{% endif %}""")


def _comparison(key: str, entity_id: str) -> Card:
    """Show the actual figures, when they were measured and how to read the estimate."""
    if key == "test_run_saving":
        title = "Test run {{ state_attr(entity, 'day') or '' }}"
        paid, model = "paid", "hecs_would_have_paid"
        note = (
            "Based on decisions HECS made at the time."
            "{% if state_attr(entity, 'hours') is number %}"
            " Compared {{ state_attr(entity, 'hours') }} hours.{% endif %}"
        )
    else:
        title = "Replay over {{ state_attr(entity, 'days') }} days"
        paid, model = "actual", "planned"
        note = "{{ (state_attr(entity, 'note') or 'This assumes perfect forecasts.') | e }}"
    content = COMPARISON.substitute(
        entity=entity_id, paid=paid, model=model, title=title, note=note
    )
    return {
        "type": "markdown",
        "content": content,
        "visibility": _known(entity_id),
        **FULL,
    }


def _ids(hub: HecsCoordinator) -> dict[str, str]:
    """The entities this house really has, by their key. Nothing else is shown.

    The registry keeps entities a house no longer has, such as the battery rows
    after the battery was taken out. Only the ones HECS still provides count.
    """
    entry_id = hub.config_entry.entry_id
    registry = er.async_get(hub.hass)
    live = {
        entity_id
        for platform in entity_platform.async_get_platforms(hub.hass, DOMAIN)
        if platform.config_entry and platform.config_entry.entry_id == entry_id
        for entity_id in platform.entities
    }
    ids = {
        e.unique_id.removeprefix(f"{entry_id}_"): e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry_id)
        if e.disabled_by is None and e.entity_id in live
    }
    if hub.inverter.preset is None:
        for key in (
            "battery_action",
            "control_test",
            "test_control",
            "stop_test",
            "try_control",
            "take_back",
        ):
            ids.pop(key, None)
    if "stage" not in ids or "control_test" not in ids:
        ids.pop("test_control", None)
        ids.pop("try_control", None)
    if "control" not in ids:
        ids.pop("try_control", None)
        ids = {key: value for key, value in ids.items() if not _needs_control(key)}
    if hub.watch_only:
        # A mode selector includes Charge now. Keep targets, limits and other
        # planning settings, but never offer a command the house cannot use.
        ids = {
            key: value
            for key, value in ids.items()
            if key not in ("control", "battery_action")
            and not key.endswith(("_car_mode", "_charge_for"))
            and (not value.startswith("button.") or key == "send_test_alert")
        }
    return ids


# The battery test, the day-long trial and what keeps the house safe. The ones
# that need a state, such as Take control back, only show while they apply.
SAFETY = [
    "stepped_aside",
    "storm_watch",
    "selling_stopped",
    "take_back",
    "control_test",
    "test_control",
    "stop_test",
    "try_control",
    "trial_ends",
    "end_trial",
    "send_test_alert",
]

CAR_ROWS = [
    "car_status",
    "car_mode",
    "car_target",
    "grid_limit",
    "ready_by",
    "morning_solar",
    "evening_solar",
    "charge_now",
    "charge_for",
    "last_charge",
]


STAGE_WORDS = """\
{{% if has_value('{stage}') %}}
## {{{{ state_translated('{stage}') }}}}
{{% endif %}}
{{% if is_state('{stage}', 'learning') %}}
HECS is watching and learning. Automatic control is off.
{{% set left = state_attr('{stage}', 'days_to_go') | int(none) %}}
{{% if left is not none and left > 0 %}}About {{{{ left }}}} more day{{{{ 's' if left != 1 }}}} of learning.
{{% elif left == 0 %}}It has learned enough, but something needs your attention first.{{% endif %}}
{{% set why = state_attr('{stage}', 'not_learned_yesterday') %}}
{{% if why %}}
{{{{ why }}}}.
{{% endif %}}
{{% elif is_state('{stage}', 'ready') %}}
HECS knows this house well enough. Turn on **Control** when you are ready.
{{% elif is_state('{stage}', 'control') %}}
Automatic control is on. Turn off **Control** to take it back.
{{% elif is_state('{stage}', 'watching') %}}
HECS only watches. Modes, targets and limits are saved for planning. Automatic control is disabled in settings.
{{% else %}}
HECS is not reporting right now.
{{% endif %}}
"""


def control_card(hub: HecsCoordinator) -> Card:
    """One card for any dashboard: what is going on, and everything you can press.

    It is built from what this house has. A house with no battery gets no battery
    rows, a house with no car gets no car rows, and so on.
    """
    ids = _ids(hub)

    def rows(keys: list[str]) -> list[Card]:
        found: list[Card] = []
        for k in keys:
            if k not in ids:
                continue
            row: Card = {"entity": ids[k], "name": _card_name(k) or {"type": "entity"}}
            if k not in FLOW_KEYS and (shown := _conditions(k, ids)):
                row = {"type": "conditional", "conditions": shown, "row": row}
            found.append(row)
        return found

    def entities(title: str, keys: list[str]) -> Card | None:
        found = rows(keys)
        if not found:
            return None
        # No switch in the heading: one tap there would turn on Control, grid
        # charging and selling from the battery all at once.
        return {
            "type": "entities",
            "title": title,
            "show_header_toggle": False,
            "entities": found,
        }

    words = _summary(ids, include_stage=True)
    if "field_comparison" in ids:
        words += "\n" + FIELD_SUMMARY.substitute(entity=ids["field_comparison"])
    cards: list[Card | None] = [{"type": "markdown", "content": words}]
    cards.append(
        entities(
            "Planning settings" if hub.watch_only else "Control",
            [
                "control",
                "grid_charging",
                "protect_peak",
                "battery_export",
                "household",
                "reserve",
                "storm_reserve",
                "battery_goal",
                "battery_goal_by",
                "charge_battery",
                "back_to_auto",
            ],
        )
    )
    flows = rows(list(FLOW_KEYS))
    if flows:
        # Only the flows that carry power, so every name is shown in full.
        cards.append(
            {
                "type": "entity-filter",
                "entities": flows,
                "conditions": [{"condition": "numeric_state", "above": FLOW_NOISE_KW}],
                "show_empty": False,
                "card": {
                    "type": "entities",
                    "title": "Where the power is going",
                    "show_header_toggle": False,
                },
            }
        )
    cards.append(
        entities(
            "Now",
            [
                "battery_action",
                "price",
                "next_price_change",
                "spare_power",
                "battery_spare",
                "backup_time",
                "runs_low_at",
                "battery_goal_status",
                "sun_lost_today",
                "demand_peak",
                "room_forecasts",
            ],
        )
    )
    cards.append(entities("Safety", SAFETY))
    for key, car in hub.cars.items():
        cards.append(entities(car.name, [f"{key}_{n}" for n in CAR_ROWS]))
    for key, load in hub.loads.items():
        names = [
            "load_status",
            "comfort_advice",
            "minutes_today",
            "load_mode",
            "run_now",
        ]
        cards.append(entities(load.name, [f"{key}_{n}" for n in names]))
    return {"type": "vertical-stack", "cards": [c for c in cards if c]}


# What each charging mode does, under the names the mode list shows.
CAR_WORDS = """\
Modes apply when Control is on. Use Charge now only while Control is enabled.

- **Spare sun only** uses spare solar power. The home battery can help if you allow it.
- **Spare sun and cheap power** also allows cheap grid power.
- **Ready by a set time** aims for your target using the cheapest available times.
- **Charge now** requests charging at any price, then returns to the previous mode.
- **Off** ends HECS charging and leaves other charging alone.
"""

# The modes the "All cars" buttons set, with their names and icons.
ALL_CARS = (
    ("solar", "Spare sun only", "mdi:solar-power"),
    ("cheap", "Spare sun and cheap power", "mdi:cash-clock"),
    ("smart", "Ready by a set time", "mdi:clock-check-outline"),
    ("now", "Charge now", "mdi:lightning-bolt"),
    ("off", "Off", "mdi:power-off"),
)


def _car_tiles(ids: dict[str, str], key: str) -> list[Card]:
    """One car: what it is doing, its mode and target on the tile, and the rest."""
    cards: list[Card] = []
    for name in CAR_ROWS:
        k = f"{key}_{name}"
        if k not in ids:
            continue
        tile = _tile(ids, k)
        if name in ("car_mode", "charge_for"):
            tile["features"] = [{"type": "select-options"}]
            tile["grid_options"] = {"columns": "full"}
        elif name == "car_target":
            tile["features"] = [{"type": "numeric-input", "style": "slider"}]
            tile["grid_options"] = {"columns": "full"}
        cards.append(tile)
    return cards


def build_cars(hub: HecsCoordinator) -> Card:
    """One view for the cars: pick each car's mode, or every car's at once."""
    ids = _ids(hub)
    sections: list[Card] = []
    modes = [
        ids[f"{key}_car_mode"]
        for key, car in hub.cars.items()
        if car.controllable and f"{key}_car_mode" in ids
    ]
    if not any(car.controllable or car.has_timer for car in hub.cars.values()):
        # Nothing is planned for a car HECS can only watch, and it has no limit.
        guide = (
            "HECS has no charger switches here. Messages about a car use its target."
        )
    elif hub.watch_only:
        guide = "Targets and limits help HECS plan."
    elif any(car.controllable for car in hub.cars.values()):
        # A mode entity that is turned off does not take the charger away.
        guide = CAR_WORDS
    else:
        guide = "HECS has no charger switches here. Targets and limits help it plan."
    if any(f"{key}_evening_solar" in ids for key in hub.cars):
        guide += (
            "\n\n**Evening battery top-up** is optional from 15:00 to 23:00. "
            "Spare sun only and Cheap modes can use storage if the house has enough "
            "left and tomorrow's sun can refill it. Each car has its own switch."
        )
    if any(f"{key}_morning_solar" in ids for key in hub.cars):
        guide += "\n\n**Top up before morning solar** is off by default. "
        if hub.watch_only:
            guide += (
                "Preview whether spare home battery energy could charge a parked car "
                "overnight. This choice does not carry over to Control."
            )
        else:
            guide += (
                "In Spare sun only, a car at home can use spare battery energy overnight "
                "when enough solar is forecast to replace it. Charging requires Control."
            )
    head: list[Card] = [
        {"type": "heading", "heading": "Cars", "icon": "mdi:car-electric"},
        {"type": "markdown", "content": _watch_notice(ids) + guide, **FULL},
    ]
    if len(modes) > 1 and "stage" in ids:
        head.append(
            {
                "type": "heading",
                "heading": "All cars"
                if len(modes) == len(hub.cars)
                else "Cars with charger control",
                "heading_style": "subtitle",
            }
        )
        for option, name, icon in ALL_CARS:
            button: Card = {
                "type": "button",
                "name": name,
                "icon": icon,
                "tap_action": {
                    "action": "perform-action",
                    "perform_action": "select.select_option",
                    "target": {"entity_id": modes},
                    "data": {"option": option},
                },
                "grid_options": {"columns": 4, "rows": 2},
            }
            button["visibility"] = [
                {
                    "condition": "state",
                    "entity": ids["stage"],
                    "state": ["learning", "ready", "control"],
                }
            ]
            if option == "now":
                if "control" not in ids:
                    continue
                button["visibility"].append(
                    {"condition": "state", "entity": ids["control"], "state": "on"}
                )
                button["tap_action"]["confirmation"] = {
                    "text": f"Request charging for {len(modes)} cars now, at any price?"
                }
            head.append(button)
    if "spare_power" in ids:
        spare = ids["spare_power"]
        head.append(
            {
                "type": "markdown",
                "content": (
                    "{% set order = state_attr('" + spare + "', 'order') or [] %}"
                    "{% if order %}Who gets the spare sun, first to last: "
                    "{{ order | join(', ') | e }}. Change it in HECS's settings.{% endif %}"
                ),
                **FULL,
            }
        )
    # Put the car and its controls before the guide in a single-column view.
    for key, car in hub.cars.items():
        cards: list[Card] = [
            {"type": "heading", "heading": car.name, "icon": "mdi:car-electric"},
            *_car_tiles(ids, key),
        ]
        if not car.controllable:
            note = "No charger control is configured for this car."
            if car.has_timer:
                note = (
                    "HECS will not program this car's timer in Watch only."
                    if hub.watch_only
                    else "Only Ready by a set time can program this car's own timer."
                )
            cards.insert(1, {"type": "markdown", "content": note, **FULL})
        graphed = [
            {"entity": entity_id}
            for entity_id in (
                car.data.get(CONF_SOC),
                ids.get(f"{key}_home_charge_power"),
            )
            if entity_id
        ]
        if graphed:
            cards.append(
                {
                    "type": "history-graph",
                    "title": "Last 12 hours",
                    "hours_to_show": 12,
                    "entities": graphed,
                    **FULL,
                }
            )
        sections.append({"type": "grid", "cards": cards})
    sections.append({"type": "grid", "cards": head})
    return {
        "title": "Cars",
        "type": "sections",
        "max_columns": min(3, len(sections)),
        "path": "energy-cars",
        "icon": "mdi:car-electric",
        "sections": sections,
    }


def _switch_note(plan: str, own: str) -> Card:
    """The advice beside another plan's name. Shown only while one is named."""
    return {
        "type": "markdown",
        "content": "{% set note = state_attr('" + plan + "', 'switch_note') %}"
        "{% if note %}{{ note | e }}.{% endif %}",
        "visibility": [
            {
                "condition": "state",
                "entity": plan,
                "state_not": [own, "unknown", "unavailable"],
            }
        ],
        **FULL,
    }


def _paid_off(ids: dict[str, str]) -> str:
    """One short part for each sum the owner typed in."""
    names = {
        "payback": "Solar and battery",
        "solar_payback": "Solar",
        "battery_payback": "Battery",
    }
    return "\n\n".join(
        PAID_OFF.substitute(entity=ids[key], name=name)
        for key, name in names.items()
        if key in ids
    )


def build(hub: HecsCoordinator, *, advise: bool = True) -> Card:
    """One view with the plan, the money, and everything you can press."""
    ids = _ids(hub)

    def tiles(title: str, icon: str, keys: list[str]) -> Card | None:
        cards: list[Card] = []
        for key in (k for k in keys if k in ids):
            cards.append(_tile(ids, key))
            if key == "cheapest_plan" and advise:
                cards.append(_switch_note(ids[key], hub.tariff.name))
        cards.extend(
            _comparison(key, ids[key])
            for key in ("test_run_saving", "replay_saving")
            if key in keys and key in ids
        )
        if not cards:
            return None
        head: Card = {"type": "heading", "heading": title, "icon": icon}
        return {"type": "grid", "cards": [head, *cards]}

    plan: list[Card] = [{"type": "heading", "heading": "Plan", "icon": "mdi:brain"}]
    plan.append({"type": "markdown", "content": _summary(ids), **FULL})
    if "plan" in ids:
        plan.append(
            {
                "type": "picture-entity",
                "entity": ids["plan"],
                "show_name": False,
                "show_state": False,
                **FULL,
            }
        )
    sections: list[Card | None] = [
        {"type": "grid", "column_span": 2, "cards": plan},
        tiles(
            "Now",
            "mdi:home-lightning-bolt",
            [
                "stage",
                "control",
                "battery_action",
                "price",
                "next_price_change",
                "cheap_power",
                "house_power",
                "spare_power",
                "battery_spare",
                "backup_time",
                "solar_left",
                "solar_tomorrow",
                "runs_low_at",
                "sun_lost_today",
                "demand_peak",
            ],
        ),
        tiles("Where the power is going", "mdi:transit-connection", list(FLOW_KEYS)),
    ]

    def report(title: str, icon: str, content: str) -> Card:
        return {
            "type": "grid",
            "cards": [
                {"type": "heading", "heading": title, "icon": icon},
                {"type": "markdown", "content": content, **FULL},
            ],
        }

    if "field_comparison" in ids:
        content = (
            FIELD_SUMMARY.substitute(entity=ids["field_comparison"]) + FIELD_DETAIL
        )
        if hub.has_solar:
            content += SOLAR_OVERLAP
        sections.append(report("Metered vs modelled", "mdi:scale-balance", content))
    if "room_forecasts" in ids:
        sections.append(
            report(
                "Room forecasts",
                "mdi:home-thermometer-outline",
                ROOMS.substitute(entity=ids["room_forecasts"]),
            )
        )
    money_reports: list[Card] = []
    if paid := _paid_off(ids):
        money_reports.append(report("Paid off", "mdi:cash-check", paid))
    # Only once there is a day to set against last year.
    if "year_comparison" in ids and hub.year and hub.year.days:
        content = YEAR.substitute(entity=ids["year_comparison"])
        money_reports.append(report("This year and last", "mdi:calendar-sync", content))
    sections += [
        tiles(
            "Money",
            "mdi:piggy-bank",
            [
                "cost_today",
                "saved_today",
                "cost_month",
                "saved_month",
                "cost_gap",
                "payback",
                "solar_payback",
                "battery_payback",
                "year_comparison",
                "cheapest_plan",
                "demand_cost",
                "stored_value",
                "top_saving",
                "test_run_saving",
                "replay_saving",
            ],
        ),
        *money_reports,
        tiles(
            "Planning settings" if hub.watch_only else "Choices",
            "mdi:tune",
            [
                "household",
                "grid_charging",
                "protect_peak",
                "battery_export",
                "reserve",
                "storm_reserve",
                "battery_goal",
                "battery_goal_by",
                "battery_goal_status",
                "charge_battery",
                "back_to_auto",
            ],
        ),
        tiles("Safety", "mdi:shield-check", SAFETY),
    ]
    for key, car in hub.cars.items():
        sections.append(
            tiles(car.name, "mdi:car-electric", [f"{key}_{n}" for n in CAR_ROWS])
        )
    for key, load in hub.loads.items():
        names = ["load_status", "load_mode", "minutes_today", "run_now"]
        names.append("comfort_advice")
        sections.append(
            tiles(load.name, "mdi:power-plug", [f"{key}_{n}" for n in names])
        )
    for key, (name, _, _) in hub.appliances.items():
        names = ["running", "last_run_cost", "last_run_energy"]
        sections.append(
            tiles(name, "mdi:washing-machine", [f"{key}_{n}" for n in names])
        )
    sections.append(
        tiles(
            "How well it knows the house",
            "mdi:school",
            [
                "trust",
                "health",
                "solar_error",
                "load_error",
                "price_forecast_error",
                "capacity",
                "round_trip",
                "charge_slowdown",
                "solar_caution",
                "always_on",
                "house_holds",
                "plan_score",
                "missed_saving",
                "review",
                "second_opinion",
            ],
        )
    )
    return {
        "title": "Energy",
        "type": "sections",
        "max_columns": 3,
        "path": "energy-plan",
        "icon": "mdi:solar-power-variant",
        "sections": [s for s in sections if s],
    }


def _flow_device(
    key: str, name: str, kind: str, **sources: str | None
) -> dict[str, str]:
    """Pass through IDs for display, never control settings or state."""
    device = {"key": key, "name": name, "kind": kind}
    for field, source in sources.items():
        if not source or not valid_entity_id(source):
            continue
        domains: tuple[str, ...] = ("sensor.",)
        if field == "tracker":
            domains = ("binary_sensor.", "device_tracker.")
        elif field == "climate":
            domains = ("climate.",)
        elif field == "plugged":
            domains = ("binary_sensor.", "sensor.", "input_boolean.")
        elif field == "status":
            domains = ("binary_sensor.", "sensor.")
        if source.startswith(domains):
            device[field] = source
    return device


def power_flow_card(hub: HecsCoordinator) -> Card:
    """Wire a standalone power diagram. A rated load is never a measurement."""
    ids = _ids(hub)
    entities = {k: ids[k] for k in ("house_power", *FLOW_KEYS) if k in ids}
    options = hub.config_entry.options
    level = options.get(CONF_BATTERY_SOC)
    if (
        hub.has_battery
        and level
        and level.startswith("sensor.")
        and valid_entity_id(level)
    ):
        entities["level"] = level

    devices = [
        _flow_device(
            key,
            car.name,
            "car",
            power=car.data.get(CONF_POWER),
            home_power=ids.get(f"{key}_home_charge_power"),
            soc=car.data.get(CONF_SOC),
            plugged=car.data.get(CONF_PLUGGED),
            # Only the car status can tell the card that "home" is still true.
            tracker=car.tracker if f"{key}_car_status" in ids else None,
            status=ids.get(f"{key}_car_status"),
        )
        for key, car in hub.cars.items()
    ]
    # A single indoor thermometer is a house reading. Never pick an arbitrary
    # room from a group. The AC climate entity supplies read-only mode and
    # current temperature, never a control or a substitute power reading.
    rooms = options.get(CONF_INDOOR) or []
    indoor = rooms[0] if len(rooms) == 1 else None
    kinds = {KIND_AC: "hvac", KIND_POOL: "pool", KIND_HOT_WATER: "water"}
    for key, load in hub.loads.items():
        devices.append(
            _flow_device(
                key,
                load.name,
                kinds.get(load.kind, "load"),
                power=load.data.get(CONF_POWER),
                temperature=indoor if load.kind == KIND_AC else load.water_probe,
                climate=load.data.get(CONF_ENTITY) if load.kind == KIND_AC else None,
                status=ids.get(f"{key}_load_status"),
            )
        )
    devices.extend(
        _flow_device(
            key, name, "appliance", power=meter, status=ids.get(f"{key}_running")
        )
        for key, (name, meter, _) in hub.appliances.items()
    )
    return {
        "type": "custom:hecs-power-flow",
        "entities": entities,
        "solar": hub.has_solar,
        "battery": hub.has_battery,
        "devices": devices,
    }


def visual(hub: HecsCoordinator, page: str) -> Card:
    """Reuse the native rules, charts and reports. Never store sensor readings in YAML."""
    ids = _ids(hub)
    # HECS's own card writes the advice about another plan itself.
    view = build_cars(hub) if page == "cars" else build(hub, advise=False)
    keys = {value: key for key, value in ids.items()}
    groups = []
    for section in view["sections"]:
        head, *cards = section["cards"]
        group: Card = {"title": head["heading"], "icon": head["icon"], "items": []}
        for card in cards:
            if card["type"] == "tile" and not card.get("features"):
                item = {"key": keys[card["entity"]]}
                if "visibility" in card:
                    item["when"] = card["visibility"]
                group["items"].append(item)
            elif card["type"] != "picture-entity":
                group["items"].append(card)
        groups.append(group)
    if hub.has_battery and (soc := hub.config_entry.options.get(CONF_BATTERY_SOC)):
        ids["level"] = soc
    cars = []
    for key, car in hub.cars.items():
        if entity := car.data.get(CONF_SOC):
            ids[f"{key}_{CONF_SOC}"] = entity
        if home_meter := ids.get(f"{key}_home_charge_power"):
            ids[f"{key}_{CONF_POWER}"] = home_meter
        cars.append(key)
    card_config = {
        "type": "custom:hecs-overview",
        "page": page,
        "entities": ids,
        "groups": groups,
        "cars": cars,
        "battery": hub.has_battery,
        "solar": hub.has_solar,
    }
    if page == "control":
        return card_config
    return {
        "title": view["title"],
        "path": view["path"],
        "type": "panel",
        "cards": [card_config],
    }
