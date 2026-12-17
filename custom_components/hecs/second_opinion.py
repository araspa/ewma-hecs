"""Once a night an AI gives its own forecast. It is scored and never obeyed."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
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
        self.hub.hass.async_create_task(self.ask(tomorrow))

    async def ask(self, tomorrow: str) -> None:
        """Put the question to the AI Task entity."""
        from homeassistant.components.ai_task import (  # noqa: PLC0415
            async_generate_data,
        )

        hub = self.hub
        answer: dict[str, Any] = {}
        try:
            result = await async_generate_data(
                hub.hass,
                task_name="HECS second opinion",
                entity_id=self.entity_id,
                instructions=build_question(hub),
                structure=STRUCTURE,
            )
            answer = {
                "solar": max(float(result.data["solar_kwh"]), 0.0),
                "load": max(float(result.data["load_kwh"]), 0.0),
                "note": str(result.data["note"])[:250],
            }
        except (HomeAssistantError, KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("The AI gave no usable second opinion: %s", err)
            answer = {"note": "No answer tonight"}
        finally:
            self.asking = False
        hub.ai = {
            "day": tomorrow,
            "own_solar": hub.data.solar_tomorrow,
            "own_load": hub.data.load_tomorrow,
            **answer,
        }
        hub.save_soon()

    @callback
    def score(self) -> None:
        """Compare yesterday's opinions with what really happened."""
        hub, ai = self.hub, self.hub.ai
        yesterday = dt_util.now().date() - timedelta(days=1)
        if ai.get("day") != yesterday.isoformat() or "load" not in ai:
            return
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
        theirs = abs(ai.get("solar", 0) - pv) + abs(ai["load"] - used)
        ours = abs((ai.get("own_solar") or 0) - pv) + abs(ai["own_load"] - used)
        hub.ai_error.update(theirs / scale)
        hub.own_error.update(ours / scale)
