# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Messages worth reading, and nothing else."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from . import readings, stuck_watch
from .assist import DOING
from .const import (
    ALERT_APPLIANCE,
    ALERT_BATTERY_LOW,
    ALERT_CAR,
    ALERT_HEALTH,
    ALERT_HIGH_LOAD,
    ALERT_MORNING,
    ALERT_NIGHT,
    ALERT_PANELS,
    ALERT_SUN_LOST,
    ALWAYS_ON_REPEAT_S,
    CONF_ALERTS,
    CONF_PLUG_AT,
    CONF_PRESENCE,
    CONF_REPORT_AT,
    DEFAULT_PLUG_AT,
    DOMAIN,
    PUSH_ALWAYS_ON,
    PUSH_CHEAP_END,
    PUSH_CHEAP_START,
    PUSH_PLUG_IN,
    PUSH_REPORT,
    PUSH_STALE,
    PUSH_SUN_LOST,
    SUN_LOST_AHEAD_S,
    SUN_LOST_SAY_KWH,
    TOPIC_BATTERY,
    TOPIC_CARS,
    TOPIC_LOADS,
    TOPIC_MONEY,
    TOPIC_REPORTS,
    TOPIC_SAFETY,
)
from .core import ev
from .core.planner import CHARGE, EXPORT, HOLD
from .core.savings import rows_since
from .core.tariff import parse_time
from .devices import NOT_STARTING
from .foresight import Foresight  # v2 X2
from .push import MESSAGES, TITLE
from .text import clock, money

if TYPE_CHECKING:
    from .coordinator import Data, HecsCoordinator
    from .core.appliances import Run
    from .devices import Car

_LOGGER = logging.getLogger(__name__)

PROBLEM_WAIT = timedelta(minutes=30)
PROBLEM_REPEAT = timedelta(hours=6)
ONCE = timedelta(days=3650)
# Shown in Health, never sent: panels have their own message, and a car held back
# for a phase is HECS doing its job.
QUIET = ("panels", "phase_limit")
BATTERY_GIVES_KW = 0.2  # as in core/battery_control.py: less than this is a hold
HIGH_LOAD_KW = 4.0
HIGH_LOAD_WAIT = timedelta(minutes=5)
BATTERY_LOW_OVER = timedelta(minutes=30)
CAR_OVER = timedelta(minutes=30)  # a plug or a level that flickers takes nothing away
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
        self.push = coordinator.push
        self.wanted = set(options.get(CONF_ALERTS) or [])
        self.since: dict[str, datetime] = {}
        self.shown = ""  # the problems on screen, so a dismissed note stays away
        # v2 N: the times the owner chose. A house set up before keeps the old ones.
        chosen = self.push.chosen
        self.report_at = _time(options.get(CONF_REPORT_AT), NIGHT) if chosen else NIGHT
        plug = options.get(CONF_PLUG_AT) or (DEFAULT_PLUG_AT if chosen else None)
        self.plug_at = _time(plug, PLUG_IN) if plug else PLUG_IN
        self.cheap: bool | None = None  # the cheap window as last announced
        self.gave_in: float | None = None  # when the hold began that it gave power in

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
        if ALERT_NIGHT in self.wanted and self._at(now, self.report_at):
            text = self.report(data) if self.push.chosen else self.night(data)
            self._say(now, PUSH_REPORT, text, timedelta(hours=20))
        # v2 Y2: a rise in what the house uses at rest
        if ALERT_HEALTH in self.wanted:
            self._always_on(now)
        if ALERT_SUN_LOST in self.wanted:  # v2 X2
            self._sun_lost(now, data)
        # v2 N: what only a house that chose its phone alerts hears.
        if self.push.wants(TOPIC_MONEY):
            self._cheap_window(now, data)
        if self.push.wants(TOPIC_CARS):
            self._plug_reminders(now)
        self._plugged_in()
        if self._at(now, self.report_at):
            self.push.advise(now)
        self.push.flush(now)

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
            if key not in QUIET
            and self._held(now, f"problem_{key}", True, PROBLEM_WAIT)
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
        if ALERT_HEALTH not in self.wanted:
            return
        if self.push.chosen:
            self._health_by_kind(now, data)
            return
        if lasting:
            self._say(now, "health", f"HECS needs a look:\n{text}", PROBLEM_REPEAT)

    # v2 N: one message per kind of problem, so each can be replaced and cleared.
    def _health_by_kind(self, now: datetime, data: Data) -> None:
        """A stopped reading and a battery that did not follow get their own message."""
        lasting = {
            key: text
            for key, text in data.problems.items()
            if key not in QUIET
            and self._held(now, f"problem_{key}", True, PROBLEM_WAIT)
        }
        # Asked every time, not remembered here: the message may have been
        # sent before a restart and still be on the phone.
        for key in STALE_PROBLEMS:
            if key not in data.problems:
                self.push.clear(f"{PUSH_STALE}_{key}")
        # A new order empties the problem before anything is seen, so wait
        # until the battery is seen to follow. A release, and a hold on a
        # battery at rest, count as done without any reading.
        battery = self.hub.battery
        seen = (
            battery.mode in (CHARGE, EXPORT) or battery.let_go or self._hold_seen(data)
        )
        if "inverter" not in data.problems and battery.confirmed and seen:
            self.push.clear("problem_inverter")
        for key in stuck_watch.KEYS:
            if key not in data.problems:
                self.push.clear(f"reading_{key}")
        rest = []
        for key, text in lasting.items():
            if key in TOLD_BY_GUARD:
                continue  # v2 W: guard.py sends its own message, at once
            if key.startswith("stale_") and "meters" in lasting:
                continue  # the stopped-meters message already says it
            if key in stuck_watch.KEYS:
                self.push.say(  # once for each case: cleared when it moves again
                    TOPIC_SAFETY,
                    f"reading_{key}",
                    "A reading looks stuck",
                    _sentence(text),
                    repeat=ONCE,
                )
            elif key in STALE_PROBLEMS:
                self.push.say(
                    TOPIC_SAFETY,
                    f"{PUSH_STALE}_{key}",
                    "A reading stopped",
                    _sentence(text),
                    repeat=PROBLEM_REPEAT,
                )
            elif key == "inverter":
                self.push.say(
                    TOPIC_SAFETY,
                    "problem_inverter",
                    "The battery did not follow",
                    _sentence(text),
                    critical=True,
                    repeat=PROBLEM_REPEAT,
                )
            else:
                rest.append(f"- {text}")
        if rest:
            self._say(
                now, "health", "HECS needs a look:\n" + "\n".join(rest), PROBLEM_REPEAT
            )
        else:
            self.push.clear("health")

    def _hold_seen(self, data: Data) -> bool:
        """Whether the battery gave power in this hold, and has now stopped."""
        battery, out = self.hub.battery, data.meters.batt_out
        if battery.mode != HOLD or battery.unsent or out is None:
            return False
        if out > BATTERY_GIVES_KW:
            self.gave_in = battery.since
            return False
        return self.gave_in == battery.since

    # v2 X2: sun that can be neither used, stored nor sold today.
    def _sun_lost(self, now: datetime, data: Data) -> None:
        """Say once a day, early enough to move something into those hours."""
        if self.hub._planned_blind:
            return  # room in the battery is a guess, so the loss is too
        lost = Foresight.sun_lost(data.plan, now.timestamp())
        first = lost["first"]
        # The day it was last sent is saved with the messages, so a restart
        # does not bring it a second time.
        said = self.push.sent.get(PUSH_SUN_LOST)
        if said is not None and dt_util.as_local(said).date() == now.date():
            return
        if lost["today"] < SUN_LOST_SAY_KWH:
            return
        if first is None or first - now < timedelta(seconds=SUN_LOST_AHEAD_S):
            return
        # The loss can come from a selling limit, or from HECS stopping the selling at
        # a price below zero, or from both on one day. The words hold for each.
        text = (
            f"About {lost['today']:.1f} kWh of sun will be thrown away today "
            "because selling is limited or stopped. Run something between "
            f"{lost['from']} and {lost['until']}."
        )
        self._tell(PUSH_SUN_LOST, timedelta(hours=1), text=text)

    def _battery_low(self, now: datetime, data: Data) -> None:
        """Warn while there is still time to do something about it."""
        sunset = get_astral_event_date(self.hass, "sunset", now.date())
        low_at = data.runs_low_at
        if sunset is None:
            return
        charge_first = low_at is not None and any(
            s.action == CHARGE for s in data.plan.slots if s.start < low_at
        )
        self._battery_low_over(now, data, charge_first)
        if low_at is None or data.meters.soc is None or charge_first:
            return
        if not sunset - timedelta(hours=3) <= now <= sunset:
            return
        if low_at > sunset + timedelta(hours=12):
            return
        text = (
            f"The battery is at {data.meters.soc:.0f}% and should run low "
            f"around {clock(low_at)} tonight."
        )
        self._say(now, "battery_low", text, timedelta(hours=20))

    def _battery_low_over(self, now: datetime, data: Data, charge_first: bool) -> None:
        """Take the warning away once the night it was about is safe, or past."""
        said = self.push.sent.get("battery_low")
        if said is None:
            self.since.pop("battery_low_over", None)  # the next one starts afresh
            return
        day = dt_util.as_local(said).date()
        sunset = get_astral_event_date(self.hass, "sunset", day)
        if sunset is None:
            return
        morning = sunset + timedelta(hours=12)
        # Without a level or a plan there is no forecast, which is not good news.
        known = (
            data.meters.soc is not None
            and bool(data.plan.slots)
            and not self.hub._planned_blind
        )
        low_at = data.runs_low_at
        lasts = known and (charge_first or low_at is None or low_at > morning)
        over = lasts or now > morning
        if self._held(now, "battery_low_over", over, BATTERY_LOW_OVER):
            # The repeat wait stays: a forecast that swings is not told again.
            self.push.clear("battery_low", keep_wait=True)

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
        elif (
            not active
            and soc is not None
            and load is not None
            and any(note.key == "high_load" for note in self.push.waiting)
        ):
            # Held for the quiet hours, and it is over: do not send it late.
            self.push.clear("high_load")
        over = (
            soc is not None
            and load is not None
            and (soc >= 50 or load <= HIGH_LOAD_KW or data.cheap)
        )
        if self._held(now, "high_load_over", over, HIGH_LOAD_WAIT):
            # Over, not just a pause: take the message off the phone. The repeat
            # wait stays, so a load that swings is not told again.
            self.push.clear("high_load", keep_wait=True)

    def _cars(self, now: datetime) -> None:
        day = timedelta(hours=20)
        for car in self.hub.cars.values():
            state, name = car.state, car.name
            self._car_over(now, car)
            if not state.location_ok:
                self._spare_sun(now, car)
                continue
            charged = state.soc is not None and state.soc >= car.target_soc
            # v2 W: a house that chose its topics hears these from care.py.
            told = self.push.chosen
            if car.control.seen_charging and charged and state.plugged and not told:
                self._say(
                    now, f"full_{car.key}", f"{name} is at {state.soc:.0f}%.", day
                )
            if car.problem and state.plugged:
                if not (told and car.problem == NOT_STARTING):
                    self._say(now, f"stuck_{car.key}", f"{name}: {car.problem}.", day)
            elif car.short_kwh > 1 and state.plugged and car.mode == ev.SMART:
                self._say(
                    now,
                    f"short_{car.key}",
                    f"{name} will be about {car.short_kwh:.0f} kWh short by "
                    f"{car.ready_by_used(now)}.",
                    day,
                )
            elif (
                state.plugged is False
                and state.soc is not None
                and state.soc < car.target_soc - 25
                and self._at(now, self.plug_at)
            ):
                self._say(
                    now,
                    f"{PUSH_PLUG_IN}_{car.key}",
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

    def _car_over(self, now: datetime, car: Car) -> None:
        """Take a car's messages away once what they were about is known to be over."""
        state = car.state
        level, unplugged = state.soc, state.plugged is False
        # No fault can also mean not tried yet, so it has to charge as asked too.
        charges = car.command.on is True and state.charging is True
        over = {
            "stuck": unplugged or (car.problem is None and charges),
            # An unplugged car is no less short, so that does not count here.
            "short": car.mode != ev.SMART
            or (level is not None and level >= car.target_soc),
            "dead_end": unplugged
            or car.mode != ev.SOLAR
            or (level is not None and level >= car.target_soc - 10),
        }
        for kind, done in over.items():
            key = f"{kind}_{car.key}"
            if self._held(now, f"{key}_over", done, CAR_OVER):
                # The repeat wait stays, so nothing is sent more often than before.
                self.push.clear(key, keep_wait=True)

    def _spare_sun(self, now: datetime, car: Car) -> None:
        """Sun is being sold while a car that could take it sits unplugged."""
        state, hub = car.state, self.hub
        sold = hub.data.meters.grid_out or 0.0
        waiting = (
            state.plugged is False
            and state.location_ok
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
            and state.location_ok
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

    def _always_on(self, now: datetime) -> None:
        """Once when the always-on use rises. Said again only after it fell back."""
        if text := self.hub.insight.rising_alert():
            self._tell(PUSH_ALWAYS_ON, timedelta(seconds=ALWAYS_ON_REPEAT_S), text=text)

    def _tell(self, key: str, repeat: timedelta, **values: Any) -> None:
        """A v2 message behind an alert the owner ticked in the old list.

        A house that chose topics hears it under its own topic. A house set up
        before topics hears it with its reports, as the tick asked for it.
        """
        if self.push.chosen:
            self.push.tell(key, repeat=repeat, **values)
            return
        kind = MESSAGES[key]
        self.push.say(  # titled as every message was before topics
            TOPIC_REPORTS,
            key,
            TITLE,
            kind.text.format(**values),
            critical=kind.critical,
            repeat=repeat,
        )

    @callback
    def run_finished(self, key: str, run: Run) -> None:
        """An appliance has stopped."""
        if ALERT_APPLIANCE not in self.wanted:
            return
        name = self.hub.appliances[key][0]
        cost = money(self.hass, run.cost)
        text = f"{name} has finished. It used {run.kwh:.1f} kWh and cost {cost}."
        if run.partly:  # "at least" would be wrong: a price can be below zero
            text += " HECS did not see all of it."
        self._say(dt_util.now(), f"run_{key}", text, timedelta(0))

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
        # With the price feed lost, data.price is only the fallback.
        lost = "price" in data.problems
        if data.price is not None and not lost and data.next_change:
            parts.append(
                f"Power costs {money(self.hass, data.price)} per kWh "
                f"until {clock(data.next_change)}"
            )
        coming = data.plan.next_action()
        if coming and self.hub.has_battery:
            doing = DOING.get(coming.action, coming.action)
            parts.append(f"Next battery change: {doing} at {clock(coming.start)}")
        return _sentences(parts)

    def night(self, data: Data) -> str:
        """How today went."""
        parts = []
        if data.today and data.today.days:  # no measured hour, no cost to tell
            parts.append(f"Today cost {money(self.hass, data.today.actual)}")
            if self.hub.has_solar or self.hub.has_battery:
                saved = data.today.saved_total
                if round(saved, 2) < 0:
                    cost = money(self.hass, -saved)
                    parts.append(f"Solar and battery cost {cost} more")
                else:
                    parts.append(f"Solar and battery saved {money(self.hass, saved)}")
        if data.meters.soc is not None:
            parts.append(f"The battery is at {data.meters.soc:.0f}%")
        parts.append(data.why)
        return _sentences(parts)

    # --------------------------------------------------------------- sending

    def _say(self, now: datetime, key: str, text: str, repeat: timedelta) -> None:
        """The messages from before v2, each under its topic."""
        if not text:
            return  # nothing is known, so there is nothing to say
        self.push.say(_topic(key), key, TITLE, text, repeat=repeat)

    # v2 N --------------------------------------------------- new phone alerts

    def report(self, data: Data) -> str:
        """The evening report: how today went, with the day's energy."""
        text = self.night(data)
        start = dt_util.start_of_local_day().timestamp()
        now = dt_util.now().timestamp()
        # A saved hour can start before local midnight and end after it.
        rows = rows_since(
            self.hub.ledger.between(start - 3600, now + 1),
            start,
            now,
            self.hub.tariff,
            lambda ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)),
        )
        if not rows:
            return text
        sun = sum(r.pv for r in rows)
        bought = sum(r.grid_in for r in rows)
        sold = sum(r.grid_out for r in rows)
        parts = [f"bought {bought:.1f} kWh", f"sold {sold:.1f} kWh"]
        if self.hub.has_solar:
            parts.insert(0, f"sun {sun:.1f} kWh")
        line = ", ".join(parts)
        return f"{text} Today: {line}.".lstrip()

    def _cheap_window(self, now: datetime, data: Data) -> None:
        """Say when cheap power starts and when it ends. Never at start-up."""
        if data.price is None or "price" in data.problems:
            # A lost feed leaves the fallback price: no news, and no waiting
            # time carries over it.
            self.since.pop("cheap_on", None)
            self.since.pop("cheap_off", None)
            return
        cheap = self._held(now, "cheap_on", data.cheap, CHEAP_WAIT)
        dear = self._held(now, "cheap_off", not data.cheap, CHEAP_WAIT)
        if self.cheap is None:
            self.cheap = data.cheap
            return
        price = money(self.hass, data.price)
        if cheap and not self.cheap:
            self.cheap = True
            until = self._cheap_until(now)
            ends = f" until {clock(until)}" if until else ""
            self.push.say(
                TOPIC_MONEY,
                PUSH_CHEAP_START,
                "Cheap power now",
                f"Power is cheap now: {price} per kWh{ends}. A good time for big jobs.",
                repeat=CHEAP_REPEAT,
            )
            self.push.clear(PUSH_CHEAP_END)
        elif dear and self.cheap:
            self.cheap = False
            self.push.say(
                TOPIC_MONEY,
                PUSH_CHEAP_END,
                "Cheap power has ended",
                f"Cheap power has ended. Power now costs {price} per kWh.",
                repeat=CHEAP_REPEAT,
            )
            self.push.clear(PUSH_CHEAP_START)

    def _cheap_until(self, now: datetime) -> datetime | None:
        """When the price next rises out of the cheapest fifth of the day."""
        tariff = self.hub.tariff
        rates = [tariff.import_rate(now + timedelta(minutes=30 * i)) for i in range(48)]
        low, high = min(rates), max(rates)
        limit = low + 0.2 * (high - low)
        when: datetime | None = now
        for _ in range(48):
            when = tariff.next_change(when) if when else None
            if when is None:
                return None
            if tariff.import_rate(when) > limit:
                return when
        return None

    def _plugged_in(self) -> None:
        """Take the requests to plug a car in away once it is plugged in."""
        for car in self.hub.cars.values():
            if car.state.plugged:
                # The wait is kept: a plug pulled out and in does not ask again.
                self.push.clear(f"{PUSH_PLUG_IN}_{car.key}", keep_wait=True)
                self.push.clear(f"sun_{car.key}", keep_wait=True)

    def _plug_reminders(self, now: datetime) -> None:
        """At the chosen time: a car that needs a charge tonight is not plugged in."""
        if not self._at(now, self.plug_at):
            return
        for car in self.hub.cars.values():
            state = car.state
            if not (
                state.plugged is False
                and state.location_ok
                and car.mode in PLANNED
                and state.soc is not None
                and state.soc < car.target_soc
            ):
                continue
            self.push.say(
                TOPIC_CARS,
                f"{PUSH_PLUG_IN}_{car.key}",
                "Plug the car in",
                f"{car.name} is at {state.soc:.0f}% and is not plugged in. "
                f"A charge is planned to reach {car.target_soc:.0f}% "
                f"by {car.ready_by_used(now)}.",
            )


# v2 N: which topic each message from before v2 belongs to.
STALE_PROBLEMS = ("meters", "forecast", "price", "outdoor")
# v2 W: problems guard.py tells the phone about itself as soon as they start.
TOLD_BY_GUARD = ("aside", "stale_soc", "stale_indoor")
PLANNED = (ev.CHEAP, ev.SMART, ev.NOW)
CHEAP_WAIT = timedelta(minutes=10)
CHEAP_REPEAT = timedelta(hours=3)
_TOPICS = {
    "health": TOPIC_SAFETY,
    "panels": TOPIC_SAFETY,
    "battery_low": TOPIC_BATTERY,
    "high_load": TOPIC_BATTERY,
    "run": TOPIC_LOADS,
    "morning": TOPIC_REPORTS,
    "night": TOPIC_REPORTS,
}


def _sentences(parts: list[str]) -> str:
    """The parts as sentences, each ending in one full stop. Nothing is ""."""
    return " ".join(f"{p.rstrip('.')}." for p in parts if p)


def _topic(key: str) -> str:
    """Cars have keys such as full_<car>; appliances run_<appliance>."""
    if key in _TOPICS:
        return _TOPICS[key]
    head = key.split("_", 1)[0]
    return _TOPICS.get(head, TOPIC_CARS)


def _time(value: object, default: time) -> time:
    """A saved time of day, as a time."""
    try:
        minute = parse_time(str(value)[:5]) if value else None
    except ValueError:
        minute = None
    if minute is None or minute >= 24 * 60:
        return default
    return time(minute // 60, minute % 60)


def _sentence(text: str) -> str:
    return text if text.endswith(".") else f"{text}."
