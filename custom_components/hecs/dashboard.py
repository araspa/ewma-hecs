"""Builds a ready-made dashboard from cards every Home Assistant has."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

type Card = dict[str, Any]


# The whole width of a section
FULL = {"grid_options": {"columns": "full"}}


def _tile(entity_id: str) -> Card:
    """One tile. The heading above it already says which device it is."""
    tile: Card = {"type": "tile", "entity": entity_id, "name": {"type": "entity"}}
    if entity_id.startswith("button."):
        tile["hide_state"] = True  # it would say "unknown" until the first press
    return tile


def _ids(hub: HecsCoordinator) -> dict[str, str]:
    """The entities this house really has, by their key. Nothing else is shown."""
    entry_id = hub.config_entry.entry_id
    registry = er.async_get(hub.hass)
    return {
        e.unique_id.removeprefix(f"{entry_id}_"): e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry_id)
        if e.disabled_by is None
    }


FLOW_KEYS = (
    "flow_solar_house",
    "flow_solar_battery",
    "flow_solar_grid",
    "flow_battery_house",
    "flow_battery_grid",
    "flow_grid_house",
    "flow_grid_battery",
)

STAGE_WORDS = """\
## {{{{ state_translated('{stage}') }}}}
{{% if is_state('{stage}', 'learning') %}}
HECS is watching and learning, and changes nothing.
{{% set left = state_attr('{stage}', 'days_to_go') | int(0) %}}
{{% if left > 0 %}}About {{{{ left }}}} more day{{{{ 's' if left != 1 }}}} before it is ready.
{{% else %}}It has learned enough, but something needs your attention first.{{% endif %}}
{{% elif is_state('{stage}', 'ready') %}}
HECS knows this house well enough. Turn on **Control** when you are ready.
{{% else %}}
HECS is running the house. Turn off **Control** to take it back.
{{% endif %}}
"""


def control_card(hub: HecsCoordinator) -> Card:
    """One card for any dashboard: what is going on, and everything you can press.

    It is built from what this house has. A house with no battery gets no battery
    rows, a house with no car gets no car rows, and so on.
    """
    ids = _ids(hub)

    def rows(keys: list[str]) -> list[Card]:
        return [
            {"entity": ids[k], "name": {"type": "entity"}} for k in keys if k in ids
        ]

    def entities(title: str, keys: list[str]) -> Card | None:
        found = rows(keys)
        if not found:
            return None
        return {"type": "entities", "title": title, "entities": found}

    words = ""
    if "stage" in ids:
        words += STAGE_WORDS.format(stage=ids["stage"])
    if "why" in ids:
        words += "\n**{{ states('" + ids["why"] + "') }}**\n"
    if "health" in ids and "problem" in ids:
        words += (
            "{% if is_state('" + ids["problem"] + "', 'on') %}\n"
            "⚠️ {{ states('" + ids["health"] + "') }}\n{% endif %}\n"
        )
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
            ],
        )
    )
    buttons = [
        {
            "type": "tile",
            "entity": ids[k],
            "name": {"type": "entity"},
            "hide_state": True,
        }
        for k in ("charge_battery", "back_to_auto")
        if k in ids
    ]
    if buttons:
        cards.append({"type": "horizontal-stack", "cards": buttons})
    flows = rows(list(FLOW_KEYS))
    if flows:
        cards.append(
            {
                "type": "glance",
                "title": "Where the power is going",
                "columns": min(len(flows), 4),
                "entities": flows,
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
        cards = [_tile(ids[k]) for k in keys if k in ids]
        if not cards:
            return None
        head: Card = {"type": "heading", "heading": title, "icon": icon}
        return {"type": "grid", "cards": [head, *cards]}

    plan: list[Card] = [{"type": "heading", "heading": "Plan", "icon": "mdi:brain"}]
    if "why" in ids:
        text = "**{{ states('" + ids["why"] + "') }}**"
        plan.append({"type": "markdown", "content": text, **FULL})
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
