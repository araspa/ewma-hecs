# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Answers for a voice assistant: why the battery does what it does.

Two doors lead to the same answers. Each is registered as a Home Assistant intent
and as a tool. A language model is not offered them through plain Assist: the
owner has to pick the "HECS energy" tools for it. Those can also be all it sees
of the house.

Every answer only reads. Nothing here can change a setting or reach the inverter.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import intent, llm
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .core.hindsight import totals
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE, next_prices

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


def _plain(value: float, places: int) -> float:
    """Round. A rounding rest below zero is nothing, not minus nothing."""
    return round(value, places) + 0.0


def _round(value: float | None, places: int = 1) -> float | None:
    return None if value is None else _plain(value, places)


# ----------------------------------------------------------------- answers


def _per_kwh(hub: HecsCoordinator) -> str:
    """What a price is in, so it is not said as a bare number."""
    return f"{hub.hass.config.currency}/kWh"


def right_now(hub: HecsCoordinator) -> dict[str, Any]:
    """What the battery is doing this minute, and the reason."""
    data = hub.data
    answer: dict[str, Any] = {
        "in_control": hub.control,
        "reason": data.why,
        "price_to_buy": _round(data.price, 4),
        "price_to_sell": _round(data.sell, 4),
        "price_unit": _per_kwh(hub),
        "price_period": data.period,
        "solar_kw": _round(data.meters.pv, 2),
        "house_kw": _round(data.load_kw, 2),
        "problems": list(data.problems.values()),
    }
    if hub.has_battery:
        # A planned action is neither a meter reading nor proof the inverter obeyed.
        incoming, outgoing = data.meters.batt_in, data.meters.batt_out
        if data.ok and incoming is not None and outgoing is not None:
            net = incoming - outgoing
            answer["battery_is"] = (
                "charging" if net > 0.05 else "discharging" if net < -0.05 else "idle"
            )
            answer["net_charge_kw"] = round(net, 3)
        else:
            answer["battery_is"] = "unknown"
        answer["hecs_recommendation"] = (
            DOING.get(data.action, data.action) if data.ok else None
        )
        answer["battery_percent"] = _round(data.meters.soc, 0)
    if hub.guard.selftest.active:
        answer["note"] = "A battery control test is running."
    elif not hub.control:
        answer["note"] = "HECS is only watching. Automatic control is off."
    elif aside := hub.guard.aside(dt_util.utcnow().timestamp()):
        answer["note"] = aside
    elif hub.has_battery and hub.inverter.preset is None:
        answer["note"] = (
            "No inverter control is set up. Battery actions are advice only."
        )
    if "price" in data.problems:
        answer["price_warning"] = data.problems["price"]
    return answer


def coming_up(hub: HecsCoordinator) -> dict[str, Any]:
    """The plan for the hours ahead, as the moments where it changes."""
    slots = hub.data.plan.slots if hub.has_battery else []
    steps: list[dict[str, Any]] = []
    previous: str | None = None
    for slot in slots:
        if previous == slot.action:
            continue
        if len(steps) == MOST_STEPS:
            break
        previous = slot.action
        steps.append(
            {
                "from": _clock(slot.start),
                "planned_battery_action": DOING.get(slot.action, slot.action),
                "price_to_buy": _plain(slot.buy, 4),
                # A plan made without a level started from a guess of it.
                "battery_percent_at_slot_end": None
                if hub._planned_blind
                else round(slot.soc),
                "slot_end": _clock(_end(slot.start, slot.hours)),
            }
        )
    answer: dict[str, Any] = {
        "steps": steps,
        "solar_left_today_kwh": _round(hub.data.solar_left),
        "solar_tomorrow_kwh": _round(hub.data.solar_tomorrow),
        "house_use_tomorrow_kwh": _round(hub.data.load_tomorrow),
    }
    if slots:
        if not hub._planned_blind:
            low = min(slots, key=lambda s: s.soc)
            answer["battery_lowest"] = {
                "percent": round(low.soc),
                "at": _clock(_end(low.start, low.hours)),
            }
        answer["note"] = "This is a forecast, not a record of what the battery did."
        if (
            not hub.control
            or hub.inverter.preset is None
            or hub.guard.aside(dt_util.utcnow().timestamp())
        ):
            answer["note"] = "This is advice only. HECS is not controlling the battery."
    return answer


def _end(start: datetime, hours: float) -> datetime:
    """Use elapsed time, including a change of UTC offset."""
    return datetime.fromtimestamp(start.timestamp() + hours * 3600, UTC)


def cheapest_hours(hub: HecsCoordinator, hours: float = 2.0) -> dict[str, Any]:
    """Lowest marginal energy price over a continuous run in the next 24 hours."""
    if not isfinite(hours) or not 0.5 <= hours <= 24:
        return {"note": "Choose a duration from half an hour to 24 hours."}
    now = dt_util.utcnow().timestamp()
    stop = now + _DAY.total_seconds()
    duration = hours * 3600
    # The first slot can be short or already partly elapsed. A minimum occurs
    # when either end of the requested run coincides with a price boundary.
    spans: list[tuple[float, float, float, bool]] = []
    starts = {now, stop - duration}
    plan = hub.data.plan
    for slot, price in zip(plan.slots, next_prices(hub.slots, plan), strict=True):
        start = max(now, slot.start.timestamp())
        end = min(stop, slot.start.timestamp() + slot.hours * 3600)
        if end <= start:
            continue
        # Spare sun is sold, or lost to the selling limit or a stop of the selling.
        # More use takes the lost sun first, and that costs nothing.
        spare = slot.grid_out + slot.lost
        sun = spare > 0.05 and slot.pv > slot.load + slot.flex
        rate = price
        if sun:
            rate = 0.0 if slot.lost > 0.05 else slot.sell
        spans.append((start, end, rate, sun))
        starts.update((start, end - duration))
    best: tuple[float, float, bool] | None = None
    for start in sorted(starts):
        if start < now or start + duration > stop:
            continue
        cursor, total, sunny = start, 0.0, True
        for left, right, rate, sun in spans:
            if left > cursor + 0.001:
                break
            seconds = min(right, start + duration) - cursor
            if seconds <= 0:
                continue
            total += seconds * rate
            sunny &= sun
            cursor += seconds
        if cursor < start + duration - 0.001:
            continue
        if best is None or round(total / duration, 6) < round(best[0], 6):
            best = total / duration, start, sunny
    if best is None:
        return {"note": "There is no continuous plan covering that duration yet."}
    price, start, sunny = best
    result: dict[str, Any] = {
        "start_at": _clock(datetime.fromtimestamp(start, UTC)),
        "for_hours": hours,
        "price_then": _plain(price, 4),
        "price_now": _round(hub.data.price, 4),
        "price_unit": _per_kwh(hub),
        "on_spare_sun": sunny,
        "basis": "Estimated price per extra kWh. Spare sun is valued at what selling it would earn, and sun that would be lost is free. Appliance power is unknown.",
    }
    if "price" in hub.data.problems:
        result["price_warning"] = hub.data.problems["price"]
    return result


def yesterday(hub: HecsCoordinator) -> dict[str, Any]:
    """How the last finished day went against the best it could have been."""
    look = hub.hindsight[-1] if hub.hindsight else None
    if look is None:
        return {"note": "No finished day has been judged yet."}
    if look.day != (dt_util.now().date() - timedelta(days=1)).isoformat():
        return {"note": "No review for yesterday.", "last_reviewed_day": look.day}
    lost, score = totals(hub.hindsight)
    review = hub.review if hub.review.get("day") == look.day else {}
    return {
        "day": look.day,
        "currency": hub.hass.config.currency,
        "paid_for_energy": _plain(look.paid, 2),
        "best_possible": _plain(look.perfect, 2),
        "with_no_planning": _plain(look.simple, 2),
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
                "ready_by": car.ready_by_used(dt_util.now()),
                "plugged_in": car.state.plugged,
                "at_home": car.state.home,
                "charging_kw": round(car.state.home_kw, 1) if car.location_ok else None,
                "reason": car.command.reason,
                "problem": car.problem,
                **({"asked_to_charge": note} if (note := car.ask_note()) else {}),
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
        "What HECS plans for the battery over the coming hours and how much sun "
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
