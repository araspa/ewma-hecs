# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Builds a ready-made dashboard from cards every Home Assistant has."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er

from .const import CONF_POWER, CONF_SOC, DOMAIN

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

type Card = dict[str, Any]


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
    "review",
    "second_opinion",
    "solar_error",
    "load_error",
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

# Buttons that do nothing in some state of another entity: Watch only refuses
# a test and a trial, and a trial needs Control off.
NOT_WHILE: dict[str, tuple[tuple[str, str], ...]] = {
    "test_control": (("stage", "watching"), ("control_test", "running")),
    "try_control": (("stage", "watching"), ("control", "on")),
}

# Shown only while another entity has a value: a trial can only end while it runs.
KNOWN_WHILE = {"end_trial": "trial_ends"}

# Sentences, not numbers: they get the whole width so nothing is cut off.
WIDE = (
    "car_status",
    "load_status",
    "comfort_advice",
    "review",
    "goal_status",
    "top_saving",
)


# Shorter names on the card, so a slider or a long value does not cut them off on
# a 320 px screen. The card's headings already say whose reserve and advice it is.
def _card_name(key: str) -> str | None:
    """The short name on the card, if this row has one."""
    if key == "reserve":
        return "Reserve"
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
    for other, state in ONLY_WHILE.get(key, ()):
        if other in ids:
            found.append({"condition": "state", "entity": ids[other], "state": state})
    for other, state in NOT_WHILE.get(key, ()):
        if other in ids:
            found.append(
                {"condition": "state", "entity": ids[other], "state_not": [state]}
            )
    if (needs := KNOWN_WHILE.get(key)) and needs in ids:
        found += _known(ids[needs])
    return found


def _tile(ids: dict[str, str], key: str) -> Card:
    """One tile. The heading above it already says which device it is."""
    entity_id = ids[key]
    tile: Card = {"type": "tile", "entity": entity_id, "name": {"type": "entity"}}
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


def _summary(ids: dict[str, str]) -> str:
    """What HECS is doing, what needs you, and what it learned from yesterday."""
    words = ""
    if "why" in ids:
        words += "**{{ states('" + ids["why"] + "') }}**\n"
    if "health" in ids and "problem" in ids:
        words += (
            "{% if is_state('" + ids["problem"] + "', 'on') %}\n"
            # Home Assistant's own warning box, not an emoji.
            '<ha-alert alert-type="warning" title="Needs you">'
            "{{ states('" + ids["health"] + "') }}</ha-alert>\n{% endif %}\n"
        )
    if "review" in ids:
        review = ids["review"]
        words += (
            "{% if states('" + review + "') not in ['unknown', 'unavailable', ''] %}\n"
            "Yesterday: {{ states('" + review + "') }}.\n{% endif %}\n"
        )
    return words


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
    return {
        e.unique_id.removeprefix(f"{entry_id}_"): e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry_id)
        if e.disabled_by is None and e.entity_id in live
    }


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
    "charge_now",
    "last_charge",
]


STAGE_WORDS = """\
## {{{{ state_translated('{stage}') }}}}
{{% if is_state('{stage}', 'learning') %}}
HECS is watching and learning, and changes nothing.
{{% set left = state_attr('{stage}', 'days_to_go') | int(0) %}}
{{% if left > 0 %}}About {{{{ left }}}} more day{{{{ 's' if left != 1 }}}} before it is ready.
{{% else %}}It has learned enough, but something needs your attention first.{{% endif %}}
{{% elif is_state('{stage}', 'ready') %}}
HECS knows this house well enough. Turn on **Control** when you are ready.
{{% elif is_state('{stage}', 'control') %}}
HECS is running the house. Turn off **Control** to take it back.
{{% elif is_state('{stage}', 'watching') %}}
HECS only watches. Something else runs the house, and HECS never takes control.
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

    words = ""
    if "stage" in ids:
        words += STAGE_WORDS.format(stage=ids["stage"]) + "\n"
    words += _summary(ids)
    cards: list[Card | None] = [{"type": "markdown", "content": words}]
    cards.append(
        entities(
            "Control",
            [
                "control",
                "grid_charging",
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
                "runs_low_at",
                "battery_goal_status",
                "sun_lost_today",
                "demand_peak",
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
**Spare sun only**: only sun that would otherwise be sold goes into the car.
**Spare sun and cheap power**: the same, plus grid power while it is cheap.
**Ready by a set time**: the target level by the time you set, at the lowest cost.
**Charge now**: straight away, then back to the mode it had before.
**Off**: HECS leaves the car alone.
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
        if name == "car_mode":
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
    modes = [ids[f"{key}_car_mode"] for key in hub.cars if f"{key}_car_mode" in ids]
    head: list[Card] = [
        {"type": "heading", "heading": "Cars", "icon": "mdi:car-electric"},
        {"type": "markdown", "content": CAR_WORDS, **FULL},
    ]
    if len(modes) > 1:
        head.append(
            {"type": "heading", "heading": "All cars", "heading_style": "subtitle"}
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
            if option == "now":
                button["tap_action"]["confirmation"] = {
                    "text": "Charge every car now, at any price?"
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
                    "{{ order | join(', ') }}. Change it in HECS's settings.{% endif %}"
                ),
                **FULL,
            }
        )
    sections.append({"type": "grid", "column_span": 2, "cards": head})
    for key, car in hub.cars.items():
        cards: list[Card] = [
            {"type": "heading", "heading": car.name, "icon": "mdi:car-electric"},
            *_car_tiles(ids, key),
        ]
        graphed = [
            {"entity": entity_id}
            for entity_id in (car.data.get(CONF_SOC), car.data.get(CONF_POWER))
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
    return {
        "title": "Cars",
        "type": "sections",
        "max_columns": 3,
        "path": "energy-cars",
        "icon": "mdi:car-electric",
        "sections": sections,
    }


def build(hub: HecsCoordinator) -> Card:
    """One view with the plan, the money, and everything you can press."""
    ids = _ids(hub)

    def tiles(title: str, icon: str, keys: list[str]) -> Card | None:
        cards = [_tile(ids, k) for k in keys if k in ids]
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
                "solar_left",
                "solar_tomorrow",
                "runs_low_at",
                "sun_lost_today",
                "demand_peak",
            ],
        ),
        tiles(
            "Money",
            "mdi:piggy-bank",
            [
                "cost_today",
                "saved_today",
                "cost_month",
                "saved_month",
                "cost_gap",
                "cheapest_plan",
                "demand_cost",
                "stored_value",
                "top_saving",
                "test_run_saving",
                "replay_saving",
            ],
        ),
        tiles(
            "Choices",
            "mdi:tune",
            [
                "household",
                "grid_charging",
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
    sections.insert(
        2, tiles("Where the power is going", "mdi:transit-connection", list(FLOW_KEYS))
    )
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
