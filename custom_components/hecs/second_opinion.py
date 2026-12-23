# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An AI gives its own forecast each evening and a note on each finished day.

Its forecast is scored against the meters. It moves nothing unless the owner
lets it, and then only after it has been the better one for a while. It never
sends anything to the inverter. Only numbers go out, plus the names of
tomorrow's calendar events when the owner chose a calendar for it.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, time, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

_LOGGER = logging.getLogger(__name__)

ASK_AT = time(20, 30)

_NUMBER = selector.NumberSelector(
    selector.NumberSelectorConfig(min=0, max=500, step="any")
)
STRUCTURE = vol.Schema(
    {
        vol.Required(
            "solar_kwh", description="Solar energy made tomorrow, in kWh"
        ): _NUMBER,
        vol.Required(
            "load_kwh", description="Energy the house uses tomorrow, in kWh"
        ): _NUMBER,
        vol.Required(
            "note", description="One plain sentence with the main reason"
        ): selector.TextSelector(),
    }
)


REVIEW = vol.Schema(
    {
        vol.Required(
            "note", description="One or two plain sentences on why the day went so"
        ): selector.TextSelector(),
        vol.Required(
            "tip",
            description="One thing the people could do differently, or empty text",
        ): selector.TextSelector(),
    }
)
MOST_EVENTS = 12
CALENDAR_WAIT_S = 20


def build_review(hub: HecsCoordinator) -> str | None:
    """The finished day in numbers, for a short note. Nothing personal goes out."""
    look = hub.hindsight[-1] if hub.hindsight else None
    review = hub.review
    if look is None or review.get("day") != look.day:
        return None
    day = dt_util.start_of_local_day(dt_util.parse_date(look.day))
    rows = hub.ledger.between(day.timestamp(), (day + timedelta(days=1)).timestamp())
    hours = [
        f"{dt_util.as_local(dt_util.utc_from_timestamp(r.ts)):%H}: sun {r.pv:.1f}, "
        f"house {r.base_load:.1f}, car {r.ev:.1f}, bought {r.grid_in:.1f}"
        + (f" at {r.price_in:.2f}" if r.price_in is not None else "")
        + f", sold {r.grid_out:.1f}"
        + (f", battery {r.soc:.0f}%" if r.soc is not None else "")
        for r in rows
        if r.complete
    ]

    def miss(value: Any, name: str) -> str:
        if not isinstance(value, int | float):
            return f"No fair comparison of the {name} forecast."
        return f"The {name} was {value:+.0%} against the morning forecast."

    return (
        "You are reviewing one finished day of a home battery system.\n"
        f"Energy paid for: {look.paid:.2f}. With perfect hindsight: "
        f"{look.perfect:.2f}. With no planning at all: {look.simple:.2f}.\n"
        f"Of the gap, {look.short:.2f} came from running short at a dear price "
        f"and {look.spare:.2f} from buying or keeping more than needed.\n"
        f"{miss(review.get('sun_miss'), 'sun')} {miss(review.get('use_miss'), 'use')}\n"
        "Each hour, in kWh and price per kWh:\n" + "\n".join(hours) + "\n"
        "Say in one or two plain sentences why the day went the way it did. "
        "Then give one tip the people in the house could act on, such as moving a "
        "load to another hour. Do not suggest buying anything. Leave the tip empty "
        "when the day was already close to the best."
    )


def _kwh(value: Any) -> float:
    """Apply the task's numeric limits even when a provider skips validation."""
    if isinstance(value, bool):
        raise TypeError("Expected kWh")
    number = float(value)
    if not isfinite(number) or not 0 <= number <= 500:
        raise ValueError("Outside the forecast range")
    return number


async def calendar_lines(hub: HecsCoordinator, entity_id: str) -> str:
    """Tomorrow's events from the one calendar the owner chose for this."""
    start = dt_util.start_of_local_day(dt_util.now().date() + timedelta(days=1))
    try:
        answer = await hub.hass.services.async_call(
            "calendar",
            "get_events",
            {
                "entity_id": entity_id,
                "start_date_time": start.isoformat(),
                "end_date_time": (start + timedelta(days=1)).isoformat(),
            },
            blocking=True,
            return_response=True,
        )
    except (HomeAssistantError, vol.Invalid, ValueError, TypeError, KeyError) as err:
        _LOGGER.debug("The calendar gave no events: %s", err)
        return ""
    found = answer.get(entity_id) if isinstance(answer, dict) else None
    listed = found.get("events") if isinstance(found, dict) else None
    events = listed if isinstance(listed, list) else []
    lines = [
        f"{str(e.get('start', ''))[11:16] or 'all day'} to "
        f"{str(e.get('end', ''))[11:16] or 'all day'}: {str(e.get('summary', ''))[:60]}"
        for e in events[:MOST_EVENTS]
        if isinstance(e, dict)
    ]
    if not lines:
        return "\nThe calendar is empty tomorrow."
    return "\nOn the calendar tomorrow:\n" + "\n".join(lines)


def build_question(hub: HecsCoordinator) -> str:
    """Only numbers go out: no names, no addresses, no entity ids."""
    now = dt_util.now()
    lines = []
    for back in range(7, 0, -1):
        day = dt_util.start_of_local_day(now.date() - timedelta(days=back))
        rows = hub.ledger.between(
            day.timestamp(), (day + timedelta(days=1)).timestamp()
        )
        good = [r for r in rows if r.complete]
        if len(good) < 20:
            continue
        temps = [r.t_out for r in good if r.t_out is not None]
        warm = f", warmest hour {max(temps):.0f} C" if temps else ""
        lines.append(
            f"{day:%A}: solar {sum(r.pv for r in good):.1f} kWh, "
            f"house {sum(r.base_load for r in good):.1f} kWh{warm}"
        )
    start = dt_util.start_of_local_day(now.date() + timedelta(days=1)).timestamp()
    ahead = [o for h in range(24) if (o := hub.forecasts.outlook(start + h * 3600))]
    weather = "unknown"
    if ahead:
        temps = [a[0] for a in ahead]
        sun = sum(a[1] for a in ahead)
        weather = (
            f"{min(temps):.0f} to {max(temps):.0f} C, "
            f"{sun:.1f} kWh of sunlight per square metre"
        )
    return (
        "You are checking a home energy forecast. Estimate tomorrow for this house.\n"
        f"Tomorrow is a {now + timedelta(days=1):%A}. Weather: {weather}.\n"
        "Recent days:\n" + "\n".join(lines) + "\n"
        f"The house computer expects {hub.data.solar_tomorrow or 0:.1f} kWh of solar "
        f"and {hub.data.load_tomorrow or 0:.1f} kWh of use. Say what you expect."
    )


class SecondOpinion:
    """Asks, remembers and scores."""

    def __init__(self, hub: HecsCoordinator, entity_id: str) -> None:
        """Set up for one AI Task entity."""
        self.hub, self.entity_id = hub, entity_id
        self.asking = False

    def start(self) -> None:
        """Listen for as long as the entry is loaded."""
        self.hub.config_entry.async_on_unload(self.hub.async_add_listener(self.check))
        self.hub.day_listeners.append(self.score)
        self.hub.day_listeners.append(self.look_back)
        # Recover a pending comparison if HA was stopped at local midnight.
        self.score()

    @callback
    def look_back(self) -> None:
        """Ask for a note on the day that just ended, when it was judged."""
        question = build_review(self.hub)
        if question:
            self.hub.config_entry.async_create_background_task(
                self.hub.hass, self.review(question), "hecs_review"
            )

    async def review(self, question: str) -> None:
        """Keep the AI's note and tip next to our own review. Nothing acts on them."""
        from homeassistant.components.ai_task import (  # noqa: PLC0415
            async_generate_data,
        )

        hub, day = self.hub, self.hub.review.get("day")
        try:
            result = await async_generate_data(
                hub.hass,
                task_name="HECS review of the day",
                entity_id=self.entity_id,
                instructions=question,
                structure=REVIEW,
            )
            note = str(result.data["note"]).strip()[:250]
            tip = str(result.data.get("tip") or "").strip()[:250]
        except (
            HomeAssistantError,
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
        ) as err:
            _LOGGER.warning("The AI gave no review of the day: %s", err)
            return
        if hub.review.get("day") != day or not note:
            return
        hub.review = {**hub.review, "ai_note": note, "ai_tip": tip or None}
        hub.save_soon()
        hub.async_update_listeners()

    @callback
    def check(self) -> None:
        """Ask once each evening."""
        now = dt_util.now()
        tomorrow = (now.date() + timedelta(days=1)).isoformat()
        if self.asking or now.time() < ASK_AT or self.hub.ai.get("day") == tomorrow:
            return
        if self.hub.data.load_tomorrow is None:
            return
        self.asking = True
        self.hub.config_entry.async_create_background_task(
            self.hub.hass, self.ask(tomorrow), "hecs_second_opinion"
        )

    async def ask(self, tomorrow: str) -> None:
        """Put the question to the AI Task entity."""
        from homeassistant.components.ai_task import (  # noqa: PLC0415
            async_generate_data,
        )

        hub = self.hub
        answer: dict[str, Any] = {}
        # Freeze the baseline before either external service can yield. A late
        # answer cannot count as an advance prediction of a day already begun.
        own_load = hub.data.load_tomorrow
        own_solar = hub.data.solar_tomorrow or 0.0

        def timely() -> bool:
            return (dt_util.now().date() + timedelta(days=1)).isoformat() == tomorrow

        try:
            if own_load is None or not timely():
                return
            question = build_question(hub)
            if hub.ai_calendar:
                try:
                    async with asyncio.timeout(CALENDAR_WAIT_S):
                        question += await calendar_lines(hub, hub.ai_calendar)
                except TimeoutError:
                    _LOGGER.debug("The calendar took too long and was left out")
                if not timely():
                    return
            result = await async_generate_data(
                hub.hass,
                task_name="HECS second opinion",
                entity_id=self.entity_id,
                instructions=question,
                structure=STRUCTURE,
            )
            answer = {
                "solar": _kwh(result.data["solar_kwh"]),
                "load": _kwh(result.data["load_kwh"]),
                "note": str(result.data["note"])[:250],
            }
        except (
            HomeAssistantError,
            KeyError,
            TypeError,
            ValueError,
            OverflowError,
            AttributeError,
            TimeoutError,
        ) as err:
            _LOGGER.warning(
                "The AI gave no usable second opinion (%s)", type(err).__name__
            )
            answer = {"note": "No answer tonight"}
        finally:
            self.asking = False
        if not timely():
            return
        hub.ai = {
            "day": tomorrow,
            "own_solar": own_solar,
            "own_load": own_load,
            **answer,
        }
        if own_load is not None and "load" in answer:
            hub.ai_pending[tomorrow] = {
                "own_solar": own_solar,
                "own_load": own_load,
                "solar": answer["solar"],
                "load": answer["load"],
            }
        hub.save_soon()

    @callback
    def score(self) -> None:
        """Compare yesterday's opinions with what really happened."""
        hub = self.hub
        yesterday = dt_util.now().date() - timedelta(days=1)
        day = yesterday.isoformat()
        ai = hub.ai_pending.pop(day, None)
        for stale in [key for key in hub.ai_pending if key < day]:
            del hub.ai_pending[stale]
        if ai is None:
            return
        hub.save_soon()
        start: datetime = dt_util.start_of_local_day(yesterday)
        rows = [
            r
            for r in hub.ledger.between(
                start.timestamp(), dt_util.start_of_local_day().timestamp()
            )
            if r.complete
        ]
        if len(rows) < 20:
            return
        pv, used = sum(r.pv for r in rows), sum(r.base_load for r in rows)
        scale = max(pv + used, 1.0)
        theirs = abs(ai["solar"] - pv) + abs(ai["load"] - used)
        ours = abs(ai["own_solar"] - pv) + abs(ai["own_load"] - used)
        # A wild guess is scored as the worst there is. It is not left out.
        hub.ai_error.update(min(theirs / scale, hub.ai_error.high))
        hub.own_error.update(min(ours / scale, hub.own_error.high))
