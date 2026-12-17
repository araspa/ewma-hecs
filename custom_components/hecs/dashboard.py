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


def build(hub: HecsCoordinator) -> Card:
    """One view with the plan, the money, and everything you can press."""
    entry_id = hub.config_entry.entry_id
    registry = er.async_get(hub.hass)
    ids = {
        e.unique_id.removeprefix(f"{entry_id}_"): e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry_id)
        if e.disabled_by is None
    }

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
                "control",
                "battery_action",
                "price",
                "next_price_change",
                "cheap_power",
                "house_power",
                "spare_power",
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
