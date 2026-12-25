# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Phone alerts: how a message reaches people, and when it waits.

Every message has a topic the owner can switch off and a key. The key is also the
tag on the phone, so a newer message about the same thing replaces the older one.
Nothing here changes the house: the only services called are Home Assistant's own
notify actions and its notifications panel. That holds in Watch only too.

The other parts of HECS raise their messages with one line each, for example:

    hub.push.tell(PUSH_STEPPED_ASIDE, reason=outside.reason(ts))
    hub.push.clear(PUSH_STEPPED_ASIDE)  # when it is over

`MESSAGES` lists every key with its topic, title, words and the values it needs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.util import dt as dt_util

from .const import (
    CONF_NOTIFY,
    CONF_PUSH_TOPICS,
    CONF_QUIET_END,
    CONF_QUIET_START,
    DOMAIN,
    LEGACY_TOPICS,
    PUSH_ADVICE,
    PUSH_ALWAYS_ON,
    PUSH_BOUGHT_DEAR,
    PUSH_CAR_LIMIT_BACK,
    PUSH_CAR_LIMIT_FAILED,
    PUSH_CAR_READY,
    PUSH_CHARGER_NO_POWER,
    PUSH_DEMAND_PEAK,
    PUSH_GOAL_AT_RISK,
    PUSH_HOT_WATER,
    PUSH_LOW_WHILE_CAR,
    PUSH_NEGATIVE_PRICE,
    PUSH_POOL,
    PUSH_REPLAY,
    PUSH_SELF_TEST,
    PUSH_SLOW_CHARGE,
    PUSH_SOURCE_SILENT,
    PUSH_STEPPED_ASIDE,
    PUSH_STORM_SEEN,
    PUSH_STORM_WATCH,
    PUSH_SUN_LOST,
    PUSH_TEST,
    TOPIC_ADVICE,
    TOPIC_BATTERY,
    TOPIC_CARS,
    TOPIC_LOADS,
    TOPIC_MONEY,
    TOPIC_REPORTS,
    TOPIC_SAFETY,
    TOPICS,
)
from .core.tariff import parse_time
from .dashboard import APP_PATH
from .text import money

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator
    from .core.ledger import HourRow

_LOGGER = logging.getLogger(__name__)

TITLE = "Home energy"
URGENT_CHANNEL = "HECS urgent"
HELD = "held"  # the key of several held messages sent as one
INTEGRATION_PAGE = f"/config/integrations/integration/{DOMAIN}"
WEEK = timedelta(days=7)
DAY_S = 86400.0
# How soon the same key may be sent again, unless the caller says otherwise.
REPEAT: dict[str, timedelta] = {
    TOPIC_SAFETY: timedelta(hours=6),
    TOPIC_MONEY: timedelta(hours=3),
    TOPIC_BATTERY: timedelta(hours=20),
    TOPIC_CARS: timedelta(hours=20),
    TOPIC_LOADS: timedelta(0),
    TOPIC_REPORTS: timedelta(hours=20),
    TOPIC_ADVICE: WEEK,
}
TIP_MIN_DAYS = 7  # no advice before HECS has a week of the house's own numbers
SOLD_KWH = 10.0
EVENING_SHARE = 0.4
NIGHT_KW = 0.3


@dataclass(frozen=True)
class Kind:
    """What one message key is about, and its words."""

    topic: str
    title: str
    text: str
    critical: bool = False


# Every message the other parts of HECS raise. `{name}` style values are filled
# from the keyword arguments given to `Push.tell`.
MESSAGES: dict[str, Kind] = {
    PUSH_STEPPED_ASIDE: Kind(
        TOPIC_SAFETY,
        "HECS stepped aside",
        "HECS stopped steering the battery for now. {reason}",
        critical=True,
    ),
    PUSH_SELF_TEST: Kind(TOPIC_SAFETY, "Battery test", "{text}"),
    PUSH_STORM_WATCH: Kind(
        TOPIC_SAFETY,
        "Storm watch on",
        "HECS keeps the battery at the storm reserve. {reason}",
        critical=True,
    ),
    # v2 W: the same storm while HECS does not steer, so it promises nothing
    PUSH_STORM_SEEN: Kind(
        TOPIC_SAFETY,
        "Storm watch on",
        "HECS does not steer the battery now, so it is not kept at the storm "
        "reserve. {reason}",
        critical=True,
    ),
    PUSH_SOURCE_SILENT: Kind(
        TOPIC_SAFETY,
        "A reading stopped",
        "{name} has not reported for {hours} hours.",
    ),
    PUSH_NEGATIVE_PRICE: Kind(
        TOPIC_MONEY,
        "Power below zero",
        "Buying power costs {price} per kWh until {until}. "
        "A good time to run big things.",
    ),
    PUSH_BOUGHT_DEAR: Kind(
        TOPIC_MONEY,
        "Bought at a dear time",
        "Yesterday {kwh} kWh was bought at a dear time. "
        "Buying it at the cheapest time would have saved {saving}.",
    ),
    PUSH_DEMAND_PEAK: Kind(
        TOPIC_MONEY,
        "Close to a demand peak",
        "This half hour is heading for a new high of {kw} kW. "
        "Cars and flexible loads are paused.",
        critical=True,
    ),
    PUSH_SUN_LOST: Kind(TOPIC_MONEY, "Sun will be thrown away", "{text}"),
    PUSH_ALWAYS_ON: Kind(TOPIC_MONEY, "More is left on", "{text}"),
    PUSH_GOAL_AT_RISK: Kind(
        TOPIC_BATTERY,
        "Battery goal at risk",
        "The battery may only reach about {level} by {by}. The goal is {goal}.",
    ),
    PUSH_SLOW_CHARGE: Kind(
        TOPIC_BATTERY,
        "Battery filling slowly",
        "The battery is filling from the grid at {kw} kW. The plan expected {planned} kW.",
    ),
    PUSH_LOW_WHILE_CAR: Kind(
        TOPIC_BATTERY,
        "Battery low while a car charged",
        "The battery fell to {level} while {name} was charging.",
    ),
    PUSH_CHARGER_NO_POWER: Kind(
        TOPIC_CARS,
        "Charger has no power",
        "{name} should be charging, but the charger shows no power.",
        critical=True,
    ),
    PUSH_CAR_LIMIT_BACK: Kind(
        TOPIC_CARS, "Car limit put back", "{name}: the charge limit is back at {limit}."
    ),
    PUSH_CAR_LIMIT_FAILED: Kind(
        TOPIC_CARS,
        "Car limit not put back",
        "{name}: HECS could not put the charge limit back to {limit}. "
        "Check it in the car's own app.",
        critical=True,
    ),
    PUSH_CAR_READY: Kind(TOPIC_CARS, "Car ready", "{name} is at {level} and ready."),
    PUSH_HOT_WATER: Kind(
        TOPIC_LOADS,
        "Hot water boost",
        "{name} is heating on spare sun, up to {temp}.",
    ),
    PUSH_POOL: Kind(TOPIC_LOADS, "Pool pump", "{text}"),
    PUSH_REPLAY: Kind(TOPIC_REPORTS, "What the plan would have saved", "{text}"),
}


@dataclass(frozen=True)
class Note:
    """One message on its way."""

    topic: str
    key: str
    title: str
    text: str
    critical: bool = False
    url: str | None = None


@dataclass(frozen=True)
class Tip:
    """One piece of advice. It changes nothing in the house."""

    key: str
    title: str
    text: str
    yearly: float = 0.0


# What was sent is kept this long over a restart: longer than any repeat wait.
SENT_KEPT = timedelta(days=8)


class Push:
    """Sends messages to the chosen phones, or to Home Assistant's notifications."""

    def __init__(self, hub: HecsCoordinator) -> None:
        """Read the choices."""
        options = hub.options
        self.hub = hub
        self.hass = hub.hass
        self.targets: list[str] = list(options.get(CONF_NOTIFY) or [])
        saved = options.get(CONF_PUSH_TOPICS)
        # Set up before topics existed: hear what the old alerts said, nothing new.
        self.chosen = saved is not None
        self.topics = set(LEGACY_TOPICS if saved is None else saved) & set(TOPICS)
        self.quiet = (
            parse_time(options.get(CONF_QUIET_START) or "00:00"),
            parse_time(options.get(CONF_QUIET_END) or "00:00"),
        )
        self.sent: dict[str, datetime] = {}
        self.waiting: list[Note] = []
        self.shown: set[str] = set()  # tags on screen, so a clear has something to do
        self.carried: set[str] = set()  # keys in the combined message still true
        self.offers: dict[str, Tip] = {}  # advice offered by other parts of HECS
        self.told: set[str] = set()  # advice already given, never given again
        self.advised_at: datetime | None = None
        self.advised_key = ""  # the tip in the last advice message

    # ---------------------------------------------------------------- choosing

    def wants(self, topic: str) -> bool:
        """Whether a message the owner chose in the alerts settings may be sent."""
        return self.chosen and topic in self.topics

    def is_quiet(self, now: datetime) -> bool:
        """Within the quiet hours."""
        start, end = self.quiet
        minute = now.hour * 60 + now.minute
        if start <= end:
            return start <= minute < end
        return minute >= start or minute < end

    # ----------------------------------------------------------------- saying

    def tell(
        self,
        key: str,
        *,
        critical: bool | None = None,
        repeat: timedelta | None = None,
        part: str | None = None,
        **values: Any,
    ) -> bool:
        """Send one of the listed messages, filled with its values.

        `part` names the car, load or reading a message is about, so two of them
        each keep their own tag on the phone and one never replaces the other.
        """
        kind = MESSAGES.get(key)
        if kind is None:
            _LOGGER.warning("No words for message %s", key)
            return False
        try:
            text = kind.text.format(**values)
        except (KeyError, IndexError, ValueError):
            _LOGGER.warning("Message %s is missing a value", key)
            return False
        return self.say(
            kind.topic,
            tag(key, part),
            kind.title,
            text,
            critical=kind.critical if critical is None else critical,
            repeat=repeat,
        )

    # v2 W
    def news(self, key: str, **values: Any) -> bool:
        """A kind of message that is new in v2, as `tell` sends it.

        A house set up before topics existed hears what the old alerts said and
        nothing new, so it gets none of these.
        """
        return self.chosen and self.tell(key, **values)

    def say(
        self,
        category: str,
        key: str,
        title: str,
        text: str,
        *,
        critical: bool = False,
        repeat: timedelta | None = None,
        url: str | None = None,
    ) -> bool:
        """Send now, or after the quiet hours. Returns whether it was taken."""
        if category not in self.topics:
            return False
        now = dt_util.now()
        last = self.sent.get(key)
        wait = REPEAT.get(category, timedelta(hours=6)) if repeat is None else repeat
        if last is not None and now - last < wait:
            return False
        self.sent[key] = now
        note = Note(category, key, title, text, critical, url)
        if self.is_quiet(now) and not critical:
            self.waiting.append(note)
        else:
            self._deliver(note)
        return True

    def flush(self, now: datetime) -> None:
        """Send what waited for the quiet hours to end, as one message."""
        if not self.waiting or self.is_quiet(now):
            return
        held, self.waiting = self.waiting, []
        if len(held) == 1:
            self._deliver(held[0])
            return
        text = "\n".join(note.text for note in held)
        self.carried = {note.key for note in held}
        self._deliver(Note(held[0].topic, HELD, TITLE, text))

    def clear(
        self, key: str, *, part: str | None = None, keep_wait: bool = False
    ) -> None:
        """Take a message away again: the thing it was about is over.

        A cleared message may be told again at once, because a new car charge
        or a new storm is news. `keep_wait` is for a reading that can swing
        back and forth, like a price near zero: the repeat wait still applies.
        """
        key = tag(key, part)  # v2 W: the same tag `tell` gave it
        if not keep_wait:
            self.sent.pop(key, None)
        self.waiting = [note for note in self.waiting if note.key != key]
        self._take_down(key)
        # The combined message goes when the last thing it says is over.
        if key in self.carried:
            self.carried.discard(key)
            if not self.carried:
                self._take_down(HELD)

    def _take_down(self, key: str) -> None:
        if key not in self.shown:
            return
        self.shown.discard(key)
        persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_{key}")
        phones = [t for t in self.targets if _is_phone(t)]
        if phones:
            self.hass.async_create_task(self._clear_phones(phones, key))

    async def async_test(self) -> None:
        """A test message, sent at once: quiet hours and topics do not apply."""
        if not self.targets:
            persistent_notification.async_create(
                self.hass,
                "This is a test from HECS. No phone is chosen, so alerts show "
                "here in Home Assistant.",
                "HECS test alert",
                f"{DOMAIN}_{PUSH_TEST}",
            )
            return
        await self._send(
            Note(
                TOPIC_SAFETY,
                PUSH_TEST,
                "HECS test alert",
                "This is a test from HECS. Alerts reach this phone.",
            )
        )

    # ---------------------------------------------------------------- advice

    def tip(self, key: str, title: str, text: str, yearly: float = 0.0) -> None:
        """Offer advice for the next weekly tip. The best one not yet given wins."""
        self.offers[key] = Tip(key, title, text, yearly)

    def advise(self, now: datetime) -> bool:
        """At most one tip a week, and each tip only once."""
        if not self.wants(TOPIC_ADVICE):
            return False
        if self.advised_at is not None and now - self.advised_at < WEEK:
            return False
        tip = self._next_tip(now)
        if tip is None:
            return False
        if not self.say(
            TOPIC_ADVICE, PUSH_ADVICE, tip.title, tip.text, repeat=timedelta(0)
        ):
            return False
        self.told.add(tip.key)
        self.advised_key = tip.key
        self.advised_at = now
        return True

    def _next_tip(self, now: datetime) -> Tip | None:
        offered = sorted(
            (t for t in self.offers.values() if t.key not in self.told),
            key=lambda t: -t.yearly,
        )
        if offered:
            return offered[0]
        return next((t for t in self.house_tips(now) if t.key not in self.told), None)

    def house_tips(self, now: datetime) -> list[Tip]:
        """Advice from the house's own numbers of the last week."""
        end = now.timestamp()
        rows = [
            r for r in self.hub.ledger.between(end - 7 * DAY_S, end) if r.seconds > 0
        ]
        if len({dt_util.as_local(_when(r)).date() for r in rows}) < TIP_MIN_DAYS:
            return []
        tips: list[Tip] = []
        bought = sum(r.grid_in for r in rows)
        sold = sum(r.grid_out for r in rows)
        cost = sum(r.cost for r in rows)
        if self.hub.has_solar and sold >= SOLD_KWH:
            tips.append(
                Tip(
                    "sun_sold",
                    "Use more of your own sun",
                    f"Last week the house sold {sold:.0f} kWh of sun for "
                    f"{money(self.hass, sum(r.credit for r in rows))} and bought "
                    f"{bought:.0f} kWh for {money(self.hass, cost)}. Running the "
                    "washing machine or dishwasher in the middle of the day keeps "
                    "more of the sun at home.",
                )
            )
        evening = sum(
            r.cost for r in rows if 17 <= dt_util.as_local(_when(r)).hour < 21
        )
        if cost > 0 and evening / cost >= EVENING_SHARE:
            tips.append(
                Tip(
                    "evening_cost",
                    "The evening costs the most",
                    f"Last week {evening / cost:.0%} of what the house paid for power "
                    "was spent between 17:00 and 21:00. Moving one big job out of "
                    "those hours saves the most.",
                )
            )
        night = [
            r.base_load * 3600 / r.seconds
            for r in rows
            if dt_util.as_local(_when(r)).hour < 5 and r.seconds >= 1800
        ]
        # Cars and loads that HECS only watches are still in there, not in this figure.
        rest = self.hub.insight.baseload.watts
        if rest is not None:
            night.append(rest / 1000)
        elif self.hub.insight.watches():
            night = []  # nobody knows what the house used without them
        if night and min(night) >= NIGHT_KW:
            low = min(night)
            tips.append(
                Tip(
                    "night_use",
                    "Something is always on",
                    f"Even late at night the house never used less than {low:.1f} kW. "
                    f"That is about {low * 24 * 365:.0f} kWh a year. Look for "
                    "things that stay on all the time.",
                )
            )
        return tips

    # ---------------------------------------------------------------- storing

    def dump(self) -> dict[str, Any]:
        """What must survive a restart: the advice given, and what was sent.

        A storm or a price below zero that is still on after a restart is not
        told again, and its message can still be taken off the phone.
        """
        since = dt_util.now() - SENT_KEPT
        # A message still waiting for the quiet hours to end is lost by a restart,
        # so it is not saved as sent, nor its tip as given.
        held = {note.key for note in self.waiting}
        told, advised_at = self.told, self.advised_at
        if PUSH_ADVICE in held:
            told, advised_at = told - {self.advised_key}, None
        return {
            "told": sorted(told),
            "advised_at": advised_at.isoformat() if advised_at else None,
            "sent": {
                key: at.isoformat()
                for key, at in self.sent.items()
                if at >= since and key not in held
            },
            "shown": sorted(self.shown),
            "carried": sorted(self.carried),
        }

    def load(self, data: Any) -> None:
        """Pick up the advice already given. Anything damaged is ignored."""
        if not isinstance(data, dict):
            return
        told = data.get("told")
        if isinstance(told, list):
            self.told = {t for t in told if isinstance(t, str)}
        at = data.get("advised_at")
        when = dt_util.parse_datetime(at) if isinstance(at, str) else None
        self.advised_at = when if when and when.tzinfo else None
        sent = data.get("sent")
        if isinstance(sent, dict):
            for key, value in sent.items():
                at = dt_util.parse_datetime(value) if isinstance(value, str) else None
                if isinstance(key, str) and at is not None and at.tzinfo:
                    self.sent[key] = at
        shown = data.get("shown")
        if isinstance(shown, list):
            self.shown = {s for s in shown if isinstance(s, str)}
        carried = data.get("carried")
        if isinstance(carried, list):
            self.carried = {s for s in carried if isinstance(s, str)}

    # ---------------------------------------------------------------- sending

    @property
    def url(self) -> str:
        """Where a tap on the message goes: the HECS dashboard, else HECS itself."""
        if path := self.hass.data.get(APP_PATH):
            return path
        lovelace = self.hass.data.get("lovelace")
        boards = getattr(lovelace, "dashboards", None)
        if boards is None and isinstance(lovelace, dict):
            boards = lovelace.get("dashboards")
        for path in boards or ():
            if isinstance(path, str) and DOMAIN in path:
                return f"/{path}"
        return INTEGRATION_PAGE

    def _deliver(self, note: Note) -> None:
        if self.targets:
            self.hass.async_create_task(self._send(note))
            return
        self._note(note)

    def _note(self, note: Note) -> None:
        """The notifications panel: nothing is lost without a phone."""
        if self.chosen:
            self.shown.add(note.key)
            persistent_notification.async_create(
                self.hass, note.text, note.title, f"{DOMAIN}_{note.key}"
            )
        else:  # as before topics existed
            persistent_notification.async_create(
                self.hass, note.text, TITLE, f"{DOMAIN}_message"
            )

    def payload(self, target: str, note: Note) -> dict[str, Any]:
        """The notify data for one target. Phones get a tag, a group and a link."""
        data: dict[str, Any] = {"title": note.title, "message": note.text}
        if not _is_phone(target) or not self.chosen:  # before v2: plain messages
            return data
        url = note.url or self.url
        extra: dict[str, Any] = {
            "tag": f"{DOMAIN}_{note.key}",
            "group": f"{DOMAIN}_{note.topic}",
            "url": url,
            "clickAction": url,
        }
        if note.critical:
            extra |= {
                "push": {"interruption-level": "time-sensitive"},
                "channel": URGENT_CHANNEL,
                "importance": "high",
            }
        data["data"] = extra
        return data

    async def _send(self, note: Note) -> None:
        reached = 0
        missed: list[str] = []
        for target in self.targets:
            name = target.removeprefix("notify.")
            data = self.payload(target, note)
            try:
                if self.hass.services.has_service("notify", name):
                    await self.hass.services.async_call(
                        "notify", name, data, blocking=True
                    )
                else:
                    # An entity that is gone or away is skipped without an error.
                    state = self.hass.states.get(target)
                    await self.hass.services.async_call(
                        "notify",
                        "send_message",
                        {
                            "entity_id": target,
                            "title": data["title"],
                            "message": data["message"],
                        },
                        blocking=True,
                    )
                    if state is None or state.state == STATE_UNAVAILABLE:
                        _LOGGER.warning("Could not notify %s: it is not there", target)
                        missed.append(target)
                        continue
                reached += 1
            except Exception as err:  # one broken target must not stop the rest
                _LOGGER.warning("Could not notify %s: %s", target, err or type(err))
                missed.append(target)
        if note.key == PUSH_TEST:
            self._test_result(missed)
        if reached:
            self.shown.add(note.key)
        elif note.key != PUSH_TEST:
            self._note(note)  # every phone failed: keep it in Home Assistant

    def _test_result(self, missed: list[str]) -> None:
        """Say on screen who did not get the test: a phone that fails is silent."""
        if not missed:
            persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_{PUSH_TEST}")
            return
        persistent_notification.async_create(
            self.hass,
            f"The test alert could not reach: {', '.join(missed)}. Check Who to "
            "tell in the Phone alerts settings of HECS.",
            "HECS test alert",
            f"{DOMAIN}_{PUSH_TEST}",
        )

    async def _clear_phones(self, phones: list[str], key: str) -> None:
        for target in phones:
            try:
                await self.hass.services.async_call(
                    "notify",
                    target.removeprefix("notify."),
                    {
                        "message": "clear_notification",
                        "data": {"tag": f"{DOMAIN}_{key}"},
                    },
                    blocking=True,
                )
            except Exception as err:  # a phone that is off must not stop the rest
                _LOGGER.debug("Could not clear on %s: %s", target, err or type(err))


# v2 W
def tag(key: str, part: str | None = None) -> str:
    """The key of one message, with the car, load or reading it is about."""
    return f"{key}_{part}" if part else key


def _is_phone(target: str) -> bool:
    """The Home Assistant phone app, which understands tags and links."""
    return target.removeprefix("notify.").startswith("mobile_app_")


def _when(row: HourRow) -> datetime:
    return dt_util.utc_from_timestamp(row.ts)
