# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Answers for a voice assistant: why the battery does what it does.

Two doors lead to the same answers. Home Assistant's own Assist finds them as
intents, so an assistant that already uses Assist can answer straight away. An
assistant that should see nothing else of the house can be given the "HECS
energy" tools on their own.

Every answer only reads. Nothing here can change a setting or reach the inverter.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import intent, llm
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .core.hindsight import totals
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

DATA = f"{DOMAIN}_assist"
DOING = {
    SELF_USE: "running the house",
    HOLD: "holding its charge",
    CHARGE: "charging from the grid",
    EXPORT: "selling to the grid",
}
MOST_STEPS = 8
PROMPT = (
    "These tools read a home energy system called HECS, which plans a home "
    "battery, car charging and big loads around prices, sun and the weather. "
    "Use them when the person asks why the battery, a car or the house is doing "
    "something, what will happen next, when power is cheapest, or how yesterday "
    "went. The tools only read. They cannot change anything. Give money and "
    "times as the tools give them, and do not make up numbers."
)


def _clock(when: datetime) -> str:
    here = dt_util.as_local(when)
    day = "" if here.date() == dt_util.now().date() else f"{here:%A} "
    return f"{day}{here:%H:%M}"


def _round(value: float | None, places: int = 1) -> float | None:
    return None if value is None else round(value, places)


# ----------------------------------------------------------------- answers


def right_now(hub: HecsCoordinator) -> dict[str, Any]:
    """What the battery is doing this minute, and the reason."""
    data = hub.data
    answer: dict[str, Any] = {
        "in_control": hub.control,
        "reason": data.why,
        "price_to_buy": _round(data.price, 4),
        "price_to_sell": _round(data.sell, 4),
        "price_period": data.period,
        "solar_kw": _round(data.meters.pv, 2),
        "house_kw": _round(data.load_kw, 2),
        "problems": list(data.problems.values()),
    }
    if hub.has_battery:
        answer["battery_is"] = DOING.get(data.action, data.action)
        answer["battery_percent"] = _round(data.meters.soc, 0)
    if not hub.control:
        answer["note"] = "HECS is only watching. It is not controlling the battery."
    return answer


def coming_up(hub: HecsCoordinator) -> dict[str, Any]:
    """The plan for the hours ahead, as the moments where it changes."""
    slots = hub.data.plan.slots
    steps: list[dict[str, Any]] = []
    for slot in slots:
        if steps and steps[-1]["battery_will_be"] == DOING.get(slot.action):
            continue
        if len(steps) == MOST_STEPS:
            break
        steps.append(
            {
                "from": _clock(slot.start),
                "battery_will_be": DOING.get(slot.action, slot.action),
                "price_to_buy": round(slot.buy, 4),
                "battery_percent_then": round(slot.soc),
            }
        )
    answer: dict[str, Any] = {
        "steps": steps,
        "solar_left_today_kwh": _round(hub.data.solar_left),
        "solar_tomorrow_kwh": _round(hub.data.solar_tomorrow),
        "house_use_tomorrow_kwh": _round(hub.data.load_tomorrow),
    }
    if slots:
        low = min(slots, key=lambda s: s.soc)
        answer["battery_lowest"] = {"percent": round(low.soc), "at": _clock(low.start)}
    return answer


def cheapest_hours(hub: HecsCoordinator, hours: float = 2.0) -> dict[str, Any]:
    """The best time in the next day to run something that takes `hours`."""
    slots = [
        s for s in hub.data.plan.slots if s.start < dt_util.now() + _DAY and s.hours > 0
    ]
    need = max(round(hours * 2), 1)
    if len(slots) < need:
        return {"note": "There is no plan to look at yet."}

    def price(first: int) -> float:
        # Sun that would be sold anyway costs what it would have earned.
        run = slots[first : first + need]
        return sum(s.sell if s.grid_out > 0.05 else s.buy for s in run) / need

    start = min(range(len(slots) - need + 1), key=lambda i: (round(price(i), 6), i))
    run = slots[start : start + need]
    return {
        "start_at": _clock(run[0].start),
        "for_hours": need / 2,
        "price_then": round(price(start), 4),
        "price_now": _round(hub.data.price, 4),
        "on_spare_sun": all(s.grid_out > 0.05 for s in run),
    }


def yesterday(hub: HecsCoordinator) -> dict[str, Any]:
    """How the last finished day went against the best it could have been."""
    look = hub.hindsight[-1] if hub.hindsight else None
    if look is None:
        return {"note": "No finished day has been judged yet."}
    lost, score = totals(hub.hindsight)
    review = hub.review if hub.review.get("day") == look.day else {}
    return {
        "day": look.day,
        "paid_for_energy": round(look.paid, 2),
        "best_possible": round(look.perfect, 2),
        "with_no_planning": round(look.simple, 2),
        "missed_saving": round(look.lost, 2),
        "score_percent": _round(look.score, 0),
        "main_reason": review.get("text"),
        "ai_note": review.get("ai_note"),
        "ai_tip": review.get("ai_tip"),
        "days_judged": len(hub.hindsight),
        "missed_over_those_days": round(lost, 2),
        "score_over_those_days": _round(score, 0),
    }


def cars(hub: HecsCoordinator) -> dict[str, Any]:
    """Each car: where it is, how full, and what the charger is told to do."""
    if not hub.cars:
        return {"note": "No car is set up in HECS."}
    return {
        "cars": [
            {
                "name": car.name,
                "mode": car.mode,
                "battery_percent": _round(car.state.soc, 0),
                "charge_to_percent": round(car.target_soc),
                "ready_by": f"{car.ready_by:%H:%M}",
                "plugged_in": car.state.plugged,
                "at_home": car.state.home,
                "charging_kw": round(car.state.kw, 1),
                "reason": car.command.reason,
                "problem": car.problem,
            }
            for car in hub.cars.values()
        ]
    }


_DAY = timedelta(hours=24)
_HOURS = {
    # Bounded, so a model cannot ask for nan or a million hours
    vol.Optional("hours", description="How long it runs, in hours"): vol.All(
        vol.Coerce(float), vol.Range(min=0.5, max=24)
    )
}
Answer = Callable[..., dict[str, Any]]
ANSWERS: dict[str, tuple[str, str, Answer, dict[Any, Any]]] = {
    "now": (
        "HecsExplainNow",
        "Why the home battery is charging, holding, selling or running the house "
        "right now, with the price and any problem HECS sees",
        right_now,
        {},
    ),
    "plan": (
        "HecsPlanAhead",
        "What the home battery will do over the coming hours and how much sun "
        "and house use HECS expects",
        coming_up,
        {},
    ),
    "cheapest": (
        "HecsCheapestTime",
        "The cheapest time in the next 24 hours to run something, such as a "
        "dishwasher or a dryer, that takes a given number of hours",
        cheapest_hours,
        _HOURS,
    ),
    "yesterday": (
        "HecsReviewYesterday",
        "How yesterday went: what was paid for energy, the best that was "
        "possible, and the main reason for the gap",
        yesterday,
        {},
    ),
    "cars": (
        "HecsCarStatus",
        "Why a car is or is not charging, how full it is, and when it will be ready",
        cars,
        {},
    ),
}


def _hubs(hass: HomeAssistant) -> list[HecsCoordinator]:
    return [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN)]


def answer(hass: HomeAssistant, key: str, **given: Any) -> dict[str, Any]:
    """One answer for the house, or one for each house when there are several."""
    build = ANSWERS[key][2]
    hubs = _hubs(hass)
    if not hubs:
        raise HomeAssistantError("HECS is not running")
    if len(hubs) == 1:
        return build(hubs[0], **given)
    return {hub.config_entry.title: build(hub, **given) for hub in hubs}


def spoken(found: dict[str, Any]) -> str:
    """A flat sentence for an assistant with no language model behind it."""
    parts = []
    for name, value in found.items():
        if value is None or value in ("", [], {}):
            continue
        label = name.replace("_", " ")
        if isinstance(value, dict):
            parts.append(f"{label}: {spoken(value)}")
        elif isinstance(value, list):
            items = [spoken(v) if isinstance(v, dict) else str(v) for v in value]
            parts.append(f"{label}: " + "; ".join(items))
        elif isinstance(value, bool):
            parts.append(f"{label}: {'yes' if value else 'no'}")
        else:
            parts.append(f"{label}: {value}")
    return ", ".join(parts)


# ---------------------------------------------------------------- the doors


class HecsIntent(intent.IntentHandler):
    """One question, as Home Assistant's Assist knows it."""

    def __init__(self, key: str) -> None:
        """Take the name and the words from the table above."""
        self.key = key
        self.intent_type, self.description, _, self._slots = ANSWERS[key]

    @property
    def slot_schema(self) -> dict[Any, Any]:
        """The one thing a question may carry: how many hours."""
        return dict(self._slots)

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Answer in plain words. Nothing is changed."""
        slots = self.async_validate_slots(intent_obj.slots)
        given = {k: v["value"] for k, v in slots.items()}
        response = intent_obj.create_response()
        response.async_set_speech(spoken(answer(intent_obj.hass, self.key, **given)))
        return response


class HecsTool(llm.Tool):
    """One question, as a tool for a language model."""

    def __init__(self, key: str) -> None:
        """Take the name and the words from the table above."""
        self.key = key
        self.name = f"hecs_{key}"
        self.title, self.description, _, slots = ANSWERS[key]
        self.parameters = vol.Schema(slots)
        self.integration = DOMAIN
        self.annotations = llm.ToolAnnotations(
            read_only=True, destructive=False, idempotent=True, open_world=False
        )

    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:
        """Read the answer. Nothing is changed."""
        return llm.ToolResult(
            data=answer(hass, self.key, **(tool_input.tool_args or {}))
        )


class HecsAPI(llm.API):
    """The tools on their own, for an assistant that should see nothing else."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Name it so it can be picked in the assistant's settings."""
        super().__init__(hass=hass, id=DOMAIN, name="HECS energy")

    async def async_get_api_instance(
        self, llm_context: llm.LLMContext
    ) -> llm.APIInstance:
        """Hand over the tools."""
        return llm.APIInstance(
            api=self,
            api_prompt=PROMPT,
            llm_context=llm_context,
            tools=[HecsTool(key) for key in ANSWERS],
        )


@callback
def async_start(hass: HomeAssistant) -> Callable[[], None]:
    """Open both doors with the first house. Returns what closes them again."""
    state = hass.data.setdefault(DATA, {"count": 0, "close": None})
    state["count"] += 1
    if state["count"] == 1:
        for key in ANSWERS:
            intent.async_register(hass, HecsIntent(key))
        state["close"] = llm.async_register_api(hass, HecsAPI(hass))

    @callback
    def stop() -> None:
        state["count"] -= 1
        if state["count"]:
            return
        for name, *_ in ANSWERS.values():
            intent.async_remove(hass, name)
        if state["close"]:
            state["close"]()
            state["close"] = None

    return stop
