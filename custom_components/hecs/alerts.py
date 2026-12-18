"""Messages worth reading, and nothing else."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from . import readings
from .const import (
    ALERT_APPLIANCE,
    ALERT_BATTERY_LOW,
    ALERT_CAR,
    ALERT_HEALTH,
    ALERT_HIGH_LOAD,
    ALERT_MORNING,
    ALERT_NIGHT,
    ALERT_PANELS,
    CONF_ALERTS,
    CONF_NOTIFY,
    CONF_PRESENCE,
    CONF_QUIET_END,
    CONF_QUIET_START,
    DOMAIN,
)
from .core import ev
from .core.planner import CHARGE
from .core.tariff import parse_time
from .text import clock, money

if TYPE_CHECKING:
    from .coordinator import Data, HecsCoordinator
    from .core.appliances import Run
    from .devices import Car

_LOGGER = logging.getLogger(__name__)

TITLE = "Home energy"
PROBLEM_WAIT = timedelta(minutes=30)
PROBLEM_REPEAT = timedelta(hours=6)
HIGH_LOAD_KW = 4.0
HIGH_LOAD_WAIT = timedelta(minutes=5)
MORNING = time(7, 0)
NIGHT = time(21, 0)
PLUG_IN = time(19, 30)
DEAD_END = time(20, 45)
SPARE_SUN_KW = 1.0
SPARE_SUN_WAIT = timedelta(minutes=10)
SPARE_SUN_REPEAT = timedelta(hours=20)
SUN_ENDS = time(19, 0)


class Alerts:
    """Decides what to say, when, and to whom."""

    def __init__(self, coordinator: HecsCoordinator) -> None:
        """Read the choices."""
        options = coordinator.options
        self.hub = coordinator
        self.hass = coordinator.hass
        self.targets: list[str] = list(options.get(CONF_NOTIFY) or [])
        self.wanted = set(options.get(CONF_ALERTS) or [])
        self.quiet = (
            parse_time(options.get(CONF_QUIET_START) or "00:00"),
            parse_time(options.get(CONF_QUIET_END) or "00:00"),
        )
        self.sent: dict[str, datetime] = {}
        self.since: dict[str, datetime] = {}
        self.waiting: list[str] = []
        self.shown = ""  # the problems on screen, so a dismissed note stays away

    def start(self) -> None:
        """Listen for as long as the entry is loaded."""
        entry = self.hub.config_entry
        entry.async_on_unload(self.hub.async_add_listener(self.check))
        self.hub.run_listeners.append(self.run_finished)

    # ------------------------------------------------------------- deciding

    @callback
    def check(self) -> None:
        """Look at the house once per update."""
        if not self.hub.last_update_success:
            return
        now, data = dt_util.now(), self.hub.data
        self._health(now, data)
        if ALERT_BATTERY_LOW in self.wanted:
            self._battery_low(now, data)
        if ALERT_HIGH_LOAD in self.wanted:
            self._high_load(now, data)
        if ALERT_CAR in self.wanted:
            self._cars(now)
        if ALERT_PANELS in self.wanted and (text := data.problems.get("panels")):
            self._say(now, "panels", text, timedelta(hours=24))
        if ALERT_MORNING in self.wanted and self._at(now, MORNING):
            self._say(now, "morning", self.morning(data), timedelta(hours=20))
        if ALERT_NIGHT in self.wanted and self._at(now, NIGHT):
            self._say(now, "night", self.night(data), timedelta(hours=20))
        if self.waiting and not self._is_quiet(now):
            message, self.waiting = "\n".join(self.waiting), []
            self._deliver(message)

    @staticmethod
    def _at(now: datetime, at: time) -> bool:
        """Within ten minutes after a time of day."""
        start = datetime.combine(now.date(), at, now.tzinfo)
        return start <= now < start + timedelta(minutes=10)

    def _held(self, now: datetime, key: str, active: bool, wait: timedelta) -> bool:
        """Whether something has been true for long enough."""
        if not active:
            self.since.pop(key, None)
            return False
        return now - self.since.setdefault(key, now) >= wait

    def _health(self, now: datetime, data: Data) -> None:
        """One message for everything that is wrong."""
        lasting = [
            text
            for key, text in data.problems.items()
            if key != "panels" and self._held(now, f"problem_{key}", True, PROBLEM_WAIT)
        ]
        for key in [k for k in self.since if k.startswith("problem_")]:
            if key.removeprefix("problem_") not in data.problems:
                del self.since[key]
        text = "\n".join(f"- {t}" for t in lasting)
        if not lasting:
            persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_health")
        elif text != self.shown:
            persistent_notification.async_create(
                self.hass, text, "HECS needs a look", f"{DOMAIN}_health"
            )
        self.shown = text
        if not lasting:
            return
        if ALERT_HEALTH in self.wanted:
            self._say(now, "health", f"HECS needs a look:\n{text}", PROBLEM_REPEAT)

    def _battery_low(self, now: datetime, data: Data) -> None:
        """Warn while there is still time to do something about it."""
        sunset = get_astral_event_date(self.hass, "sunset", now.date())
        low_at = data.runs_low_at
        if sunset is None or low_at is None or data.meters.soc is None:
            return
        if not sunset - timedelta(hours=3) <= now <= sunset:
            return
        if low_at > sunset + timedelta(hours=12):
            return
        if any(s.action == CHARGE for s in data.plan.slots if s.start < low_at):
            return
        text = (
            f"The battery is at {data.meters.soc:.0f}% and should run low "
            f"around {clock(low_at)} tonight."
        )
        self._say(now, "battery_low", text, timedelta(hours=20))

    def _high_load(self, now: datetime, data: Data) -> None:
        """Something big is running in the evening on a battery that is half empty."""
        soc, load = data.meters.soc, data.load_kw
        sunset = get_astral_event_date(self.hass, "sunset", now.date())
        active = (
            soc is not None
            and soc < 50
            and load is not None
            and load > HIGH_LOAD_KW
            and not data.cheap
            and sunset is not None
            and now > sunset
        )
        if self._held(now, "high_load", active, HIGH_LOAD_WAIT):
            self._say(
                now,
                "high_load",
                f"The house is using {load:.1f} kW and the battery is at {soc:.0f}%. "
                "Is something big running that can wait?",
                timedelta(hours=4),
            )

    def _cars(self, now: datetime) -> None:
        day = timedelta(hours=20)
        for car in self.hub.cars.values():
            state, name = car.state, car.name
            charged = state.soc is not None and state.soc >= car.target_soc
            if car.control.seen_charging and charged and state.plugged:
                self._say(
                    now, f"full_{car.key}", f"{name} is at {state.soc:.0f}%.", day
                )
            if car.problem and state.plugged:
                self._say(now, f"stuck_{car.key}", f"{name}: {car.problem}.", day)
            elif car.short_kwh > 1 and state.plugged and car.mode == ev.SMART:
                self._say(
                    now,
                    f"short_{car.key}",
                    f"{name} will be about {car.short_kwh:.0f} kWh short by "
                    f"{car.ready_by:%H:%M}.",
                    day,
                )
            elif (
                state.plugged is False
                and state.home is not False
                and state.soc is not None
                and state.soc < car.target_soc - 25
                and self._at(now, PLUG_IN)
            ):
                self._say(
                    now,
                    f"plug_{car.key}",
                    f"{name} is at {state.soc:.0f}% and is not plugged in.",
                    day,
                )
            self._spare_sun(now, car)
            if self._dead_end(now, car):
                self._say(
                    now,
                    f"dead_end_{car.key}",
                    f"{name} is at {state.soc:.0f}% and only charges on spare sun. "
                    "The forecast has none for it before tomorrow night. "
                    "Switch it to smart, or charge it now.",
                    day,
                )

    def _spare_sun(self, now: datetime, car: Car) -> None:
        """Sun is being sold while a car that could take it sits unplugged."""
        state, hub = car.state, self.hub
        sold = hub.data.meters.grid_out or 0.0
        waiting = (
            state.plugged is False
            and state.home is not False
            and state.soc is not None
            and state.soc < car.target_soc - 10
            and 8 <= now.hour < 19
            and readings.on(hub.hass, hub.options.get(CONF_PRESENCE)) is not False
        )
        key = f"sun_{car.key}"
        if self._held(now, key, waiting and sold >= SPARE_SUN_KW, SPARE_SUN_WAIT):
            self._say(
                now,
                key,
                f"{car.name} is home at {state.soc:.0f}% and {sold:.1f} kW of sun is "
                "being sold. Plug it in to use it.",
                SPARE_SUN_REPEAT,
            )

    def _dead_end(self, now: datetime, car: Car) -> bool:
        """A plugged-in car on sun only, with no sun for it today or tomorrow."""
        state, hub = car.state, self.hub
        if not (
            self._at(now, DEAD_END)
            and state.plugged
            and state.home is not False
            and car.mode == ev.SOLAR
            and state.soc is not None
            and state.soc < car.target_soc - 10
            and car.command.reason != ev.FED
        ):
            return False
        # Sun mode has no leaving time, so look as far as the end of tomorrow's sun.
        until = datetime.combine(now.date() + timedelta(days=1), SUN_ENDS, now.tzinfo)
        spec = car.control.spec
        need = spec.kw(spec.min_amps if spec.adjustable else spec.max_amps)
        return bool(hub.slots) and not any(
            s.hours > 0 and (s.pv - s.load) / s.hours >= need
            for s in hub.slots
            if s.start < until
        )

    @callback
    def run_finished(self, key: str, run: Run) -> None:
        """An appliance has stopped."""
        if ALERT_APPLIANCE not in self.wanted:
            return
        name = self.hub.appliances[key][0]
        cost = money(self.hass, run.cost)
        self._say(
            dt_util.now(),
            f"run_{key}",
            f"{name} has finished. It used {run.kwh:.1f} kWh and cost {cost}.",
            timedelta(0),
        )

    # -------------------------------------------------------------- briefings

    def morning(self, data: Data) -> str:
        """What today looks like."""
        parts = []
        if data.solar_today is not None:
            parts.append(f"About {data.solar_today:.0f} kWh of sun today")
            if data.solar_tomorrow is not None:
                parts[-1] += f" and {data.solar_tomorrow:.0f} kWh tomorrow"
        if data.meters.soc is not None:
            parts.append(f"The battery is at {data.meters.soc:.0f}%")
        if data.price is not None and data.next_change:
            parts.append(
                f"Power costs {money(self.hass, data.price)} per kWh "
                f"until {clock(data.next_change)}"
            )
        coming = data.plan.next_action()
        if coming and self.hub.has_battery:
            parts.append(
                f"Next battery change: {coming.action.replace('_', ' ')} "
                f"at {clock(coming.start)}"
            )
        return ". ".join(parts) + "."

    def night(self, data: Data) -> str:
        """How today went."""
        parts = []
        if data.today:
            parts.append(f"Today cost {money(self.hass, data.today.actual)}")
            if self.hub.has_solar or self.hub.has_battery:
                saved = money(self.hass, data.today.saved_total)
                parts[-1] += f". Solar and battery saved {saved}"
        if data.meters.soc is not None:
            parts.append(f"The battery is at {data.meters.soc:.0f}%")
        parts.append(data.why)
        return ". ".join(parts) + "."

    # --------------------------------------------------------------- sending

    def _is_quiet(self, now: datetime) -> bool:
        start, end = self.quiet
        minute = now.hour * 60 + now.minute
        if start <= end:
            return start <= minute < end
        return minute >= start or minute < end

    def _say(self, now: datetime, key: str, text: str, repeat: timedelta) -> None:
        last = self.sent.get(key)
        if last is not None and now - last < repeat:
            return
        self.sent[key] = now
        if self._is_quiet(now):
            self.waiting.append(text)
        else:
            self._deliver(text)

    def _deliver(self, text: str) -> None:
        if self.targets:
            self.hass.async_create_task(self._send(text))
        else:
            persistent_notification.async_create(
                self.hass, text, TITLE, f"{DOMAIN}_message"
            )

    async def _send(self, text: str) -> None:
        for target in self.targets:
            name = target.removeprefix("notify.")
            data: dict[str, Any] = {"title": TITLE, "message": text}
            try:
                if self.hass.services.has_service("notify", name):
                    await self.hass.services.async_call(
                        "notify", name, data, blocking=True
                    )
                else:
                    await self.hass.services.async_call(
                        "notify",
                        "send_message",
                        {"entity_id": target, **data},
                        blocking=True,
                    )
            except HomeAssistantError as err:
                _LOGGER.warning("Could not notify %s: %s", target, err)
