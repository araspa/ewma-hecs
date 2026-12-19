"""Builds a ready-made dashboard from cards every Home Assistant has."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_platform
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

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
)

# Sentences, not numbers: they get the whole width so nothing is cut off.
WIDE = ("car_status", "load_status", "comfort_advice", "review")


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


def _tile(entity_id: str, key: str = "") -> Card:
    """One tile. The heading above it already says which device it is."""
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
    elif key and key.endswith(ONLY_WHEN_KNOWN):
        tile["visibility"] = _known(entity_id)
    if key and key.endswith(WIDE):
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
            if k.endswith(ONLY_WHEN_KNOWN):
                row = {"type": "conditional", "conditions": _known(ids[k]), "row": row}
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
            ],
        )
    )
    for key, car in hub.cars.items():
        names = ["car_status", "car_mode", "car_target", "ready_by", "charge_now"]
        cards.append(entities(car.name, [f"{key}_{n}" for n in names]))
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


def build(hub: HecsCoordinator) -> Card:
    """One view with the plan, the money, and everything you can press."""
    ids = _ids(hub)

    def tiles(title: str, icon: str, keys: list[str]) -> Card | None:
        cards = [_tile(ids[k], k) for k in keys if k in ids]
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
                "charge_battery",
                "back_to_auto",
            ],
        ),
    ]
    sections.insert(
        2, tiles("Where the power is going", "mdi:transit-connection", list(FLOW_KEYS))
    )
    for key, car in hub.cars.items():
        names = ["car_status", "car_mode", "car_target", "ready_by", "charge_now"]
        sections.append(
            tiles(car.name, "mdi:car-electric", [f"{key}_{n}" for n in names])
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
