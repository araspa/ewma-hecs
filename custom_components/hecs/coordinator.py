# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The loop: read the meters, learn, plan, act, explain."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from functools import cached_property
from math import ceil
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_OFF
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import const, readings, stuck_watch
from .ai_comparison import Comparison
from .care import Care, car_mapping_conflicts
from .const import (
    CONF_AI_CALENDAR,
    CONF_AI_SEEN,
    CONF_AI_TASK,
    CONF_AI_VOTE,
    CONF_ALARMS,
    CONF_CAPACITY,
    CONF_CURRENT,
    CONF_ENTITY,
    CONF_EXPORT_LIMIT,
    CONF_EXPORT_LIMIT_ENTITY,
    CONF_GRID_BOUGHT,
    CONF_GRID_OFF,
    CONF_GRID_SENSOR,
    CONF_GRID_SOLD,
    CONF_HAS_BATTERY,
    CONF_HAS_SOLAR,
    CONF_IMPORT_LIMIT,
    CONF_INDOOR,
    CONF_INVERTER,
    CONF_INVERTER_ACTIONS,
    CONF_INVERTER_ROLES,
    CONF_LIVE_EXPORT,
    CONF_LIVE_EXTRA,
    CONF_LIVE_IMPORT,
    CONF_LOAD_POWER,
    CONF_MAX_CHARGE,
    CONF_MAX_DISCHARGE,
    CONF_MIN_SOC,
    CONF_OUTDOOR,
    CONF_PHASE_CONTROL,
    CONF_PLAN,
    CONF_PLAN_TYPE,
    CONF_PLUGGED,
    CONF_POWER,
    CONF_PRESENCE,
    CONF_ROUND_TRIP,
    CONF_SHARE_EARLY,
    CONF_SHARE_FROM,
    CONF_SHARE_FULL,
    CONF_SHORT_STEPS,
    CONF_SOLAR_STRINGS,
    CONF_SPARE_ORDER,
    CONF_STORM,
    CONF_SWITCH,
    CONF_TRACKER,
    CONF_WATCH_ONLY,
    CONF_WEAR,
    CONF_WORKDAY,
    DOMAIN,
    HORIZON_HOURS,
    HOUSE_AWAY,
    HOUSE_GUESTS,
    HOUSE_MODES,
    HOUSE_NORMAL,
    KIND_AC,
    KIND_HOT_WATER,
    KIND_POOL,
    PLAN_EVERY_S,
    PLAN_LIVE,
    SAVE_EVERY_S,
    SLOT_MINUTES,
    STALE_AFTER_S,
    STORE_INSIGHT,
    SUB_APPLIANCE,
    SUB_CAR,
    SUB_LOAD,
    SUB_PLAN,
    TICK_S,
)
from .core import ev, loads, opinion
from .core.ai_usage import AIUsage
from .core.allowance import (
    Tier,
    Use,
    Used,
    bill_import,
    dump_drawn,
    use_today,
)
from .core.appliances import ApplianceTracker, Run
from .core.battery import BatterySpec, Calibration, CapacityLearner, Margin, round_trip
from .core.battery_control import MIN_DWELL_S, BatteryControl
from .core.counter import Counter
from .core.daybook import DayBook
from .core.direction import turn_round, wrong_way
from .core.ewma import Ewma, clamp, saved_number
from .core.field import Decision, FieldTrial
from .core.flows import Flows, split
from .core.grid import GRID_OFF, GridWatch, with_reason
from .core.health import (
    DAY_HOURS,
    LEARNING,
    StringWatch,
    balance_error,
    battery_sign_ok,
    days_to_go,
    stage,
    trust,
    why_not_learned,
)
from .core.hindsight import (
    HECS_RAN,
    OTHERS_RAN,
    Hindsight,
    Trim,
    look_back,
    reason,
    remember,
)
from .core.ledger import MAX_GAP_S, HourRow, Ledger, Snapshot, dump_rows
from .core.load import MORNING_HOURS, SPLIT_HOUR, InDay, LoadModel, Skill
from .core.morning import MorningBudget, morning_budget
from .core.outlook import weather_risk
from .core.payback import Payback, payback
from .core.payback import items as payback_items
from .core.peak import PeakTarget, peak_target
from .core.planner import (
    CHARGE,
    EXPORT,
    HOLD,
    SELF_USE,
    Booking,
    Job,
    Limits,
    Plan,
    Slot,
    runs_low_at,
    schedule,
    slot_cost,
    spare_energy,
    three_days,
)
from .core.price_record import PriceRecord
from .core.replay_file import Record
from .core.rooms import RoomModels
from .core.savings import (
    Bill,
    bill,
    compare_plans,
    cost_gap,
    demand_charge,
    planned_rates,
    retimed_costs,
    row_rates,
    rows_since,
)
from .core.seasons import seasonal_comparison
from .core.shadow import Shadow
from .core.solar import SolarModel
from .core.solve import one_plan, solve
from .core.tariff import Tariff
from .core.thermal import Thermal, advise
from .core.timed import Ask
from .core.yearview import YearView, year_view
from .devices import ANSWER_WITHIN_S, CHARGING_KW, OWN_LIMIT, Car, Load
from .foresight import PAUSED, Foresight  # v2 X2
from .guard import PRICE_OLD, Guard
from .insight import Insight
from .inverters import CUSTOM, NONE, Inverter, InverterError, Request
from .link import Reading
from .links import Links
from .meters import Meters, no_export, read_meters
from .phase_control import HELD as PHASE_HELD
from .phase_control import PAUSED as PHASE_PAUSED
from .phase_control import PhaseControl
from .phases import PhaseMonitor
from .plans import company_plans
from .price_feed import (
    PriceFeed,
    amber_demand_window,
    amber_entity,
    amber_site,
)
from .prices import amber_price_missing, build_tariff, live_table, refresh_live
from .providers import NOT_ASKED, OPEN_METEO, SLOT_S, Forecasts
from .push import Push  # v2 N
from .stuck_watch import StuckWatch

_LOGGER = logging.getLogger(__name__)

OUTDOOR_MAX_AGE_S = 6 * 3600.0
ALARM = "Off while a smoke or gas alarm is on"
FULL_SOC = 98.0

type HecsConfigEntry = ConfigEntry[HecsCoordinator]

DAY_S = 86400
HISTORY = "history"  # solar provider used when no forecast is available
RELEASE_AFTER_S = 300.0
HAND_BACK = "hecs_hand_back"  # the note about a battery that was left behind
TICK_WITHIN_S = 240.0
SEND_WITHIN_S = 60.0
RELEASE_TRIES = 3
RELEASE_PAUSE_S = 2.0
START_SHOWN_S = 120.0  # a switch that has not gone on by then never took the order
SETTLE_S = 120.0  # no new battery order this soon after a start
THERMAL_STEP_S = 1800.0
SHORT_S = 300  # the shortest price period of any live tariff
SHORT_SLOTS = 120  # after this many steps the plan goes on in half hours
COMPARE_EVERY_S = 6 * 3600.0
UNUSUAL_DAY_S = 3600.0  # more time than this away or with guests spoils a day
UNCLEAR_S = 120.0  # an hour with more car power nobody can see is not learned
UNCLEAR_KEEP_S = 8 * 24 * 3600.0  # the AI is told about the last seven days
REAL_SUN = 0.01  # an hour with less than this share of a day's sun may be missing
NO_ADVICE = "It needs an indoor temperature and a weather forecast"
# Watch only: HECS hands back, once, what it started itself, then sends nothing
WATCHING_ONLY = "Watching only"
DEMAND_WINDOW = "Amber says the demand window is on, so the battery runs the house"
NO_AMBER_PRICE = (
    "There is no live price from Amber, so HECS does not buy or sell for the battery"
)
NO_SELL_PRICE = "There is no live price to sell"
NO_LIVE_SALE = "There is no live price to sell, so HECS does not sell from the battery"
NO_LIVE_BUY = "There is no live price to buy, so HECS does not sell from the battery"
DEMAND_UNKNOWN = (
    "Amber does not say whether the demand window is on, "
    "so HECS does not charge from the grid"
)
DEMAND_NO_HOLD = (
    "Amber does not say whether the demand window is on, so the battery runs the house"
)
DEMAND_SILENT = (
    "{name} does not say whether the demand window is on, so HECS starts no planned "
    "charge from the grid and does not hold the battery. Look at the Amber "
    "integration. If your plan has no demand window, disable that sensor in Home "
    "Assistant"
)
POWER_UNITS = {"W": 0.001, "kW": 1.0, "MW": 1000.0}  # to kW
HOLIDAY_KEEP_DAYS = 62  # how long a public holiday answer is kept


@dataclass
class Override:
    """Something a person asked the battery to do."""

    mode: str
    until: float
    kw: float
    target_soc: float


@dataclass
class Data:
    """Everything the entities show."""

    meters: Meters = field(default_factory=Meters)
    ok: bool = False
    plan: Plan = field(default_factory=Plan)
    peak_target: PeakTarget | None = None
    weather_risk: dict[str, float] | None = None
    load_kw: float | None = None
    base_kw: float | None = None
    spare_kw: float | None = None
    spare_share: float | None = None  # part of the battery's sun others may have
    price: float | None = None
    # Use of each daily limit on a price period today, empty without a limit.
    allowance: dict[str, Use] = field(default_factory=dict)
    sell: float | None = None
    period: str | None = None
    next_change: datetime | None = None
    cheap: bool = False
    why: str = "Starting up"
    action: str = SELF_USE
    action_charge_kw: float = 0.0
    solar_today: float | None = None
    solar_left: float | None = None
    solar_tomorrow: float | None = None
    load_tomorrow: float | None = None
    today: Bill | None = None
    month: Bill | None = None
    gap_month: float | None = None
    plans: list[tuple[str, float | None]] = field(default_factory=list)
    plans_retimed: dict[str, float | None] = field(default_factory=dict)
    plans_added: list[str] = field(default_factory=list)
    trust: int = 0
    problems: dict[str, str] = field(default_factory=dict)
    throttled: bool = False
    runs_low_at: datetime | None = None
    t_in: float | None = None
    t_out: float | None = None
    coast_hours: float | None = None
    flows: Flows | None = None
    stage: str = LEARNING
    days_to_go: int = 0
    stored_spare: float | None = None


def local(ts: float) -> datetime:
    """Local time for a timestamp."""
    return dt_util.as_local(datetime.fromtimestamp(ts, UTC))


def _hours_of(day: date) -> range:
    """The start of each hour on one local day: 23 to 25 as the clocks change."""
    start = dt_util.start_of_local_day(day).timestamp()
    end = dt_util.start_of_local_day(day + timedelta(days=1)).timestamp()
    # Hours are counted from UTC, so in some zones they start at half past.
    return range(ceil(start / 3600) * 3600, ceil(end), 3600)


def days_of_use(rows: list[HourRow]) -> int:
    """Days of use behind the plan costs, and none without one whole local day.

    Hours from parts of several days are not a full day: what the home used in the
    other hours of the day is not known.
    """
    seen = {r.ts for r in rows}
    if not any(seen.issuperset(_hours_of(d)) for d in {local(t).date() for t in seen}):
        return 0
    return max(len(rows) // 24, 1)  # a whole day can have 23 hours


def by_clock_hour(rows: list[HourRow], values: list[float]) -> dict[int, float]:
    """Average of hourly values for each hour on the clock.

    Rows are UTC hours. In Adelaide or Mumbai those start at half past, so each one
    counts for the two clock hours that it touches.
    """
    total: dict[int, float] = {}
    weight: dict[int, float] = {}
    for row, value in zip(rows, values, strict=True):
        when = local(row.ts)
        late = when.minute / 60
        for hour, share in (
            (when.hour, 1 - late),
            ((when + timedelta(hours=1)).hour, late),
        ):
            if share > 0:
                total[hour] = total.get(hour, 0.0) + value * share
                weight[hour] = weight.get(hour, 0.0) + share
    return {hour: total[hour] / weight[hour] for hour in total}


def midnight(when: datetime, days: int = 0) -> datetime:
    """Local midnight, `days` from that day. Right across clock changes."""
    return dt_util.start_of_local_day(when.date() + timedelta(days=days))


def day_hours(day: date) -> range:
    """The saved hours of a day. They are UTC hours: some zones see them half past."""
    start = dt_util.start_of_local_day(day)
    end = midnight(dt_util.as_local(start), 1).timestamp()
    return range(-int(-start.timestamp() // 3600) * 3600, int(end), 3600)


def what_failed(err: Exception) -> str:
    """An inverter's error in words. One nobody foresaw also goes to the log in full."""
    if isinstance(err, InverterError | TimeoutError):
        return str(err) or "it took too long"
    _LOGGER.error("The inverter failed in a way HECS did not expect", exc_info=err)
    return str(err) or type(err).__name__


class HecsCoordinator(DataUpdateCoordinator[Data]):
    """Runs one house."""

    config_entry: HecsConfigEntry

    def __init__(self, hass: HomeAssistant, entry: HecsConfigEntry) -> None:
        """Build the models from the settings."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=TICK_S),
            always_update=True,
        )
        o: Mapping[str, Any] = entry.options
        self.options = o
        self.has_solar = bool(o.get(CONF_HAS_SOLAR))
        self.has_battery = bool(o.get(CONF_HAS_BATTERY))
        self.rated = float(o.get(CONF_CAPACITY) or 0) if self.has_battery else 0.0

        self.store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.history_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.history"
        )
        self.days_store: Store[dict[str, Any]] = Store(
            hass, 1, f"{DOMAIN}.{entry.entry_id}.days"
        )
        self.daybook = DayBook()
        # The day and the price comparison for which the book was last read.
        self._booked: tuple[date, float] | None = None
        self.payback_items = payback_items(
            o, solar=self.has_solar, battery=self.has_battery
        )
        self.payback: dict[str, Payback] = {}
        self.year: YearView | None = None
        self.holidays: dict[date, bool] = {}
        self.tariff = build_tariff(o.get(CONF_PLAN) or {}, self.is_holiday)
        self.other_plans: list[Tariff] = []
        self.forecasts = Forecasts(hass, o)
        self.ledger = Ledger()
        self.ledger.bill_import = self._bill_import
        # What the meter's own counters say, for the energy bought and sold.
        self.counters = {CONF_GRID_BOUGHT: Counter(), CONF_GRID_SOLD: Counter()}
        self.solar = SolarModel()
        self.load_model = LoadModel()
        self.in_day = InDay()
        self.load_skill = Skill()
        self.today_ratio = 1.0
        self.thermal = Thermal()
        self.rooms = RoomModels(o.get(CONF_INDOOR))
        self.field_trial = FieldTrial()
        self.seasons: dict[str, dict[str, Any]] = {}
        self._season_day: date | None = None
        self.capacity = CapacityLearner()
        self.margin = Margin(self.rated)
        self.strings = StringWatch()
        self.battery = BatteryControl()
        self.handover = ev.Handover()
        self.share_from = float(o.get(CONF_SHARE_FROM, ev.SHARE_FROM))
        self.share_full = max(
            float(o.get(CONF_SHARE_FULL, ev.SHARE_FULL)), self.share_from
        )
        self._shared_action: str | None = None
        self.links = Links(o)
        self.stuck = StuckWatch(self)
        self._linked: Reading | None = None  # the inverter link's last answer
        self.inverter = Inverter(
            hass,
            o.get(CONF_INVERTER) or NONE,
            o.get(CONF_INVERTER_ROLES),
            o.get(CONF_INVERTER_ACTIONS),
            self.links,
        )
        self.cars: dict[str, Car] = {}
        self.loads: dict[str, Load] = {}
        self.appliances: dict[str, tuple[str, str, ApplianceTracker]] = {}
        self._read_subentries()
        self.phase_monitor = PhaseMonitor(self)
        self.phase_control = (
            PhaseControl(self) if self.options.get(CONF_PHASE_CONTROL) is True else None
        )

        # Settings people change from the dashboard. Saved, so a restart keeps them.
        self.control = False
        self.allow_grid_charge = True
        self.protect_peak = False
        self.morning_solar: set[str] = set()
        self.evening_solar: set[str] = set()
        self._morning_active: str | None = None
        self.allow_export = False
        self.reserve_soc = max(self.min_soc, 5.0)
        self.storm_soc = 80.0
        self.house = HOUSE_NORMAL

        self.override: Override | None = None
        self.data = Data()
        self.slots: list[Slot] = []
        self.bookings: dict[str, Booking] = {}
        self.last_plan: Record | None = None  # not saved: the last plan only
        self.care = Care(self)
        self.morning: dict[str, Any] = {}  # this morning's forecast, for scoring
        self.lowest_soc: float | None = None
        self.since: float | None = None  # when HECS first ran in this house
        self.live_until = 0.0  # when the own plan last had live prices
        self.ai: dict[str, Any] = {}
        self.ai_usage = AIUsage()
        self.comparison = Comparison(self)
        self.ai_invited = False
        self._offer_ai = False
        # The latest display answer changes before today's meters close.
        self.ai_pending: dict[str, dict[str, float]] = {}
        self.ai_error = Ewma(alpha=0.2, low=0.0, high=5.0)
        self.own_error = Ewma(alpha=0.2, low=0.0, high=5.0)
        self.trim = Trim()
        self.hindsight: list[Hindsight] = []
        # v2.1: the test run, HECS's own decisions played against the real days
        self.shadow = Shadow()
        self.expect: dict[str, Any] = {}  # this morning's totals, judged at night
        self.review: dict[str, Any] = {}
        self.weak_strings: list[tuple[str, float]] = []
        self.run_listeners: list[Callable[[str, Run], None]] = []
        self.day_listeners: list[Callable[[], None]] = []
        # v2 N: phone alerts. Only notifies, never changes the house.
        self.push = Push(self)
        # v2 Y2: always-on use, money insights and the replay (insight.py)
        self.insight = Insight(self)

        self._planned_at = 0.0
        self._planned_blind = False
        self._saved_at = 0.0
        self._started_kept: dict[str, Any] = {}  # as last written to the disk
        self._filed: list[dict[int, float]] = [{}, {}]  # by the last two long writes
        self._bills_at = 0.0
        self._plans_at = 0.0
        self._replan = True
        self._bad_since: float | None = None
        self._failing_since: float | None = None
        self._running_since: float | None = None
        self._day: date | None = None
        self._thermal_from: (
            tuple[float, float, str, list[tuple[float, float]], frozenset[str]] | None
        ) = None
        self._recent: deque[tuple[float, float]] = deque(maxlen=10)
        # Seconds of each saved hour in which house use could not be told apart
        self.unclear_s: dict[int, float] = {}
        self._was_unclear = False
        self._dead: list[str] = []
        self._price_seen: tuple[float, float] | None = None
        self._sell_until: datetime | None = None  # the end of the last live one
        self._no_sale = False  # Amber gives no price to sell, so nothing is sold
        self._unsub: list[CALLBACK_TYPE] = []
        self._act_lock = asyncio.Lock()
        self._closing = False
        # Switches HECS told to go off, and when each was last seen off (0: never).
        self._seen_off: dict[str, float] = {}
        self.guard = Guard(self)
        # v2 X2: smarter planning (taper, goals, demand charge, solar caution)
        self.grid = GridWatch(
            self.options.get(CONF_GRID_SENSOR), self.options.get(CONF_GRID_OFF)
        )
        self.foresight = Foresight(self)
        plan = self.options.get(CONF_PLAN) or {}
        self.price_record = (  # to show how far forecasts were out, nothing more
            PriceRecord(
                plan.get(CONF_LIVE_IMPORT),
                plan.get(CONF_LIVE_EXPORT),
                saved_number(plan.get(CONF_LIVE_EXTRA), 0.0),
            )
            if plan.get(CONF_PLAN_TYPE) == PLAN_LIVE
            else None
        )

    # ---------------------------------------------------------------- set-up

    def _read_subentries(self) -> None:
        # A load has one switch. Two devices on one switch would undo each other.
        self._mapping_conflicts = car_mapping_conflicts(
            {
                sub.subentry_id: sub.data
                if sub.subentry_type == SUB_CAR
                else {CONF_SWITCH: sub.data.get(CONF_ENTITY)}
                for sub in self.config_entry.subentries.values()
                if sub.subentry_type in (SUB_CAR, SUB_LOAD)
            }
        )
        for sub in self.config_entry.subentries.values():
            if sub.subentry_type == SUB_CAR:
                # Quarantine ambiguous mappings on upgrades as well as new setups.
                data: Mapping[str, Any] = sub.data
                if sub.subentry_id in self._mapping_conflicts:
                    data = {**data, CONF_TRACKER: ""}
                self.cars[sub.subentry_id] = Car(self.hass, sub.subentry_id, data)
            elif sub.subentry_type == SUB_LOAD:
                self.loads[sub.subentry_id] = Load(self.hass, sub.subentry_id, sub.data)
            elif sub.subentry_type == SUB_APPLIANCE:
                self.appliances[sub.subentry_id] = (
                    sub.title,
                    sub.data[CONF_POWER],
                    ApplianceTracker(),
                )
            elif sub.subentry_type == SUB_PLAN:
                self.other_plans.append(build_tariff(sub.data, self.is_holiday))

    def is_holiday(self, day: date) -> bool:
        """Whether the Workday sensor calls a weekday a day off."""
        return self.holidays.get(day, False)

    def rest_day(self, day: date) -> bool:
        """Weekend or holiday."""
        return day.weekday() >= 5 or self.is_holiday(day)

    async def async_load(self) -> bool:
        """Restore what was learned. Returns whether there was any history."""
        saved = await self.store.async_load()
        history = await self.history_store.async_load()
        saved = saved if isinstance(saved, dict) else {}
        history = history if isinstance(history, dict) else {}
        self.daybook.load(await self.days_store.async_load())

        def part(name: str) -> dict[str, Any]:
            """A saved part that holds one entry per item; the wrong shape is empty."""
            value = saved.get(name)
            return value if isinstance(value, dict) else {}

        self.ledger.load(
            history.get("rows"), history.get("kept_s"), history.get("drawn")
        )
        filed = {ts: row.seconds for ts, row in self.ledger.rows.items()}
        self._filed = [filed, filed]
        new, kept_s = Ledger(), part("new_hours").get("kept_s")
        drawn = part("new_hours").get("drawn")
        new.load(part("new_hours").get("rows"), drawn=drawn)
        # Of an hour in both files, the one that was measured for longer is the later.
        later = [r.dump() for t, r in new.rows.items() if r.seconds > filed.get(t, -1)]
        self.ledger.load(later, kept_s, drawn)
        self.ledger.rows = dict(sorted(self.ledger.rows.items()))
        self.forecasts.load(saved.get("forecasts"))
        self.solar.load(saved.get("solar"))
        self.load_model.load(saved.get("load"))
        self.in_day.load(saved.get("in_day"))
        self.load_skill.load(saved.get("load_skill"))
        self.thermal.load(saved.get("thermal"))
        self.rooms.load(saved.get("rooms"))
        self.field_trial.load(saved.get("field_trial"))
        self.phase_monitor.load(saved.get("phase_monitor"))
        self.capacity.load(saved.get("capacity"))
        self.margin.load(saved.get("margin"))
        self.strings.load(saved.get("strings"))
        self.battery.load(saved.get("battery"))
        self.ai_usage = AIUsage.load(saved.get("ai_usage"))
        self.ai_invited = bool(
            saved.get("ai_invited") or self.ai_entity or self.options.get(CONF_AI_SEEN)
        )
        self._offer_ai = bool(saved) and not self.ai_invited
        self._restore_ai(saved)
        morning = part("morning")
        tables = morning.get("tables")
        if (
            isinstance(tables, dict)
            and all(isinstance(table, dict) for table in tables.values())
            and isinstance(morning.get("total"), int | float)
        ):
            self.morning = morning
        self.trim.load(saved.get("trim"))
        looks = saved.get("hindsight")
        self.hindsight = [
            look
            for item in (looks if isinstance(looks, list) else [])
            if (look := Hindsight.restore(item))
        ]
        self.shadow = Shadow.restore(saved.get("shadow"))
        if isinstance(saved.get("expect"), dict):
            self.expect = saved["expect"]
        if isinstance(saved.get("review"), dict):
            self.review = saved["review"]
        self._restore_settings(saved.get("settings"))
        self.foresight.load(saved.get("foresight"))  # v2 X2
        self.grid.load(saved.get("grid"))
        self.stuck.load(saved.get("stuck"))
        if self.price_record:
            self.price_record.load(saved.get("price_record"))
        self._restore_events(saved.get("events"))
        since = saved.get("since")
        self.since = float(since) if isinstance(since, int | float) else None
        until = saved.get("live_until")  # not in a file of 2.1.10 or older
        self.live_until = float(until) if isinstance(until, int | float) else 0.0
        low = saved.get("lowest_soc")
        self.lowest_soc = float(low) if isinstance(low, int | float) else None
        self.unclear_s = {
            int(ts): float(seconds)
            for ts, seconds in part("unclear_s").items()
            if str(ts).isdecimal() and isinstance(seconds, int | float)
        }
        day = dt_util.parse_date(str(saved.get("day")))
        if day is not None and day <= dt_util.now().date():
            # A day that ended while HECS was down is closed by the first update,
            # which learns it and starts the loads' counts for the new day.
            self._day = day
        # The package itself imports this module, so this can not be at the top.
        from . import STOPPED  # noqa: PLC0415

        stopped = self.hass.data.get(STOPPED, {}).get(self.config_entry.entry_id)

        def restarted(key: str) -> bool:
            """Whether somebody else switched it on after HECS stopped.

            Only known while Home Assistant kept running: after a restart of that, every
            switch has a new time of change.
            """
            if stopped is None:
                return False
            old = stopped.loads.get(key)
            return old is not None and stopped._restarted(old)

        moved = set()
        for key, load in self.loads.items():
            # What HECS started and until when holds over midnight too.
            kept = part("loads").get(key)
            load.control.load(kept)
            entity_id = load.data.get(CONF_ENTITY)
            if isinstance(kept, dict) and kept.get("entity", entity_id) != entity_id:
                # Another switch, picked while HECS was down, was not started by it.
                load.control.ours, load.control.run_until = False, None
                moved.add(key)
            elif restarted(key):
                load.control.ours, load.control.run_until = False, None
            if self._day is None:
                load.control.new_day()
        for key, car in self.cars.items():
            car.restore(part("cars").get(key))
        # A reload must not turn a timed top-up into an ordinary solar
        # session with a further five-minute grace period after the deadline.
        active = saved.get("morning_active")
        if (
            self.control
            and isinstance(active, str)
            and active in self.cars
            and (
                self.cars[active].control.ours
                or self.cars[active].returning is not None  # taken back at a later read
            )
            and self.cars[active].mode in (ev.SOLAR, ev.CHEAP)
        ):
            self._morning_active = active
        self.care.adopt_orphans(saved, self.cars)  # v2
        await self._stop_old_cars(part("cars"))
        self.links.restore(saved.get("links"))  # before the first connection
        self._started_kept = self._started()
        for key, load in self.loads.items():
            load.restore_care(part("load_care").get(key))
            if key in moved:
                load.boosted.load({})  # the old tank's temperature
        for key, (_, _, tracker) in self.appliances.items():
            tracker.load(part("appliances").get(key))
        self.guard.load(saved.get("guard"))
        self.push.load(saved.get("push"))  # v2 N
        # v2 Y2: after `since`, which decides whether an old house is told the replay
        self.insight.load(saved)
        asked = saved.get("charge_asked")
        if isinstance(asked, int | float):
            # HECS does not start to buy again by itself, so say that it stopped.
            again = " Ask again if you still want it." if self.control else ""
            persistent_notification.async_create(
                self.hass,
                f"You asked HECS to charge the battery to {asked:.0f}%. That ended "
                f"when HECS restarted.{again}",
                "The battery charge has ended",
                "hecs_charge_ended",
            )
        # Before the first update and the history, which both need the right prices.
        await self._refresh_holidays(dt_util.now().date())
        return bool(self.ledger.rows)

    async def _stop_old_cars(self, rows: dict[str, Any]) -> None:
        """Stop our charge at a charger that no car has any more, or tell the owner.

        That is a car deleted or changed while HECS did not run. Its saved charge names
        the switch and sensors, and is ours by the same checks as after any restart: the
        car is at home, and nobody touched the charge since.

        A car that shares its charger with another car or load is not controlled any
        more, so it does not end its own charge either. It is stopped here too, once.
        """
        if self.watch_only:
            for item in self.cars.values():
                item.stopping = 0  # Watch only asks for no stop again
        now = dt_util.utcnow().timestamp()
        left: list[str] = []
        shared: list[str] = []  # of a car that is still there, but left alone now
        lowered: list[str] = []  # stopped, but still at the current HECS had set
        for key, row in rows.items():
            session = row.get("session") if isinstance(row, dict) else None
            if not isinstance(session, dict):
                lowered.extend(self._lowered(key, row))
                continue
            names = {f: e for f, _, e in (str(item).partition(":") for item in session)}
            place = names.get(CONF_SWITCH) or names.get(CONF_PLUGGED)
            if row.get("ours") is not True or not place:
                lowered.extend(self._lowered(key, row))
                continue
            car = self.cars.get(key) if key in self._mapping_conflicts else None
            own = (car.data.get(f) for f in (CONF_SWITCH, CONF_PLUGGED)) if car else ()
            blocked = car if place in own else None
            if blocked:
                blocked.returning = None  # this is its only stop
            elif self.care._in_use(place):
                continue
            old = Car(
                self.hass,
                key,
                {
                    **names,
                    const.CONF_NAME: blocked.name if blocked else f"the car at {place}",
                    # Its own limits are gone, so these are the widest that can be set.
                    const.CONF_MIN_AMPS: 1,
                    const.CONF_MAX_AMPS: 80,
                },
            )
            old.restore(row)
            old.read(now)
            if not old.control.ours and old.returning is None:
                lowered.extend(self._lowered(key, row))
                continue  # it has ended, or is somebody else's by now
            care, stopped = self.care, False
            if old.control.ours and CONF_SWITCH in names and not self.watch_only:
                stopped = await care._let_go(old.name, care._stop_car(now, old))
                await care._guarded(f"current {old.key}", care._own_current(now, old))
            if blocked:
                if not stopped or care._current_left(old):
                    shared.append(old.name)
            elif not stopped:
                left.append(old.name)
            elif care._current_left(old):
                lowered.append(old.name)
        self.care._tell_left(lowered)
        if left:
            persistent_notification.async_create(
                self.hass,
                f"You deleted or changed {', '.join(left)} in HECS while HECS was "
                "charging it. HECS did not stop that charge. Please check that it is "
                "off.",
                "Check what was left charging",
                "hecs_left_charging",
            )
        if shared:
            persistent_notification.async_create(
                self.hass,
                f"HECS was charging {', '.join(shared)}, but another car or load in "
                "HECS uses the same switch or sensors. So HECS does not control this "
                "charger any more, and it could not undo what it had started there. "
                "Please check that it is off, and that its charging current is set as "
                "you want it.",
                "Check what was left charging",
                "hecs_shared_charging",
            )

    def _lowered(self, key: str, row: Any) -> list[str]:
        """A charger that no car has any more, still at a current that HECS had set.

        Its charge had ended already, so HECS only names it and sends it nothing.
        """
        current = row.get("current") if isinstance(row, dict) else None
        if not isinstance(current, str) or self.care._in_use(current):
            return []
        name = f"the car at {current}"
        old = Car(self.hass, key, {const.CONF_NAME: name, const.CONF_CURRENT: current})
        old._owe(row)
        return [name] if old.owes_current else []

    def _dump(self) -> dict[str, Any]:
        # What the long file may lack. Home Assistant only logs a write that failed,
        # so an hour stays here until the long file was written twice with it.
        filed, ledger = self._filed[0], self.ledger
        rows = {t: r for t, r in ledger.rows.items() if filed.get(t) != r.seconds}
        new = Ledger(rows=rows, kept_s=ledger.kept_s, live_s=ledger.live_s)
        drawn = {t: ledger.drawn[t] for t in rows if t in ledger.drawn}
        # Also an old switch that is still to be turned off, by the name of its entity.
        loads = self.loads | {item.load.key: item.load for item in self.care.left}
        return {
            "new_hours": {
                "rows": new.dump(),
                "kept_s": new.dump_kept(),
                **({"drawn": dump_drawn(drawn)} if drawn else {}),
            },
            "day": self._day.isoformat() if self._day else None,
            "settings": self._settings(),
            "events": [
                [start.isoformat(), end.isoformat(), price]
                for start, end, price in self.tariff.events
            ],
            "forecasts": self.forecasts.dump(),
            "solar": self.solar.dump(),
            "load": self.load_model.dump(),
            "in_day": self.in_day.dump(),
            "load_skill": self.load_skill.dump(),
            "thermal": self.thermal.dump(),
            "rooms": self.rooms.dump(),
            "field_trial": self.field_trial.dump(),
            "phase_monitor": self.phase_monitor.dump(),
            "capacity": self.capacity.dump(),
            "margin": self.margin.dump(),
            "strings": self.strings.dump(),
            "battery": self.battery.dump(),
            "ai": self.ai,
            "ai_invited": self.ai_invited,
            "ai_usage": self.ai_usage.dump(),
            "ai_comparison": self.comparison.dump(),
            "ai_source": [self.ai_entity, self.ai_calendar],
            "ai_pending": self.ai_pending,
            "ai_error": self.ai_error.dump(),
            "own_error": self.own_error.dump(),
            "morning": self.morning,
            "trim": self.trim.dump(),
            "hindsight": [look.dump() for look in self.hindsight],
            "shadow": self.shadow.dump(),
            "expect": self.expect,
            "review": self.review,
            "lowest_soc": self.lowest_soc,
            "unclear_s": {str(ts): s for ts, s in self.unclear_s.items()},
            "since": self.since,
            "live_until": self.live_until,
            "loads": {
                k: {**v.control.dump(), "entity": v.data.get(CONF_ENTITY)}
                for k, v in loads.items()
            },
            "cars": {k: v.dump() for k, v in self.cars.items()},
            "morning_active": self._morning_active,
            "load_care": {k: v.dump_care() for k, v in loads.items()},
            "appliances": {k: v[2].dump() for k, v in self.appliances.items()},
            "guard": self.guard.dump(),
            "links": self.links.kept(),  # the owner's, to give back after a hold
            "limit_orphans": [list(o) for o in self.care.orphans],  # v2
            "push": self.push.dump(),  # v2 N
            STORE_INSIGHT: self.insight.dump(),  # v2 Y2
            "foresight": self.foresight.dump(),  # v2 X2
            "grid": self.grid.dump(),
            "stuck": self.stuck.dump(),
            "price_record": self.price_record and self.price_record.dump(),
            "charge_asked": self.override.target_soc if self.override else None,
        }

    def _settings(self) -> dict[str, Any]:
        """What people chose on the dashboard."""
        return {
            "control": self.control,
            "grid_charge": self.allow_grid_charge,
            "protect_peak": self.protect_peak,
            ("morning_preview" if self.watch_only else "morning_solar"): sorted(
                self.morning_solar
            ),
            ("evening_preview" if self.watch_only else "evening_solar"): sorted(
                self.evening_solar
            ),
            "export": self.allow_export,
            "reserve": self.reserve_soc,
            "storm": self.storm_soc,
            "house": self.house,
            "cars": {
                k: [c.before or c.mode, c.target_soc, c.ready_by.isoformat()]
                for k, c in self.cars.items()
            },
            "loads": {k: v.mode for k, v in self.loads.items()},
            "car_grid": {k: [c.grid_soc, c.set_grid_soc] for k, c in self.cars.items()},
            "foresight": self.foresight.settings(),  # v2 X2
        }

    def _restore_settings(self, data: Any) -> None:
        if not isinstance(data, dict):
            return
        self.control = data.get("control") is True and not self.watch_only
        self.allow_grid_charge = data.get("grid_charge") is not False
        self.protect_peak = data.get("protect_peak") is True
        evening = data.get("evening_preview" if self.watch_only else "evening_solar")
        if isinstance(evening, list):
            self.evening_solar = {
                k for k in evening if isinstance(k, str) and k in self.cars
            }
        allowed = data.get("morning_preview" if self.watch_only else "morning_solar")
        if isinstance(allowed, list):
            self.morning_solar = {
                k for k in allowed if isinstance(k, str) and k in self.cars
            }
        self.allow_export = data.get("export") is True
        for field_name, key in (("reserve_soc", "reserve"), ("storm_soc", "storm")):
            value = data.get(key)
            if isinstance(value, int | float):
                setattr(self, field_name, clamp(float(value), 5, 100))
        if data.get("house") in HOUSE_MODES:
            self.house = data["house"]
        for key, car in self.cars.items():
            try:
                mode, target, ready = data["cars"][key]
                wish = clamp(float(target), 20, 100), time.fromisoformat(ready)
            except (KeyError, TypeError, ValueError):
                continue  # a new car, or a damaged file
            if mode in ev.MODES:
                car.mode = mode
                car.target_soc, car.ready_by = wish
        for key, car in self.cars.items():
            try:
                grid, chosen = data["car_grid"][key]
                grid = clamp(float(grid), 20, 100)
            except (KeyError, TypeError, ValueError):
                continue  # nothing saved yet
            if chosen == car.set_grid_soc:  # a new setting in the car's options wins
                car.grid_soc = grid
        modes = data.get("loads")
        for key, load in self.loads.items():
            mode = modes.get(key) if isinstance(modes, dict) else None
            if mode in loads.MODES and load.controllable:
                load.mode = mode
        self.foresight.restore_settings(data.get("foresight"))  # v2 X2

    def _restore_events(self, data: Any) -> None:
        """Special prices that are not over yet."""
        for item in data if isinstance(data, list) else ():
            if (
                not isinstance(item, list)
                or len(item) != 3
                or not all(isinstance(x, str) for x in item[:2])
                or isinstance(item[2], bool)
            ):
                continue
            try:
                start, end = (dt_util.parse_datetime(x) for x in item[:2])
                price = float(item[2])
                if not (
                    start and end and start.tzinfo and end.tzinfo and -5 <= price <= 50
                ):
                    continue
                start, end = start.astimezone(UTC), end.astimezone(UTC)
            except (TypeError, ValueError, OverflowError):
                continue
            if start < end and end > dt_util.utcnow():
                self.tariff.events.append((start, end, price))

    @callback
    def forget_bills(self) -> None:
        """Work the money out again on the next update."""
        self._bills_at = self._plans_at = 0.0

    @callback
    def save_soon(self) -> None:
        """Save shortly, after somebody changed a setting."""
        self.store.async_delay_save(self._dump, 5)

    async def async_save(self) -> None:
        """Write everything learned to disk."""
        await self.store.async_save(self._dump())
        # The long file is megabytes and its past does not change. To spare the disk
        # it waits for a day of new hours, which the other file holds until then.
        rows = list(self.ledger.rows.values())
        hours = {row.ts: row.seconds for row in rows}
        new = sum(self._filed[1].get(ts) != seconds for ts, seconds in hours.items())
        if new < 24 and not self._closing:
            return
        # A year of hours takes a moment, so not on the main loop.
        kept_s = self.ledger.dump_kept()
        drawn = dump_drawn(self.ledger.drawn)
        saved = await self.hass.async_add_executor_job(dump_rows, rows)
        await self.history_store.async_save(
            {"rows": saved, "kept_s": kept_s, **({"drawn": drawn} if drawn else {})}
        )
        self._filed = [self._filed[1], hours]

    def _started(self) -> dict[str, Any]:
        """What HECS switched on, with all it takes to know it again after a restart."""
        started: dict[str, Any] = {
            key: load.control.run_until
            for key, load in self.loads.items()
            if load.control.ours
        }
        for key, car in self.cars.items():
            if car.control.ours:
                kept = car.dump()
                amps = kept["applied_amps"], kept["ordered_amps"]
                started[key] = kept["session"], *amps
        started["links"] = self.links.kept()  # what an order replaced
        return started

    async def _keep_started(self) -> None:
        """Write down a start or a stop at once: a power cut gives no warning."""
        started = self._started()
        if started != self._started_kept:
            self._started_kept = started
            await self.store.async_save(self._dump())

    async def async_close(self) -> None:
        """Hand the battery back and save. Runs on stop, reload and removal."""
        if self._closing:
            return
        self._closing = True
        async with self._act_lock:
            if self.battery.owned and not self._given_back():
                await self._hand_back()
            await self._last_step(self.guard.async_close())
        await self._last_step(self.links.async_close())
        await self._last_step(self.async_save())

    async def _last_step(self, step: Awaitable[None]) -> None:
        """One step of closing. An error in it must not stop the ones after it."""
        try:
            await step
        except Exception:
            _LOGGER.exception("One step of stopping HECS failed")

    def _given_back(self) -> bool:
        """Whether the battery was given back before, and no order may follow that.

        The last order has to be a release that arrived. After it, a mode that somebody
        else chose is theirs, also at the next start. Watch only gives back just once.
        """
        battery = self.battery
        if battery.mode != SELF_USE or battery.unsent:
            return False
        if self.guard.taken_over():
            battery.owned = False
            return True
        return self.watch_only

    async def _hand_back(self) -> None:
        """Give the battery back for good. Nobody is there to try again later."""
        problem = ""
        for attempt in range(RELEASE_TRIES):
            if attempt:
                await asyncio.sleep(RELEASE_PAUSE_S)
            try:
                async with asyncio.timeout(SEND_WITHIN_S / RELEASE_TRIES):
                    await self.inverter.send(self._request(SELF_USE, 0.0, 100.0))
            except Exception as err:  # whatever it was, the battery is still ours
                problem = what_failed(err)
                continue
            # A charge or a sale shows on the meters. So the next start looks, and
            # only sends this again when the battery took it but did not stop.
            going = self.battery.mode in (CHARGE, EXPORT) or self.battery.forced
            m = self.data.meters
            if None in (m.batt_in, m.batt_out, m.grid_in, m.grid_out):
                # Still owed from before, and without meters nobody saw it work.
                going = going or self.battery.mode == SELF_USE
            now = dt_util.utcnow().timestamp()
            self.battery.owned = going and self.guard.aside(now) is None
            self.battery.mode = SELF_USE
            self.battery.unsent = False  # it arrived, whatever failed before
            persistent_notification.async_dismiss(self.hass, HAND_BACK)
            return
        _LOGGER.warning("Could not hand the battery back: %s", problem)
        persistent_notification.async_create(
            self.hass,
            "HECS stopped, but could not put the battery back to normal "
            f"({problem}). Please set the inverter to self-use in its own app.",
            title="Check your battery",
            notification_id=HAND_BACK,
        )

    async def async_stop_devices(self) -> None:
        """Stop the cars and loads that HECS started. For when it will not be back."""
        await self.async_close()  # first, so an update under way starts nothing after
        now = dt_util.utcnow().timestamp()
        self._cancel_requests()
        self._morning_active = None
        care = self.care

        # Deleted some time after it was disabled: a start since then is not HECS's.
        for car in self.cars.values():
            if self._restarted(car):
                car.stopping = 0
        for load in self.loads.values():
            if load.command.on is False and self._restarted(load):
                load.control.ours = False
        # Noted first: a car that was told to stop does not count as ours any more.
        started = {
            key
            for key, car in self.cars.items()
            if car.control.ours or car.stopping or car.returning is not None
        }
        # All at once, each with its own time limit: one that hangs delays no other.
        stopped = await asyncio.gather(
            *(care._let_go(c.name, care._stop_car(now, c)) for c in self.cars.values()),
            *(
                care._let_go(x.name, care._stop_load(now, x))
                for x in self.loads.values()
            ),
        )
        devices: list[Car | Load] = [*self.cars.values(), *self.loads.values()]
        for device in devices:
            self._follow_stop(device)
        await self._last_step(care.act(now, local(now), stopping=True))
        for load in self.loads.values():
            load.read()
            if load.command.on is False and load.is_on is False:
                # Off as HECS asked, so a later start is somebody else's.
                load.control.ours = False
            elif load.command.on is None and load.control.ours:
                # Out of reach, or its start does not show yet, so there was no order to
                # give. It is owed all the same, and one seen off after that was started
                # by somebody else.
                load.command = replace(load.command, on=False)
                entity_id = load.data.get(CONF_ENTITY)
                if entity_id in self._seen_off:
                    self._seen_off[entity_id] = 0.0  # from before HECS started it
                self._follow_stop(load)
        for key, car in self.cars.items():
            if car.sent_at == now and car.problem is None:
                started.discard(key)  # it took the order, also when asked once more
                if not car.data.get(CONF_SWITCH):
                    # No switch shows who starts it next, so that charge is not ours.
                    car.stopping = 0
        started |= {key for key, load in self.loads.items() if load.control.ours}
        left = [
            device.name
            for device, done in zip(devices, stopped, strict=True)
            if device.key in started and not done
        ]
        still_on = "hecs_still_on"  # a note about what was deleted before stays
        persistent_notification.async_dismiss(self.hass, still_on)
        if left:
            persistent_notification.async_create(
                self.hass,
                f"HECS stopped, but could not switch off {', '.join(left)}. "
                "Please check that it is off.",
                "Check what was left on",
                still_on,
            )
        await self._last_step(self.async_save())  # with what was just stopped

    # --------------------------------------------------------------- reading

    def _throttled(self, m: Meters) -> bool:
        """Whether the panels could make more than they are allowed to."""
        o = self.options
        limited = (
            o.get(CONF_EXPORT_LIMIT) is not None
            or o.get(CONF_EXPORT_LIMIT_ENTITY)
            or no_export(o)
        )
        # HECS itself holds the panels back while it has stopped selling at a loss,
        # and until the owner's limit is really back.
        curtail = self.guard.curtail
        stopped = curtail.active or curtail.pending is not None
        if not self.has_solar or not (limited or stopped):
            return False
        if m.pv is None:
            return False
        # This little is weak sun or the dark, unless it is what the house asks for:
        # then the panels carry more than half of it, and may be able to do far more.
        if m.pv < 0.1 and (m.load is None or m.load >= 2 * m.pv):
            return False
        full = m.soc is None or m.soc >= 97
        most = o.get(CONF_MAX_CHARGE)
        full = full or (m.batt_in or 0) >= 0.95 * float(1e9 if most is None else most)
        # A house that sells nothing and buys power, or takes it from the battery,
        # already uses all the panels give.
        sold = m.grid_out is None or m.grid_out >= 0.2
        if not sold and max(m.grid_in or 0.0, m.batt_out or 0.0) >= 0.2:
            return False
        if stopped:
            return full
        if self._export_limit_unknown:
            # It may be any limit, also none sold at all. Only a house that buys power
            # shows that the panels already give what they can.
            return full and (m.grid_in or 0.0) < 0.2
        # The limit now: a flexible-export sensor can lower it through the day.
        return full and (m.grid_out or 0.0) >= self.export_limit - 0.2

    def calibration(self) -> Calibration:
        """Cross-check usable energy in both directions before using learned values."""
        return self.capacity.calibration(
            self.rated, float(self.options.get(CONF_ROUND_TRIP) or 90) / 100
        )

    def battery_spec(self) -> BatterySpec:
        """The battery with its measured size, once that has been confirmed."""
        o = self.options
        calibration = self.calibration()
        return BatterySpec(
            capacity=calibration.planning_capacity,
            max_charge=float(o.get(CONF_MAX_CHARGE) or 3),
            max_discharge=float(o.get(CONF_MAX_DISCHARGE) or 3),
            min_soc=self.min_soc,
            round_trip=calibration.planning_round_trip,
        )

    @property
    def min_soc(self) -> float:
        """The owner's lowest battery level. 0 is a real choice, not a blank."""
        value = self.options.get(CONF_MIN_SOC)
        return 10.0 if value is None else float(value)

    @property
    def watch_only(self) -> bool:
        """Monitoring mode: HECS measures, plans and scores, and controls nothing.

        The one exception is a hand back, once, of anything HECS itself started
        while it was in control, so that nothing stays forced.
        """
        return bool(self.options.get(CONF_WATCH_ONLY))

    @property
    def storm(self) -> bool:
        """Whether a storm warning is on, or the storm watch found one."""
        return self.storm_switch or self.guard.storm_on()

    @property
    def storm_switch(self) -> bool:
        """Whether the owner's own storm warning entity is on."""
        return bool(readings.on(self.hass, self.options.get(CONF_STORM)))

    @property
    def import_limit(self) -> float:
        """Main breaker limit in kW."""
        return float(self.options.get(CONF_IMPORT_LIMIT) or 100)

    @property
    def export_limit(self) -> float:
        """Most the house may send to the grid now, in kW.

        Networks with flexible exports change the limit through the day. A sensor
        that follows it wins over the fixed number while it reads. A sensor that
        does not read, with no fixed number behind it, is not "no limit": see
        `_export_limit_unknown`.
        """
        if no_export(self.options):
            return 0.0
        fixed = self.options.get(CONF_EXPORT_LIMIT)
        live = self._export_limit_now()
        if live is not None:
            return live if fixed is None else min(live, float(fixed))
        return 100.0 if fixed is None else float(fixed)

    def _export_limit_now(self) -> float | None:
        """The flexible-export limit in kW, or None to use the fixed number.

        Only a reading in W, kW or MW counts. A percentage or a bare number could
        mean anything, so it is left out and Health says why.
        """
        entity_id = self.options.get(CONF_EXPORT_LIMIT_ENTITY)
        value = readings.number(self.hass, entity_id)
        if not entity_id or value is None or value < 0:
            return None
        scale = POWER_UNITS.get(self._export_limit_unit() or "")
        return None if scale is None else value * scale

    @property
    def _export_limit_unknown(self) -> bool:
        """There is a limit, but nothing says how much. The battery does not sell."""
        return (
            bool(self.options.get(CONF_EXPORT_LIMIT_ENTITY))
            and self.options.get(CONF_EXPORT_LIMIT) is None
            and self._export_limit_now() is None
        )

    def _export_limit_unit(self) -> str | None:
        """The unit the export-limit sensor reports in, if it has one."""
        entity_id = self.options.get(CONF_EXPORT_LIMIT_ENTITY)
        state = self.hass.states.get(entity_id) if entity_id else None
        unit = state.attributes.get("unit_of_measurement") if state else None
        return str(unit) if unit else None

    def backup_hours(self) -> float | None:
        """How long the battery would carry the house at the use right now.

        Cars, and loads HECS can switch other than air-con, are left out: they can
        wait for the power to come back.
        """
        soc, kw = self.data.meters.soc, self.data.base_kw
        if not self.has_battery or soc is None or kw is None:
            return None
        spec = self.battery_spec()
        kwh = max(soc - spec.min_soc, 0.0) / 100 * spec.capacity * spec.one_way
        return round(kwh / max(kw, 0.2), 1)

    def limits(self) -> Limits:
        """What the planner may use right now."""
        inverter = self.inverter
        # Watch-only still plans as if it could act, so the advice is worth reading.
        none = inverter.preset is None
        return Limits(
            import_kw=self.import_limit,
            export_kw=self.export_limit,
            allow_grid_charge=self.allow_grid_charge and (none or inverter.can(CHARGE)),
            allow_export=self.allow_export
            and not no_export(self.options)
            and inverter.can(EXPORT)
            and not self._export_limit_unknown,
            allow_hold=none or inverter.can(HOLD),
            wear=float(self.options.get(CONF_WEAR) or 0),
            reserve_soc=self.reserve_soc,
            storm_soc=self.storm_soc if self.storm else 0.0,
        )

    # --------------------------------------------------------------- the loop

    async def _async_update_data(self) -> Data:
        now = dt_util.utcnow().timestamp()
        try:
            async with asyncio.timeout(TICK_WITHIN_S):
                data = await self._tick(now)
        except Exception:
            await self._tick_failed(now)
            raise
        self._failing_since = None
        return data

    async def _tick_failed(self, now: float) -> None:
        """Let go of everything when updates keep failing, whatever the reason."""
        if self._failing_since is None:
            self._failing_since = now
        later = dt_util.utcnow().timestamp()
        if later - self._failing_since < RELEASE_AFTER_S:
            return
        try:
            async with asyncio.timeout(SEND_WITHIN_S), self._act_lock:
                if not self._closing:
                    await self._release(now, self.data)
                    await self._act_blind(now, True)
        except Exception:
            _LOGGER.exception("Could not let go of the battery and the loads")

    async def _tick(self, now: float) -> Data:
        here = local(now)
        if self._day is None:
            self._day = here.date()
        elif here.date() != self._day:
            await self._end_of_day(here)
        if self.forecasts.due(now):
            await self._refresh_holidays(here.date())
            await self.forecasts.async_refresh(now)
            self._replan = True
        self._remember_morning(here)

        self._read_grid()
        self._linked = await self.links.async_read()
        meters = read_meters(self.hass, self.options, self._linked)
        meters = self.guard.clean(now, meters)
        data = self.data
        data.meters, data.ok = meters, meters.ok
        for car in self.cars.values():
            before = (car.state.location_ok, car.state.plugged, car.state.ready)
            car.read(now)
            if (car.state.location_ok, car.state.plugged, car.state.ready) != before:
                self._replan = True
            car.learn(now, meters.load)
            if car.state.plugged is False or car.state.home is False:
                # Known to be unplugged or away. A reading that is only missing
                # is unknown, and does not cancel what the owner asked for.
                car.end_now()
            if car.follow_ask(now):
                self._replan = True
                self.save_soon()
        for load in self.loads.values():
            load.read()
            fresh = load.control.last_ts is None and not load.control.last_on
            if fresh and load.is_on is False and load.control.awaiting_on is None:
                # Off when HECS came back, so a later start is somebody else's.
                load.control.ours = False
            load.control.observe(
                now,
                load.is_on,
                delivered=load.kind != KIND_POOL
                or not load.data.get(CONF_POWER)
                or load.powered is True,
            )
        # v2 X2: learn how the battery slows near full, and track the demand peak.
        try:
            if self.foresight.watch(now, meters):
                self._replan = True
        except Exception:
            _LOGGER.exception("Could not update the planning extras")
        for feed in self._feeds:
            await feed.async_refresh(now)
        await self.guard.async_storm(now)
        self._prices(here, data)
        if self.tariff.live:
            self.live_until = now
        if self.care.observe(now, here, meters, data):
            self._replan = True  # a pool's run time changed with the water
        self._record(now, here, meters, data)
        self._health(now, meters, data)
        self._stage(now, data)
        if self._bad_since is not None and meters.ok:
            self._replan = True  # missing readings may have changed the best action
        if self._planned_blind and meters.soc is not None:
            # The last plan had to guess the battery level. Now it can be read.
            self._replan = True
        if self._replan or now - self._planned_at >= PLAN_EVERY_S:
            await self._plan(now, here, meters, data)
        async with self._act_lock:
            # Checked with the lock held: the battery may just have been handed back.
            if not self._closing:
                self.guard.expire_trial(dt_util.utcnow().timestamp())
                await self._act(now, here, meters, data)
                await self.guard.async_act(now, here, data)
                await self.care.act(now, here)
                await self._keep_started()
        data.why = with_reason(data.why, off=self.grid.off)
        self._shadow_decide(now, data)
        try:
            self.phase_monitor.observe(dt_util.utcnow().timestamp())
        except Exception:
            # Optional observations must never interrupt a control tick.
            self.phase_monitor = PhaseMonitor(self)
            _LOGGER.exception("Could not read the phase monitor")
        if self.has_battery:
            try:
                self._field_decision(now, data)
            except Exception:
                self.field_trial.observe(now, None, local, "Measurement unavailable")
                _LOGGER.exception("Could not compare the last five minutes")
        # Today starts over at midnight. A bill made at midnight itself holds nothing
        # of the new day yet, so it still counts as one of the day before.
        if (
            now - self._bills_at >= PLAN_EVERY_S
            or local(self._bills_at - 1).date() != here.date()
        ):
            self._bills_at = now
            self._money(here, data)
        if now - self._plans_at >= COMPARE_EVERY_S:
            self._plans_at = now
            _, data.plans, data.plans_retimed = await self.hass.async_add_executor_job(
                self.compare, 30
            )
            data.plans_added = [p.name for p in self.company_plans]
            if self._season_day != here.date() and not self._closing:
                try:
                    self.seasons = await self.hass.async_add_executor_job(
                        self._seasonal, here
                    )
                    self._season_day = here.date()
                except Exception:
                    self.seasons = {}
                    _LOGGER.exception("Could not compare complete tariff days")
        if self._booked != (here.date(), self._plans_at) and not self._closing:
            self._booked = here.date(), self._plans_at
            await self._keep_days(here)
        # v2 Y2: close the night, find savings, replay the last weeks
        await self.insight.async_tick(here)
        if now - self._saved_at >= SAVE_EVERY_S:
            if self._saved_at:
                await self.async_save()
            self._saved_at = now
        return data

    def _read_grid(self) -> None:
        """What the owner's grid sensor says now, when one was chosen."""
        if not self.grid.entity:
            return
        state = self.hass.states.get(self.grid.entity)
        now = dt_util.utcnow().timestamp()
        if self.grid.observe(now, state.state if state else None):
            self._replan = True
            self.save_soon()

    def watch_grid(self) -> CALLBACK_TYPE | None:
        """Hear of an outage at once, however short."""
        if not (entity := self.grid.entity):
            return None

        @callback
        def look(_event: Event[EventStateChangedData]) -> None:
            was = self.grid.off
            self._read_grid()
            if self.grid.off != was:
                self.replan()

        return async_track_state_change_event(self.hass, entity, look)

    @callback
    def replan(self) -> None:
        """Plan again now."""
        self._replan = True
        self.hass.async_create_task(self.async_request_refresh(), eager_start=False)

    @cached_property
    def _feeds(self) -> list[PriceFeed]:
        """For live prices whose coming hours have to be asked for: buy, sell."""
        plan = self.options.get(CONF_PLAN) or {}
        if plan.get(CONF_PLAN_TYPE) != PLAN_LIVE:
            return []
        return [
            PriceFeed(self.hass, plan.get(key))
            for key in (CONF_LIVE_IMPORT, CONF_LIVE_EXPORT)
        ]

    def _use(self, now: float) -> dict[str, Use]:
        """How much of today's daily limits is used, by day and period."""
        return use_today(self.tariff, self.ledger.rows, self.ledger.drawn, now, local)

    def _bill_import(
        self, hour: int, start: float, end: float, kwh: float
    ) -> float | None:
        return bill_import(self.tariff, self.ledger, hour, start, end, kwh, local)

    def _prices(self, here: datetime, data: Data) -> None:
        old = False
        if self._feeds:
            buying, selling = (feed.table for feed in self._feeds)
            stamp = dt_util.utcnow().timestamp()
            buy_leads, sell_leads = (feed.leads(stamp) for feed in self._feeds)
            refresh_live(
                self.hass,
                self.tariff,
                self.options[CONF_PLAN],
                buying,
                selling,
                (buy_leads, sell_leads),
            )
        old = self.guard.check_prices(here)
        self._note_prices(here.timestamp())
        # Keep the offer until the UTC ledger hour closes, including when
        # the local clock moves or the time zone has a fractional offset.
        hour = here.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        self.tariff.events = [e for e in self.tariff.events if e[1] > hour]
        if self.tariff.is_known(here):
            data.problems.pop("price", None)
        else:
            data.problems["price"] = (
                PRICE_OLD if old else "There is no live price, so the fallback is used"
            )
        data.problems.pop("demand_window", None)
        if (
            self.has_battery
            and (self.allow_grid_charge or self.inverter.can(HOLD))
            and "price" not in data.problems
            and (name := self._silent_demand_sensor())
        ):
            data.problems["demand_window"] = DEMAND_SILENT.format(name=name)
        data.allowance = self._use(here.timestamp())
        spent = {key for key, use in data.allowance.items() if use.left <= 1e-6}
        data.price = self.tariff.price_now(here, spent)
        data.sell = self.tariff.export_price(here)
        data.period = self.tariff.period_name(here)
        rates = (data.price, data.sell)
        if rates != self._price_seen:
            self._price_seen, self._replan = rates, True
            data.next_change = None
        no_sale = self.has_battery and amber_price_missing(
            self.hass,
            self.options.get(CONF_PLAN) or {},
            self.tariff,
            here,
            selling=True,
        )
        if no_sale != self._no_sale:
            self._no_sale, self._replan = no_sale, True
        self._sell_problem(here, data)
        if data.next_change is None or data.next_change <= here:
            data.next_change = self.tariff.next_change(here, spent=spent)
        prices = [
            self.tariff.price_now(here + timedelta(minutes=30 * i), spent)
            for i in range(48)
        ]
        low, high = min(prices), max(prices)
        spread = high - low
        data.cheap = spread > 0.01 and data.price <= low + 0.2 * spread

    def _note_prices(self, ts: float) -> None:
        """Note what a live price is and what it is forecast to be.

        A price that is away or out of date is not compared with anything, and
        neither is the typed one that stands in for it.
        """
        if not self.price_record:
            return
        for name, rows, old in (
            ("buy", self.tariff.dynamic_import, self.guard.price_old),
            ("sell", self.tariff.dynamic_export, self.guard.sell_old),
        ):
            side = self.price_record.sides[name]
            # An entity that gives no price now leaves the last table in place.
            # That is a forecast, and must not count as the price that applied.
            known = (
                []
                if old or not live_table(self.hass, side.source)
                else [(s.timestamp(), e.timestamp(), p) for s, e, p in rows]
            )
            now = next((p for s, e, p in known if s <= ts < e), None)
            if side.observe(ts, now, known):
                self.save_soon()

    def _sell_problem(self, here: datetime, data: Data) -> None:
        """Say that only the price to sell is missing.

        Like the price to buy, the last one counts until its own time is over.
        """
        data.problems.pop("sell_price", None)
        for start, end, _ in self.tariff.dynamic_export:
            if start <= here < end:
                self._sell_until = end
        if "price" in data.problems or self._known_prices(here):
            return
        old = self.guard.sell_old
        if not old and self._sell_until is not None and here < self._sell_until:
            return
        text = "The price to sell is out of date" if old else NO_SELL_PRICE
        text += ", so the fallback is used"
        if self._no_sale:
            text += " and HECS does not sell from the battery"
        data.problems["sell_price"] = text

    def _silent_demand_sensor(self) -> str | None:
        """The name of Amber's demand window sensor while its answer is unknown."""
        price = (self.options.get(CONF_PLAN) or {}).get(CONF_LIVE_IMPORT)
        entry = er.async_get(self.hass).async_get(price) if price else None
        if entry is None or amber_demand_window(self.hass, price) is not None:
            return None
        site, _ = amber_site(entry)
        found = amber_entity(self.hass, entry, f"{site}-demand_window")
        return self._friendly(found) if found else None

    def _seasonal(self, here: datetime) -> dict[str, dict[str, Any]]:
        """Price completed calendar days without changing batteries or loads."""
        own = replace(self.tariff, events=[], dynamic_import=[], dynamic_export=[])
        return seasonal_comparison(
            self.ledger.rows,
            [own, *self.other_plans, *self.company_plans],
            here,
            own=own,
            kept_s=self.ledger.live_s,
            covered={ts for ts in list(self.ledger.kept_s) if ts >= self.live_until},
            demand=bool(self.foresight.demand or self.foresight.demand_problem),
        )

    def _known_prices(self, here: datetime) -> bool:
        """Both directions must be observed when live pricing is configured."""
        if not self.tariff.is_known(here):
            return False
        if not self.tariff.live or not (self.options.get(CONF_PLAN) or {}).get(
            CONF_LIVE_EXPORT
        ):
            return True
        return any(
            start.timestamp() <= here.timestamp() < end.timestamp()
            for start, end, _ in self.tariff.dynamic_export
        )

    def _field_decision(self, now: float, data: Data) -> None:
        """Use the same meter snapshot as the planner. No actuation path."""
        snap = self.ledger.last
        trial = self.field_trial
        if self.control or self.guard.selftest.active or self.battery.owned:
            trial.observe(now, None, local, "Paused during control or testing")
        elif self.foresight.demand or self.foresight.demand_problem:
            trial.observe(
                now, None, local, "Demand charge needs a billing-period comparison"
            )
        elif not self._known_prices(local(now)) or "price" in data.problems:
            trial.observe(now, None, local, "Waiting for both tariff prices")
        elif (
            not data.ok
            or not snap
            or snap.ts != now
            or self.guard.unconfirmed_soc is not None
            or not data.plan.slots
        ):
            trial.observe(now, None, local)
        else:
            refill = min(
                (s.buy for s in self.slots if s.start.timestamp() < now + 86400),
                default=snap.price_in,
            )
            trial.observe(
                now,
                Decision(
                    snap,
                    data.action,
                    data.action_charge_kw,
                    self.foresight.spec(self.battery_spec()),
                    self.limits(),
                    max(0.0, refill),
                    data.meters.independent_load,
                ),
                local,
            )

    def _counted(self, snap: Snapshot) -> Snapshot:
        """Add what the meter's own counters say was bought and sold since then."""
        before = self.ledger.last
        gap = snap.ts - before.ts if before else 0.0
        if before is None or not 0 < gap <= MAX_GAP_S:
            for key, counter in self.counters.items():
                counter.pause()
                counter.settle(0.0, readings.count(self.hass, self.options.get(key)))
            return snap
        energy: dict[str, float | None] = {}
        for key, was, now in (
            (CONF_GRID_BOUGHT, before.grid_in, snap.grid_in),
            (CONF_GRID_SOLD, before.grid_out, snap.grid_out),
        ):
            counter = self.counters[key]
            good = counter.trusted
            kwh = (was + now) / 2 * gap / 3600
            booked = counter.settle(
                kwh, readings.count(self.hass, self.options.get(key))
            )
            energy[key] = booked if counter.used else None
            if good and not counter.trusted:
                _LOGGER.warning(
                    "The energy counter for %s does not match the grid power, so HECS "
                    "uses the power readings. Check the counter under Grid meter",
                    "power you buy" if key == CONF_GRID_BOUGHT else "power you sell",
                )
        return replace(
            snap, bought=energy[CONF_GRID_BOUGHT], sold=energy[CONF_GRID_SOLD]
        )

    def _price_cuts(self, start: float, end: float) -> list[float]:
        """Where a live price changes inside a half hour of the plan.

        Rounded to five minutes, because some prices start a second late.
        """
        cuts = {
            round(edge.timestamp() / SHORT_S) * SHORT_S
            for table in (self.tariff.dynamic_import, self.tariff.dynamic_export)
            for row in table
            for edge in row[:2]
            if start - SHORT_S < edge.timestamp() < end + SHORT_S
        }
        return sorted(float(t) for t in cuts if start + 120 <= t < end)

    @property
    def short_steps(self) -> bool:
        """Whether the plan may use steps shorter than half an hour.

        A demand charge is counted in half hours, so it keeps those.
        """
        plan = self.options.get(CONF_PLAN) or {}
        return bool(
            plan.get(CONF_SHORT_STEPS)
            and self.tariff.live
            and self.foresight.demand is None
        )

    def _record(self, now: float, here: datetime, m: Meters, data: Data) -> None:
        """Keep history and teach the models that learn all day."""
        o = self.options
        data.t_out = readings.temperature(
            self.hass, o.get(CONF_OUTDOOR), OUTDOOR_MAX_AGE_S
        )
        outlook = self.forecasts.outlook(now)
        if data.t_out is None and outlook:
            data.t_out = outlook[0]
        data.t_in = readings.average_temperature(self.hass, o.get(CONF_INDOOR))
        if self.rooms.ids:
            indoor = {
                e: readings.temperature(self.hass, e, 3600) for e in self.rooms.ids
            }
            bands = {
                load.comfort for load in self.loads.values() if load.kind == KIND_AC
            }
            band = next(iter(bands)) if len(bands) == 1 else None
            self.rooms.update(
                now,
                indoor,
                mode=self._aircon_mode(),
                t_out=readings.temperature(
                    self.hass, o.get(CONF_OUTDOOR), OUTDOOR_MAX_AGE_S
                )
                if o.get(CONF_OUTDOOR)
                else data.t_out,
                weather=outlook,
                low=band[3] if band else None,
                high=band[1] if band else None,
            )
        data.throttled = self._throttled(m)

        def confirmed(entity_id: str) -> float | None:
            """A reading in kW, where power nobody confirmed for 15 minutes is unknown.

            A plug or a string at rest, under 10 W, may stay quiet until that changes.
            """
            kw = readings.power(self.hass, [entity_id])
            quiet = readings.age(self.hass, [entity_id])
            old = quiet is None or quiet > STALE_AFTER_S
            return None if kw is not None and kw >= 0.01 and old else kw

        # While power is sold, what an appliance takes is only not sold.
        worth = data.price
        if m.grid_in is not None and m.grid_out is not None and data.sell is not None:
            worth = data.sell if m.grid_out > m.grid_in else data.price
        for key, (_, entity_id, tracker) in self.appliances.items():
            kw = confirmed(entity_id)
            watts = None if kw is None else kw * 1000
            if run := tracker.update(now, watts, worth or 0.0):
                for listener in self.run_listeners:
                    listener(key, run)
        self._learn_house(now, data)
        strings = {e: confirmed(e) for e in o.get(CONF_SOLAR_STRINGS) or ()}
        self._dead = self.strings.update(now, strings, not data.throttled)
        data.flows = split(
            pv=m.pv if self.has_solar else 0.0,
            load=m.load,
            grid_in=m.grid_in,
            grid_out=m.grid_out,
            batt_in=m.batt_in if self.has_battery else 0.0,
            batt_out=m.batt_out if self.has_battery else 0.0,
        )
        if self.has_battery:
            self.capacity.update(
                now,
                m.soc if m.ok and self.guard.unconfirmed_soc is None else None,
                m.batt_in,
                m.batt_out,
            )
        if m.load is None or not m.ok:
            data.load_kw = data.base_kw = data.spare_kw = data.spare_share = None
            self.ledger.last = None
            for counter in self.counters.values():
                counter.pause()
            return
        # The plan books a car it can start or time. Any other car is house use to it.
        booked = [c for c in self.cars.values() if c.controllable or c.has_timer]
        car_kw = sum(c.state.home_kw for c in booked)
        # A load whose switch cannot be read still has the power its own meter reads.
        flex_kw = sum(
            self.insight.switched_kw(x)
            for x in self.loads.values()
            if x.is_on is not False and x.kind != KIND_AC and x.controllable
        )
        snap = Snapshot(
            ts=now,
            pv=m.pv or 0.0,
            load=m.load,
            grid_in=m.grid_in or 0.0,
            grid_out=m.grid_out or 0.0,
            batt_in=m.batt_in or 0.0,
            batt_out=m.batt_out or 0.0,
            soc=m.soc,
            ev=min(car_kw, m.load),
            flex=min(flex_kw, max(m.load - car_kw, 0.0)),
            t_out=data.t_out,
            t_in=data.t_in,
            price_in=data.price or 0.0,
            price_out=data.sell or 0.0,
            throttled=data.throttled,
            usual=self.house == HOUSE_NORMAL,
            keep_price=self.tariff.keep_price(here),
            live_price=self.tariff.live and self._known_prices(here),
        )
        snap = self._counted(snap)
        unclear, before = self._unclear(m.load), self.ledger.last
        gap = now - before.ts if before else 0.0
        if (unclear or self._was_unclear) and 0 < gap <= MAX_GAP_S:
            hour = int(now // 3600) * 3600
            self.unclear_s[hour] = self.unclear_s.get(hour, 0.0) + gap
        self._was_unclear = unclear
        closed = self.ledger.add(snap)
        if closed:
            oldest = now - UNCLEAR_KEEP_S
            self.unclear_s = {t: s for t, s in self.unclear_s.items() if t > oldest}
        self.insight.watch(snap, before)  # a car that charges all night: not always on
        self.insight.hours_closed([r for r in closed if self.use_known(r)])  # v2 Y2
        if closed:
            self.right_direction()
        for row in closed:
            self._shadow_hour(row)
        data.load_kw = m.load
        data.base_kw = None if unclear else snap.base_load
        if self.has_battery and m.soc is not None:
            # The low point of the night decides tomorrow's safety margin.
            if here.hour >= 17 or here.hour < 9:
                low = self.lowest_soc
                self.lowest_soc = m.soc if low is None else min(low, m.soc)
            elif self.lowest_soc is not None:
                self._close_night(now)

    def right_direction(self) -> None:
        """Put saved hours right that had charging and discharging swapped.

        They stay behind when the owner flips the battery direction. Until then the
        warning would stand for days, and the house would be learned from them.
        """
        if not self.has_battery:
            return
        rows = self.ledger.rows
        hours = wrong_way(list(rows.values()), self.rated)
        if not hours:
            return
        # A list: every hour has to be turned round, also after the first that changed.
        use = [turn_round(rows[ts]) for ts in hours]
        _LOGGER.info("Put the battery direction right in %s saved hours", len(hours))
        measured = {local(ts).date(): 0.0 for ts in hours}
        for ts, row in rows.items():
            if (day := local(ts).date()) in measured:
                measured[day] += min(row.seconds, 3600.0)
        self.daybook.again(measured)
        self._filed = [{}, {}]  # the long file has the old hours
        if any(use):
            self._learn_again(set(measured))
        self.forget_bills()
        self.save_soon()

    def _learn_again(self, days: set[date]) -> None:
        """Learn the house from the saved hours again, after its use was corrected."""
        self.load_model = LoadModel()
        self.in_day = InDay()
        self.load_skill = Skill()
        by_day: dict[date, list[HourRow]] = {}
        for row in self.ledger.rows.values():
            by_day.setdefault(local(row.ts).date(), []).append(row)
        until = self._day or dt_util.now().date()  # today is learned tonight
        for day in sorted(d for d in by_day if d < until):
            self.learn_day(day, by_day[day])
        self.insight.nights_again(
            days, [r for d in days for r in by_day[d] if self.use_known(r)]
        )
        self._replan = True

    def use_known(self, row: HourRow) -> bool:
        """Whether house use in a saved hour is known apart from cars and loads."""
        return self.unclear_s.get(row.ts, 0.0) <= UNCLEAR_S

    def _unclear(self, load_kw: float) -> bool:
        """Whether a car or a load may be drawing power that no reading accounts for.

        That power would pass for house use. A house that uses too little to hold it
        rules it out, so a charger that is offline does not stop all learning.
        """
        # Each load is asked, also after a yes: Insight keeps the last word of its meter.
        lost = [
            self.insight.meter_lost(x) or self.insight.load_lost(x, load_kw)
            for x in self.loads.values()
            if x.kind != KIND_AC and x.controllable
        ]
        return any(lost) or any(
            self._car_unclear(car, load_kw)
            for car in self.cars.values()
            if car.controllable or car.has_timer  # any other car is house use
        )

    def _car_unclear(self, car: Car, load_kw: float) -> bool:
        """Whether a car may be charging here at a power HECS cannot vouch for."""
        state, data, spec = car.state, car.data, car.control.spec
        if state.plugged is False or state.home is False:
            return False
        if state.plugged and state.home and state.charging is not None:
            return False  # its power is known and taken out of house use
        # The meter's last word counts, even one too old or too odd to act on.
        meter = data.get(CONF_POWER)
        kw = readings.power(self.hass, [meter]) if meter else None
        if kw is None:
            charging = readings.is_charging(self.hass, data.get(CONF_PLUGGED))
            switch = data.get(CONF_SWITCH) or ""
            if charging is None and switch.startswith(("switch.", "input_boolean.")):
                # A car can be started at the charger, so off proves nothing.
                charging = readings.on(self.hass, switch) or None
            if charging is False or (charging is None and not meter):
                return False
            amps = readings.number(self.hass, data.get(CONF_CURRENT))
            kw = spec.kw(amps or car.control.amps or spec.max_amps)
        return kw >= CHARGING_KW and load_kw >= kw / 2

    def _shadow_hour(self, row: HourRow) -> None:
        """Play a finished hour in the test run. Never stops the house."""
        if not self.has_battery:
            return
        try:
            start = local(row.ts)
            if self.tariff.live and (
                row.price_in is None
                or row.price_out is None
                or self.ledger.live_s.get(row.ts, 0.0) + 0.001 < row.seconds
            ):
                # A blended hour containing any fallback price isn't an observed price.
                self.shadow.pause()
                return
            buy, sell, tier = planned_rates(row, self.tariff, local)
            before = self.ledger.rows.get(row.ts - 3600)
            soc = before.soc if before is not None else None
            self.shadow.hour(
                start.date().isoformat(),
                start,
                row,
                buy,
                sell,
                soc,
                self.battery_spec(),
                self.limits(),
                tier,
            )
        except Exception:
            _LOGGER.exception("The test run could not follow an hour")

    def _shadow_decide(self, now: float, data: Data) -> None:
        """Keep what HECS would do now, while something else runs the battery."""
        if not self.has_battery or self.control or self.guard.selftest.active:
            # A self-test moves real energy even with automatic control off.
            self.shadow.pause()
            return
        if not data.ok:
            # Blind, so this moment's decision is an old one: leave the time out.
            self.shadow.last_ts = None
            return
        kw = data.action_charge_kw if data.action == CHARGE else 0.0
        self.shadow.decide(now, data.action, kw)

    def _close_night(self, now: float) -> None:
        lowest, self.lowest_soc = self.lowest_soc, None
        if lowest is None:
            return
        rows = self.ledger.between(now - 16 * 3600, now)
        clean = len([r for r in rows if r.complete]) >= 14
        floor = max(self.reserve_soc, 5.0)
        self.margin.night(lowest, floor, clean, self._dear_levels(now))

    def _dear_levels(self, now: float) -> list[float | None] | None:
        """The battery level after each dear hour of the night, None when not measured.

        Dear means above the cheapest price of the day, by the same rule that says when
        the battery runs low. None instead of a list when the week had one price.
        """

        def price(ts: int) -> float | None:
            row = self.ledger.rows.get(ts) or HourRow(ts)
            live_s = self.ledger.live_s.get(ts, 0.0)
            if self.tariff.live and live_s + 0.001 < max(row.seconds, 1.0):
                return None  # a price nobody could read
            return row_rates(row, self.tariff, local)[0]

        end = int(now // 3600) * 3600
        # A whole week, so that a weekend on one low price is not taken for a flat plan.
        prices = {ts: price(ts) for ts in range(end - 7 * DAY_S, end, 3600)}
        day = range(end - DAY_S, end, 3600)
        cheapest = min((p for ts in day if (p := prices[ts]) is not None), default=None)
        if cheapest is None:
            return None
        cheap = cheapest + abs(cheapest) * 0.15 + 0.005
        if all(p is None or p <= cheap for p in prices.values()):
            return None
        levels: list[float | None] = []
        for ts in day:
            cost = prices[ts]
            if 9 <= local(ts).hour < 17 or (cost is not None and cost <= cheap):
                continue
            row = self.ledger.rows.get(ts)
            levels.append(row.soc if row else None)
            if row and not row.complete:
                levels.append(None)
        return levels

    def _learn_house(self, now: float, data: Data) -> None:
        """Fit the house physics from stretches where the air-con did one thing."""
        outlook = self.forecasts.outlook(now)
        if data.t_in is None or data.t_out is None or outlook is None:
            self._thermal_from = None
            return
        mode = self._aircon_mode()
        if mode is None:
            self._thermal_from = None
            return
        # One warm room dropping out changes the mean, not the house.
        rooms = readings.working_thermometers(
            self.hass, self.config_entry.options.get(CONF_INDOOR)
        )
        fresh = (now, data.t_in, mode, [(data.t_out, outlook[1])], rooms)
        begin = self._thermal_from
        if (
            begin is None
            or begin[2] != mode
            or begin[4] != rooms
            or now - begin[0] > 2 * THERMAL_STEP_S
        ):
            self._thermal_from = fresh
            return
        begin[3].append((data.t_out, outlook[1]))
        if now - begin[0] < THERMAL_STEP_S:
            return
        start, t_start, _, samples, _ = begin
        t_out = sum(s[0] for s in samples) / len(samples)
        sun = sum(s[1] for s in samples) / len(samples)
        hours = (now - start) / 3600
        if mode == "off":
            self.thermal.learn_idle(t_start, data.t_in, t_out, sun, hours)
        else:
            self.thermal.learn_active(
                t_start, data.t_in, t_out, sun, hours, mode == "cool"
            )
        self._thermal_from = fresh

    def _aircon_mode(self) -> str | None:
        """'off', 'cool', 'heat', or None when mixed or unknown."""
        modes = set()
        for load in self.loads.values():
            if load.kind != KIND_AC:
                continue
            entity_id = str(load.data.get("entity") or "")
            if load.is_on is None:
                return None
            if not load.is_on:
                modes.add("off")
                continue
            state = self.hass.states.get(entity_id)
            action = str((state and state.attributes.get("hvac_action")) or "")
            text = action or (state.state if state else "")
            if text.startswith("cool"):
                modes.add("cool")
            elif text in ("heat", "heating"):  # `heat_cool` may be doing either
                modes.add("heat")
            elif text == "idle":
                modes.add("off")
            elif entity_id.startswith("climate.") or load.cooling is None:
                return None
            else:
                modes.add("cool" if load.cooling else "heat")
        if not modes:
            return "off"
        return modes.pop() if len(modes) == 1 else None

    # --------------------------------------------------------------- forecast

    def solar_by_provider(self) -> dict[str, dict[int, float]]:
        """Raw forecasts, or the last week's pattern when there are none."""
        if not self.has_solar:
            return {}
        now = int(dt_util.utcnow().timestamp())
        tables = {
            name: table
            for name, table in self.forecasts.solar.items()
            if any(slot > now + 6 * 3600 for slot in table)
        }
        if tables:
            return tables
        rows = [r for r in self.ledger.between(now - 7 * DAY_S, now) if r.complete]
        by_hour = by_clock_hour(rows, [r.pv for r in rows])
        if not by_hour:
            return {}
        start = now // SLOT_S * SLOT_S
        pattern = {}
        for slot in range(start, start + (HORIZON_HOURS + 24) * 3600, SLOT_S):
            kw = by_hour.get(local(slot).hour)
            if kw is not None:
                pattern[slot] = kw / 2
        return {HISTORY: pattern}

    def solar_slots(self) -> dict[int, float]:
        """The corrected forecast, reshaped for this roof's shade."""
        tables = self.solar_by_provider()
        blended = self.solar.blend(tables)
        if HISTORY in tables:
            return blended  # What the panels really made has their shade in it.
        days: dict[date, dict[int, dict[int, float]]] = {}
        for slot, kwh in blended.items():
            when = local(slot)
            days.setdefault(when.date(), {}).setdefault(when.hour, {})[slot] = kwh
        result = {}
        for hours in days.values():
            before = {h: sum(t.values()) for h, t in hours.items()}
            after = self.solar.shade.apply(before)
            for hour, table in hours.items():
                factor = after[hour] / before[hour] if before[hour] > 0 else 1.0
                for slot, kwh in table.items():
                    result[slot] = kwh * factor
        return result

    def expected_load(self, when: datetime) -> float:
        """Expected house kW at a local time, without cars and flexible loads."""
        outlook = self.forecasts.outlook(when.timestamp())
        day = when.date()
        kw = self.load_model.predict(
            when.hour,
            self.rest_day(day),
            outlook[0] if outlook else None,
            day.weekday(),
        )
        return kw * self.house_factor()

    def house_factor(self) -> float:
        """What Away or Guests does to the normal use of the house."""
        return {HOUSE_AWAY: 0.6, HOUSE_GUESTS: 1.25}.get(self.house, 1.0)

    def _slot_tier(
        self, start: datetime, end: datetime, used: dict[str, Use]
    ) -> Tier | None:
        """The daily limit of a slot, with what today has used taken off."""
        tier = self.tariff.tier(start, end)
        if tier is None or (use := used.get(tier.key)) is None:
            return tier
        return replace(tier, left=min(use.left, tier.left))

    def build_slots(self, now: float) -> list[Slot]:
        """Slots from now to the horizon. The first one is the rest of this one."""
        solar = self.solar_slots()
        pv = self.data.meters.pv
        if pv is not None and not self.data.throttled:
            self.solar.see(now, pv, solar.get(int(now) // SLOT_S * SLOT_S, 0.0) / 0.5)
        this_day = local(now).date()
        votes = {
            day: self.ai_vote(day)[1:]
            for day in (
                this_day.isoformat(),
                (this_day + timedelta(days=1)).isoformat(),
            )
        }
        # The panels are compared with the forecast that is corrected below, so the
        # AI's say about today counts in both. The readings themselves stay as seen.
        seen = deque(
            (t, made, kw * votes.get(local(t).date().isoformat(), (1.0, 1.0))[0])
            for t, made, kw in self.solar.recent
        )
        solar = replace(self.solar, recent=seen).live(now, solar)
        used = self._use(now)
        length = SLOT_MINUTES * 60
        first_end = (int(now) // length + 1) * length
        if first_end - now < 120:
            first_end += length
        slots: list[Slot] = []
        start = now
        end: float = first_end
        # Only extend a fixed-price plan with evidence of solar coverage.
        # Do not turn the edge of a provider's forecast into an invented night.
        extended = (
            self.protect_peak
            and self.has_battery
            and not self.tariff.live
            and (not self.has_solar or any(t >= now + 47 * 3600 for t in solar))
        )
        horizon = 48 if extended else HORIZON_HOURS
        short = self.short_steps
        while start < now + horizon * 3600:
            half = end
            if short and len(slots) < SHORT_SLOTS:
                end = next(iter(self._price_cuts(start, end)), end)
            when = local(start)
            hours = (end - start) / 3600
            key = int(start) // SLOT_S * SLOT_S
            outlook = self.forecasts.outlook(start)
            # The AI's guess is for one day, so only that day's slots are moved.
            sun, use = votes.get(when.date().isoformat(), (1.0, 1.0))
            slots.append(
                Slot(
                    start=when,
                    hours=hours,
                    pv=solar.get(key, 0.0) * hours / 0.5 * sun,
                    load=self.expected_load(when) * hours * use,
                    buy=self.tariff.import_over(when, local(end)),
                    sell=self.tariff.export_over(when, local(end)),
                    tier=self._slot_tier(when, local(end), used),
                    t_out=outlook[0] if outlook else None,
                    sun=outlook[1] if outlook else 0.0,
                )
            )
            start, end = end, half if end < half else half + length
        self.today_ratio = self._today_ratio(now)
        if self.in_day.on and self.today_ratio != 1.0:
            # Today is running above or below the forecast, and on this house that
            # has proven to carry on into the evening. The correction fades away.
            today = local(now).date()
            slots = [
                replace(
                    s,
                    load=s.load
                    * self.in_day.factor(
                        self.today_ratio, (s.start.timestamp() - now) / 3600
                    ),
                )
                if s.start.date() == today
                else s
                for s in slots
            ]
        if slots and self.data.base_kw is not None and self._recent:
            # What the house is doing right now beats the average for this hour.
            recent = [
                v for stamp, v in self._recent if 0 <= now - stamp <= 3 * PLAN_EVERY_S
            ]
            live = sum(recent) / len(recent) if recent else self.data.base_kw
            first = slots[0]
            load = (0.6 * live + 0.4 * first.load / first.hours) * first.hours
            slots[0] = replace(first, load=load)
        # Indoor heating/cooling is already in the historical baseline.
        # Only lift a slot to the *observed* draw during a confirmed minimum
        # run. Never add the full compressor rating on top of that baseline.
        forced = max(
            (
                x.control.switched_at + x.control.spec.min_on_s
                for x in self.loads.values()
                if x.kind == KIND_AC and x.control.ours and x.is_on
            ),
            default=now,
        )
        if (
            forced > now
            and self.data.base_kw is not None
            and self._aircon_mode() in ("cool", "heat")
        ):
            for i, slot in enumerate(slots):
                remaining = forced - slot.start.timestamp()
                if remaining <= 0:
                    break
                hours_on = min(slot.hours, remaining / 3600)
                extra = max(0.0, self.data.base_kw - slot.load / slot.hours) * hours_on
                slots[i] = replace(slot, load=slot.load + extra)
        return slots

    # --------------------------------------------------------------- planning

    async def _plan(
        self, now: float, here: datetime, meters: Meters, data: Data
    ) -> None:
        if data.base_kw is not None:
            self._recent.append((now, data.base_kw))
        self._replan, self._planned_at = False, now
        self._planned_blind = blind = self.has_battery and meters.soc is None
        slots = self.build_slots(now)
        self._outlook_numbers(here, data)
        spec, limits = self.battery_spec(), self.limits()
        if "soc" in self.guard.stale_slow or self._no_sale:
            # Neither an old level nor an unknown price sells, so nothing is bought
            # for a sale either.
            limits = replace(limits, allow_export=False)
        soc = meters.soc if meters.soc is not None else self.reserve_soc
        # A poor day, the expected day and a good day, each as likely as the
        # forecasts have been wrong here. Hindsight says how much the poor one counts.
        options: dict[str, Any] = {
            "scenarios": three_days(
                self.solar.relative_std if self.has_solar else 0.0,
                self.load_model.relative_std,
                self.trim.value,
            ),
            "margin_kwh": self.margin.value,
            "previous": self.data.plan.action if self.data.plan.slots else None,
        }
        # v2 X2: the learned slow-down, battery goals, the demand window and the
        # learned solar caution. Each returns what it was given when unused.
        note = ""
        try:
            spec = self.foresight.spec(spec)
            limits = self.foresight.limits(limits, now)
            slots = self.foresight.shape(slots, now, limits)
            options["scenarios"] = self.foresight.scenarios(options["scenarios"])
            note = self.foresight.sun_note(slots)
        except Exception:
            _LOGGER.exception("Could not add the planning extras")
        # An economic buffer is optional and never replaces a personal goal.
        # History is small (at most 14 blocks) and read before the executor.
        target = None
        if (
            self.protect_peak
            and self.has_battery
            and not blind
            and not self.tariff.live
            and not self.tariff.events
            and not self.tariff.dynamic_import
            and not self.tariff.dynamic_export
            and not self.override
            and not self.nobody_home
            and "price" not in data.problems
            and data.ok
        ):
            target = peak_target(
                slots,
                self.ledger.rows,
                spec,
                limits,
                # The ledger records only controllable non-climate loads as
                # flex, and only cars with a switch or a timer as a car.
                exclude_cars=any(
                    c.controllable or c.has_timer for c in self.cars.values()
                ),
            )
            if target:
                slots = list(slots)
                slots[target.slot] = replace(
                    slots[target.slot], economic_goal_soc=target.target_soc
                )
        jobs = self._jobs(now, here, slots)
        ahead = self._before_battery()

        def work() -> tuple[Plan, list[Booking], Plan]:
            return solve(
                slots,
                jobs,
                ahead,
                limits.import_kw,
                lambda flex: self._one_plan(slots, soc, spec, limits, flex, options),
            )

        _, bookings, plan = await self.hass.async_add_executor_job(work)
        if note:
            plan.reason = f"{plan.reason}. {note}"
        if self._replan:
            # A setting changed while the planner was in the executor. A
            # superseded plan must not send even one order before the next tick.
            slots, bookings, plan, target = [], [], Plan(), None
        else:
            self._keep_for_replay(
                slots, soc, spec, limits, options, jobs, ahead, plan, bookings
            )
        # Together, so that a question asked meanwhile never reads new slots
        # against the old plan.
        self.slots = slots
        # Nothing is booked while the grid is off. The battery plan stays as it is.
        self.bookings = {} if self.grid.off else {b.key: b for b in bookings}
        data.plan = plan
        data.peak_target = target
        data.weather_risk = (
            weather_risk(
                slots,
                plan,
                soc,
                spec,
                limits,
                self.solar.relative_std if self.has_solar else 0.0,
                self.load_model.relative_std,
            )
            if self.has_battery and not blind and data.ok
            else None
        )
        for car in self.cars.values():
            booking = self.bookings.get(car.key)
            car.next_start = booking.starts(slots) if booking else None
            car.short_kwh = booking.short if booking else 0.0
            if car.mode == ev.SMART and car.control.power_fault and car.state.plugged:
                # Nothing is booked until a person unplugs it, so all of it is short.
                level = min(car.grid_soc, car.target_soc)
                car.short_kwh = ev.energy_needed(car.pack_kwh, car.state.soc, level)
        for load in self.loads.values():
            booking = self.bookings.get(load.key)
            load.next_start = booking.starts(slots) if booking else None
            load.short_kwh = booking.short if booking else 0.0
        floor = max(self.reserve_soc, spec.min_soc) + 1
        # Emptying the battery on purpose while power is cheapest is not running low.
        # Nor is a plan that had to guess the level a warning about tonight.
        known = self.has_battery and not blind
        data.runs_low_at = runs_low_at(plan, floor) if known else None

    def _keep_for_replay(
        self,
        slots: list[Slot],
        soc: float,
        spec: BatterySpec,
        limits: Limits,
        options: dict[str, Any],
        jobs: list[Job],
        ahead: set[str],
        plan: Plan,
        bookings: list[Booking],
    ) -> None:
        """Keep what the last plan was made from, for the support report."""
        names = {car.key: f"car {i}" for i, car in enumerate(self.cars.values(), 1)}
        names |= {
            load.key: f"load {i}" for i, load in enumerate(self.loads.values(), 1)
        }
        self.last_plan = Record(
            tuple(slots),
            soc,
            spec,
            limits,
            options,
            tuple(jobs),
            frozenset(ahead),
            self.has_battery,
            self._planned_blind,
            names,
            plan,
            tuple(bookings),
        )

    def _one_plan(
        self,
        slots: list[Slot],
        soc: float,
        spec: BatterySpec,
        limits: Limits,
        flex: list[float] | None,
        options: dict[str, Any],
    ) -> Plan:
        return one_plan(self.has_battery, slots, soc, spec, limits, flex, options)

    def _jobs(self, now: float, here: datetime, slots: list[Slot]) -> list[Job]:
        """Everything that wants a time slot, most urgent first.

        An order the owner saved for the spare sun comes before urgency.
        """
        jobs: list[Job] = []

        def steady(need: float, kw: float) -> dict[str, Any]:
            """With short steps a car still charges in runs, not in bursts."""
            if not self.short_steps or kw <= 0:
                return {}
            return {"even": True, "min_on_s": min(SLOT_S, need / kw * 3600)}

        for car in self.cars.values():
            state, spec = car.state, car.control.spec
            if not car.can_start or not state.ready:
                continue
            if not car.controllable and not car.has_timer:
                continue  # an old mode may be saved, but nothing can carry it out
            if state.charging and not car.control.ours and car.mode != ev.NOW:
                continue
            # Bought power fills the car only to its grid limit. Charge now goes on.
            level = car.target_soc
            if car.mode != ev.NOW:
                level = min(car.grid_soc, car.target_soc)
            need = ev.energy_needed(car.pack_kwh, state.soc, level)
            if need <= 0.2:
                continue
            kw = spec.kw(spec.max_amps)
            if car.mode == ev.NOW:
                jobs.append(
                    Job(
                        car.key,
                        kw,
                        need,
                        latest=here + timedelta(hours=need / kw + 1),
                        fixed=not spec.adjustable,
                        **steady(need, kw),
                    )
                )
            elif car.mode == ev.SMART:
                latest = car.learned_ready(here) or self._deadline(here, car.ready_by)
                jobs.append(
                    Job(
                        car.key,
                        kw,
                        need,
                        latest=latest,
                        fixed=not spec.adjustable,
                        **steady(need, kw),
                    )
                )
        for load in self.loads.values():
            target = load.control.spec.daily_minutes
            left = target - load.control.minutes_today
            if load.mode != loads.SMART or load.kind == KIND_AC or not target:
                continue
            if left <= 1 or load.control.hands_off or self._house_blocks(load):
                continue
            if load.key in self._mapping_conflicts:
                continue
            kw = load.control.spec.kw
            start, end = self._window(here, load)
            minimum = load.control.spec.min_on_s
            if self.short_steps:
                # Short steps are for the battery. A switch still gets a proper run.
                minimum = max(minimum, min(SLOT_S, left * 60))
            if load.is_on and load.control.ours:
                minimum = max(0.0, minimum - (now - load.control.on_since))
            jobs.append(
                Job(
                    load.key,
                    kw,
                    kw * left / 60,
                    earliest=start,
                    latest=end,
                    fixed=True,
                    min_on_s=minimum,
                )
            )
        late = here + timedelta(days=9)
        if not self.options.get(CONF_SPARE_ORDER):
            return sorted(jobs, key=lambda j: j.latest or late)
        rank = {key: place for place, key in enumerate(self.spare_order())}
        return sorted(
            jobs, key=lambda j: (rank.get(j.key, len(rank)), j.latest or late)
        )

    @staticmethod
    def _deadline(here: datetime, at: time) -> datetime:
        deadline = here.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
        return deadline if deadline > here else deadline + timedelta(days=1)

    @staticmethod
    def _window(here: datetime, load: Load) -> tuple[datetime, datetime]:
        """Today's allowed hours, as moments."""
        start, end = load.window
        day = midnight(here)
        if start == end:
            return day, midnight(here, 1)
        opens, closes = day + timedelta(minutes=start), day + timedelta(minutes=end)
        if start > end:  # overnight
            if here < closes:
                opens -= timedelta(days=1)
            else:
                closes += timedelta(days=1)
        return opens, closes

    def _house_blocks(self, load: Load) -> bool:
        """Nobody needs cool rooms or hot water in an empty house."""
        if load.kind in (KIND_AC, KIND_HOT_WATER) and self.house == HOUSE_AWAY:
            return True
        return load.kind == KIND_AC and self.nobody_home and not load.empty_sun

    @property
    def nobody_home(self) -> bool:
        """Whether the presence entity says the house is empty. Unknown is not empty."""
        return readings.on(self.hass, self.options.get(CONF_PRESENCE)) is False

    @property
    def alarm(self) -> bool:
        """Whether a smoke, gas or heat alarm the owner chose is sounding."""
        chosen = self.options.get(CONF_ALARMS) or ()
        return any(readings.on(self.hass, e) is True for e in chosen)

    # ---------------------------------------------------------------- control

    def _request(self, mode: str, kw: float, target_soc: float) -> Request:
        spec = self.battery_spec()
        soc = self.data.meters.soc
        return Request(
            mode=mode,
            kw=kw,
            soc_target=target_soc,
            soc_now=soc if soc is not None else self.reserve_soc,
            soc_min=max(self.reserve_soc, spec.min_soc),
            max_charge=spec.max_charge,
            max_discharge=spec.max_discharge,
            import_limit=min(self.import_limit, 20.0),
        )

    async def _release(self, now: float, data: Data) -> None:
        """Put the battery back to normal, also when the meters cannot be read."""
        battery, m = self.battery, data.meters
        unsent = battery.unsent
        if battery.mode == SELF_USE:
            if None not in (m.batt_in, m.batt_out, m.grid_in, m.grid_out):
                battery.check(now, 0.0, 0.0, None)
            elif not self.control and not unsent and battery.tries >= RELEASE_TRIES:
                # Nobody can see whether it worked. Control is off, so the owner may
                # steer the battery now. The meters tell once they are back.
                return
        if battery.owned:
            await self._battery(now, data, SELF_USE, 0.0, 100.0, "")
            if unsent and not battery.unsent:
                battery.problem = None  # it arrived this time

    def _cancel_requests(self) -> None:
        """Forget what people asked for, so that nothing keeps running."""
        self.override = None
        for load in self.loads.values():
            load.control.run_until = None
        for car in self.cars.values():
            car.end_now()

    async def _act(self, now: float, here: datetime, m: Meters, data: Data) -> None:
        if not self.control:
            self._cancel_requests()
        # Settings can also change while we wait to acquire the actuation lock.
        if data.peak_target and (
            not m.ok
            or m.soc is None
            or self._replan
            or self.override
            or not self.protect_peak
            or not self.allow_grid_charge
            or self.nobody_home
            or self.storm
            or "price" in data.problems
        ):
            data.peak_target = None
            data.weather_risk = None
            data.plan = Plan()
            data.runs_low_at = None
            self.slots = []
            self.bookings.clear()
            for car in self.cars.values():
                car.next_start = None
                car.short_kwh = 0.0
            for load in self.loads.values():
                load.next_start = None
                load.short_kwh = 0.0
            self._replan = True
        if self.phase_control:
            self.phase_control.tick(now, self.spare_order(), data.problems)
        if not m.ok:
            if self._bad_since is None:
                self._bad_since = now
            # Blind is not the same as broken: wait a little, then let go.
            let_go = not self.control or now - self._bad_since >= RELEASE_AFTER_S
            self.guard.blind(now)
            if let_go:
                await self._release(now, data)
            data.stored_spare = None
            data.weather_risk = None
            data.peak_target = None
            data.coast_hours = None
            data.why = f"Waiting for {', '.join(m.missing)}"
            await self._act_blind(now, let_go)
            return
        self._bad_since = None
        await self._run_battery(now, data, m)
        grid_charge = 0.0
        if self.battery.owned and self.battery.mode == CHARGE:
            grid_charge = min(m.batt_in or 0.0, m.grid_in or 0.0)
        site = ev.SiteState(
            ts=now,
            export_kw=m.grid_out or 0.0,
            import_kw=m.grid_in or 0.0,
            battery_in_kw=m.batt_in or 0.0,
            battery_out_kw=m.batt_out or 0.0,
            battery_soc=m.soc if self.has_battery else None,
            # v2 X2: inside a demand window, only the room left in this half hour.
            import_limit_kw=self.foresight.import_limit(self.import_limit),
            grid_charging_kw=grid_charge,
            battery_held=self._holds_for_cars(now)
            or (self.battery.owned and self.battery.mode in (HOLD, CHARGE)),
            battery_to_cars_kw=ev.battery_to_cars(
                (m.batt_out or 0.0) if self.has_battery else 0.0,
                ev.load_with_cars(
                    m.load,
                    pv=(m.pv or 0.0) if self.has_solar else 0.0,
                    grid_in=m.grid_in,
                    grid_out=m.grid_out,
                    battery_kw=(
                        (m.batt_out or 0.0) - (m.batt_in or 0.0)
                        if self.has_battery
                        else 0.0
                    ),
                ),
                (m.pv or 0.0) if self.has_solar else 0.0,
                sum(c.state.home_kw for c in self.cars.values()),
            ),
        )
        flexible = sum(c.state.home_kw for c in self.cars.values() if c.control.ours)
        running = {
            x.key: x.kw for x in self.loads.values() if x.control.ours and x.is_on
        }
        flexible += sum(running.values())
        if data.action != self._shared_action:
            # The battery does something else now, so what it took is old news.
            self.handover.forget()
            self._shared_action = data.action
        start, full = self._share_levels(here)
        share = ev.handover(site.battery_soc, start, full)
        data.spare_share = share if self.has_battery else None
        total = spare = ev.surplus(site, flexible)
        kept = 0.0
        minute = here.hour * 60 + here.minute
        data.stored_spare = self._stored_spare(data)
        feed = self._car_feed()
        # All cars see the same meter snapshot. Reserve increases already
        # ordered on this tick. Reductions only free power once measured.
        held_loads, held_cars = self._pending_power()
        pending = sum(held_loads.values()) + sum(held_cars.values())
        if self.battery.owned and self.battery.mode == CHARGE:
            pending += max(self.battery.kw - (m.batt_in or 0.0), 0.0)
        # First in line sees all the sun the house does not need. The home battery
        # keeps its part when its turn comes, and each one after it gets the rest.
        for key in self.spare_order():
            if key == ev.BATTERY:
                kept = self.handover.keep(
                    site,
                    spare,
                    share,
                    self.battery_spec().max_charge,
                    gradual=full > start,
                )
                spare -= kept
            elif key in self.cars:
                car = self.cars[key]
                previous = held_cars.get(key, 0.0)
                budget = replace(site, import_kw=site.import_kw + pending - previous)
                spare, feed = await self._run_car(
                    now, car, budget, spare, data.cheap, feed, sum(running.values())
                )
                if car.command.on:
                    wanted = car.control.spec.kw(car.command.amps)
                    pending += max(wanted - car.state.home_kw - previous, 0.0)
            else:
                load = self.loads[key]
                running.pop(key, None)
                # A fixed load cannot make use of a fractional booking.
                # A discharging inverter may be instructed to hold this tick.
                previous = held_loads.get(key, 0.0)
                room = (
                    self.import_limit
                    + site.export_kw
                    - site.import_kw
                    - pending
                    + previous
                )
                if site.battery_held or self.battery.mode == CHARGE:
                    room -= site.battery_out_kw
                spare = await self._run_load(
                    now, minute, load, spare, data, room_kw=room
                )
                if load.command.on and not load.is_on:
                    pending += max(load.control.spec.kw - previous, 0.0)
        data.spare_kw = max(total - kept, 0.0)

    def spare_order(self) -> list[str]:
        """Who gets the spare sun, first to last: `battery`, and car and load keys."""
        cars = ev.car_order(
            [
                (
                    k,
                    c.state.soc if c.state.location_ok else None,
                    c.state.location_ok and bool(c.state.charging),
                )
                for k, c in self.cars.items()
            ]
        )
        return ev.spare_order(
            self.options.get(CONF_SPARE_ORDER),
            cars,
            list(self.loads),
            battery=self.has_battery,
        )

    def spare_names(self) -> list[str]:
        """The same order, as the names people gave."""
        names = {k: c.name for k, c in self.cars.items()}
        names.update({k: x.name for k, x in self.loads.items()})
        return [names.get(key, "Home battery") for key in self.spare_order()]

    def _before_battery(self) -> set[str]:
        """Cars and loads that the owner put ahead of the home battery."""
        order = self.spare_order()
        if ev.BATTERY not in order:
            return set()
        return set(order[: order.index(ev.BATTERY)])

    def _follow_stop(self, device: Car | Load) -> None:
        """After an order to stop, keep the time that the switch was last seen off."""
        name = CONF_SWITCH if isinstance(device, Car) else CONF_ENTITY
        entity_id = device.data.get(name)
        if device.command.on is not False or not entity_id:
            return

        @callback
        def look(event: Event[EventStateChangedData]) -> None:
            if self._closing and self._replaced():
                unfollow()
            else:
                self._note_off(device, entity_id, event.data["old_state"])

        if entity_id not in self._seen_off:
            self._seen_off[entity_id] = 0.0
            unfollow = async_track_state_change_event(self.hass, entity_id, look)
        self._note_off(device, entity_id)

    def _note_off(
        self, device: Car | Load, entity_id: str, before: State | None = None
    ) -> None:
        """Keep the time when the switch is off, unless HECS's start is on its way.

        A slow switch still shows off for a while after HECS switched it on. Once HECS
        has closed, nobody else watches for that start. As while HECS runs, one that did
        not show within two minutes failed, and a later start is somebody else's.
        """
        now = dt_util.utcnow().timestamp()
        off = readings.on(self.hass, entity_id) is False
        if self._closing and isinstance(device, Load):
            asked = device.control.awaiting_on
            if asked is not None and now - asked < START_SHOWN_S:
                if readings.on(self.hass, entity_id):
                    device.control.awaiting_on = None  # it worked
                return
            if asked is not None and before is not None and before.state == STATE_OFF:
                off = True  # it was, up to this moment
        if off:
            self._seen_off[entity_id] = now

    def _restarted(self, device: Car | Load) -> bool:
        """Whether somebody else switched it on after HECS last switched it.

        One that was only away for a moment has a new time of change too. So it was
        seen off since HECS asked for that, or a person stands behind the change. What
        became of the order itself says nothing about who started it after that.
        """
        if isinstance(device, Car):
            entity_id, asked = device.data.get(CONF_SWITCH), device.sent_at
        else:
            entity_id, asked = device.data.get(CONF_ENTITY), device.control.switched_at
        state = self.hass.states.get(entity_id) if entity_id else None
        off = self._seen_off.get(entity_id or "", 0.0)
        if (
            isinstance(device, Car)
            and state is not None
            and state.context.user_id is None
            and state.last_changed == device.same_on
        ):
            return False  # its own meter showed the same charge all the time
        if isinstance(device, Load) and device.command.on is not False:
            off = 0.0  # HECS asked for it to be on, and a slow switch showed off first
        return (
            state is not None
            and readings.on(self.hass, entity_id) is True
            and state.last_changed.timestamp() > asked
            and (off >= max(asked, 1.0) or state.context.user_id is not None)
        )

    def _replaced(self) -> bool:
        """Whether HECS was loaded again or deleted, so this one has nothing to do."""
        entry = self.config_entry
        known = self.hass.config_entries.async_get_entry(entry.entry_id)
        return known is None or getattr(entry, "runtime_data", self) is not self

    async def _send(self, device: Car | Load, work: Awaitable[None]) -> None:
        """Carry out one device's command. Its error never stops the other devices.

        A load that does not answer is left after a while, so the others get their
        turn. It is asked again. Half the time for letting go of everything, because
        one load must not use all of that. A car follows its own steps after a failed
        write, and cutting those short could leave its charge current too high. While
        it charges, a minute goes to a lower current and the stop after that is always
        sent. That gets half a minute, so two silent chargers do not use a whole update.
        """
        limit: float | None = SEND_WITHIN_S / 2
        if isinstance(device, Car):
            limit = (
                ANSWER_WITHIN_S + SEND_WITHIN_S / 2 if device.state.charging else None
            )
        try:
            async with asyncio.timeout(limit):
                await work
        except TimeoutError:
            what = "reach the charger" if isinstance(device, Car) else "switch it"
            problem = f"Could not {what}: no answer"
            if problem != device.problem:  # said once, not at every try
                device.problem = problem
                _LOGGER.warning("%s: %s", device.name, problem)
        except Exception as err:
            problem = f"Could not switch it: {str(err) or type(err).__name__}"
            if problem != device.problem:
                device.problem = problem
                _LOGGER.exception("%s: %s", device.name, problem)
        self._follow_stop(device)

    async def _act_blind(self, now: float, let_go: bool) -> None:
        """No meters: finish what people asked for, and stop the rest after a while."""
        site = ev.SiteState(now, 0.0, 0.0)
        dark = self.grid.off and self.control
        for car in self.cars.values():
            stop = dark and car.controllable and car.mode != ev.OFF
            # A charge asked for with an end stops at its end, meters or not.
            due = let_go or car.control.ended or self._morning_active == car.key
            if stop or (
                due
                and (
                    car.mode != ev.NOW
                    or not car.can_start  # its own readings are missing too
                    or not self.control
                    or self._closing
                )
            ):
                car.command = (
                    car.control.stand_down(car.state, site, GRID_OFF)
                    if stop
                    else car.control.decide(ev.OFF, car.state, site, 0.0)
                )
                if stop and (why := self._grid_words(car)):
                    car.command = replace(car.command, reason=why)
                if self._morning_active == car.key and not car.control.ours:
                    self._morning_active = None
                await self._send(car, car.apply(now, Context()))
        if self.control and not (dark or self._closing):
            await self._lower_blind(now)
        alarm = self.alarm
        for load in self.loads.values():
            if alarm and load.kind == KIND_AC and load.controllable:
                load.command = load.control.stop(now, load.is_on, ALARM)
                await self._send(load, load.apply(Context()))
            elif dark and not let_go and load.controllable:
                if load.mode != loads.OFF or load.control.run_until is not None:
                    load.command = load.control.wait_out(now, load.is_on, GRID_OFF)
                    await self._send(load, load.apply(Context()))
            elif let_go or load.control.run_until is not None:
                load.command = load.control.decide(
                    loads.OFF, now, load.is_on, 0.0, room_kw=0.0
                )
                await self._send(load, load.apply(Context()))

    async def _lower_blind(self, now: float) -> None:
        """Meters lost: a charge that carries on is still lowered for its phase.

        It is not paused here, so the lowest current is as low as it goes.
        """
        if (phases := self.phase_control) is None:
            return
        for car in self.cars.values():
            most = phases.bound(car.key)
            if most is None or not car.state.charging or car.mode == ev.OFF:
                continue
            if command := car.control.lower(most, now, PHASE_HELD):
                car.command = command
                phases.took(car.key, command)
                await self._send(car, car.apply(now, Context()))

    def _share_levels(self, here: datetime) -> tuple[float, float]:
        """Charge levels between which the home battery hands the sun to the next.

        Below the first it keeps all it can take. From the second the next in line
        may have it all. When the rest of today's sun easily fills the battery,
        the handover can start early.
        """
        start, full = self.share_from, self.share_full
        left = self.data.solar_left
        soc = self.data.meters.soc
        early = self.options.get(CONF_SHARE_EARLY, True)
        if not early or left is None or soc is None or self.rated <= 0:
            return start, full
        end = midnight(here, 1)
        use = sum(s.load for s in self.slots if s.start < end and s.pv > s.load)
        gap = (95 - soc) / 100 * self.rated
        if left * 0.8 - use > gap * 1.5:
            sooner = min(start, 30.0)
            return sooner, sooner + full - start
        return start, full

    def _pending_power(self) -> tuple[dict[str, float], dict[str, float]]:
        """Unmetered requests already made to loads and chargers, in kW."""
        # A switch can report on before its meter catches up. Keep the
        # unmeasured part of the last request in the common site budget.
        held_loads = {
            x.key: max(x.control.spec.kw - x.kw, 0.0)
            for x in self.loads.values()
            if x.control.ours and (x.is_on or x.control.awaiting_on is not None)
        }
        held_cars = {
            c.key: max(c.control.spec.kw(c.control.amps) - c.state.home_kw, 0.0)
            for c in self.cars.values()
            if c.control.ours and c.state.location_ok
        }
        return held_loads, held_cars

    def battery_room(self, mode: str, m: Meters) -> float:
        """Maximum battery power allowed by the current loads and site limits."""
        net = (m.load or 0.0) - (m.pv or 0.0)
        # The house sensor can miss a charger on another circuit. Remove the
        # battery from the grid balance and honour the more restrictive meter
        # in each direction, even before the next plan.
        metered = (
            (m.grid_in or 0.0)
            - (m.grid_out or 0.0)
            + (m.batt_out or 0.0)
            - (m.batt_in or 0.0)
        )
        spec = self.battery_spec()
        if mode == CHARGE:
            loads_due, cars_due = self._pending_power()
            room = (
                self.import_limit
                - max(net, metered)
                - sum(loads_due.values())
                - sum(cars_due.values())
            )
            return max(0.0, min(spec.max_charge, room))
        if mode == EXPORT and not self._export_limit_unknown:
            room = self.export_limit + min(net, metered)
            return max(0.0, min(spec.max_discharge, room))
        return 0.0

    def _limit_needs_battery(self, m: Meters) -> bool:
        """Whether the house needs more than the import limit and the battery can help.

        Both ways of measuring the house count, as in battery_room. One with an
        unknown reading says nothing. Charge that is kept back is not used for this.
        """
        if m.soc is None or m.soc <= self.battery_spec().min_soc or self._at_reserve(m):
            return False
        needs = 0.0
        if m.load is not None and m.pv is not None:
            needs = m.load - m.pv
        if (
            m.grid_in is not None
            and m.grid_out is not None
            and m.batt_in is not None
            and m.batt_out is not None
        ):
            needs = max(needs, m.grid_in - m.grid_out + m.batt_out - m.batt_in)
        return needs > self.import_limit

    async def _run_battery(self, now: float, data: Data, m: Meters) -> None:
        if not self.has_battery:
            data.action, data.why = SELF_USE, data.plan.reason
            return
        problem, owned = self.battery.problem, self.battery.owned
        self.battery.check(now, m.batt_in or 0.0, m.batt_out or 0.0, m.soc)
        if owned and not self.battery.owned:  # normal again, so the note is over
            persistent_notification.async_dismiss(self.hass, HAND_BACK)
        self.guard.watch_battery(now, m, problem)
        if (test := self.guard.test_order(now, m)) is not None:
            # The battery test leads, also with control off. Never without a preset.
            mode, kw, target, reason = test
            data.action, data.why = mode, reason
            await self._battery(now, data, mode, kw, target, reason, test=True)
            return
        plan = data.plan
        mode, kw, target = plan.action, plan.charge_kw, plan.target_soc or 100.0
        reason = self.guard.storm_note(plan.reason, switch=self.storm_switch)
        uncertain = self.guard.unconfirmed_soc
        # A level this old cannot say when to stop, so it does not sell.
        old_level = "soc" in self.guard.stale_slow
        no_sale = (
            "The battery level has not reported for hours, "
            "so HECS does not sell from the battery"
        )
        if old_level and self.allow_export:
            reason = f"{reason}. {no_sale}"
        elif self._no_sale and self.allow_export:
            # What is sold has to be bought back, so either price can stop a sale.
            no_buy = amber_price_missing(
                self.hass, self.options.get(CONF_PLAN) or {}, self.tariff, local(now)
            )
            reason = f"{reason}. {NO_LIVE_BUY if no_buy else NO_LIVE_SALE}"
        if self.override and self.override_over(now, m):
            self.override = None
            self._replan = True
        if self.override:
            mode, kw = self.override.mode, self.override.kw
            target, reason = self.override.target_soc, "Because you asked"
        if mode == EXPORT:
            # The limit now, so a flexible-export sensor that lowers it is obeyed.
            kw = self.battery_room(mode, m)
            # Some inverters accept only a power setting. Enforce the
            # advertised end of the sale here as well as the owner's floor.
            floor = max(
                self.reserve_soc,
                self.storm_soc if self.storm else 0.0,
                self.battery_spec().min_soc,
                plan.target_soc or 0.0,
            )
            if uncertain is not None and self.battery.mode == EXPORT:
                floor = max(floor, self.battery.target_soc)
            target = floor
            sell = self.guard.sell_price(local(now), data)
            if old_level:
                mode, reason = SELF_USE, no_sale
            elif sell is not None and sell < 0 and not self.override:
                # A plan step has one average price, and the live price can go below
                # zero inside it. An unknown price is not below zero: the plan goes on.
                mode = SELF_USE
                reason = (
                    "The price to sell is below zero now, so the battery runs the house"
                )
            elif kw < 0.2:
                mode, reason = SELF_USE, "The sun already fills the export limit"
                if self._export_limit_unknown:
                    reason = (
                        "The export limit cannot be read, so the battery does not sell"
                    )
            elif (m.soc is not None and m.soc <= floor) or (
                uncertain is not None and uncertain <= floor
            ):
                mode, reason = SELF_USE, "The battery has sold all it can spare"
        if mode == CHARGE:
            kw = min(kw, self.battery_room(mode, m))
            if self._charge_target_reached(m, target):
                mode, reason = HOLD, f"Reached {target:.0f}%, holding it"
            elif kw < 0.2:
                mode, reason = HOLD, "The house is near its power limit"
        if mode == HOLD and self._limit_needs_battery(m):
            # On hold the grid would run the whole house, above the owner's limit.
            mode, kw = SELF_USE, 0.0
            reason = "The house is above its import limit, so the battery helps"
        if (
            uncertain is not None
            and mode in (CHARGE, EXPORT)
            and (
                self.battery.mode != mode
                or (mode == CHARGE and uncertain >= self.battery.target_soc)
            )
        ):
            mode, kw, reason = SELF_USE, 0.0, "Waiting for the battery level to settle"
        # The storm reserve is worth any price. So is what a person asked for.
        reserve = self.storm and m.soc is not None and m.soc < self.storm_soc
        wanted = self.override or (mode == CHARGE and reserve)
        if mode in (CHARGE, EXPORT) and not wanted:
            here, home = local(now), self.options.get(CONF_PLAN) or {}
            event = any(start <= here < end for start, end, _ in self.tariff.events)
            if amber_price_missing(
                self.hass, home, self.tariff, here, selling=mode == EXPORT
            ):
                mode, kw, reason = SELF_USE, 0.0, NO_AMBER_PRICE
            elif (
                mode == CHARGE
                and not event
                and amber_demand_window(self.hass, home.get(CONF_LIVE_IMPORT)) is None
            ):
                mode, kw, reason = SELF_USE, 0.0, DEMAND_UNKNOWN
        elif mode == HOLD and not (
            self.override or reserve or self.foresight.goals(now)
        ):
            here, home = local(now), self.options.get(CONF_PLAN) or {}
            event = any(start <= here < end for start, end, _ in self.tariff.events)
            if amber_price_missing(self.hass, home, self.tariff, here):
                # A typed price is no reason to keep the battery idle and buy for the
                # house at a price nobody knows.
                mode, kw, reason = SELF_USE, 0.0, NO_AMBER_PRICE
            elif (
                not event
                and amber_demand_window(self.hass, home.get(CONF_LIVE_IMPORT)) is None
            ):
                # The window may be on, and there the grid must not run the house.
                mode, kw, reason = SELF_USE, 0.0, DEMAND_NO_HOLD
        for_car = False
        if (
            mode == SELF_USE
            and (car := self._bought_car(now))
            and not self._sun_to_store(now, m)
        ):
            if self._limit_needs_battery(m) and self._car_draws_too_much():
                # The car should make the room and does not. The limit comes first.
                kw, self.battery.helped_at = 0.0, now
                reason = "The house is above its import limit, so the battery helps"
            else:
                mode, kw, for_car = HOLD, 0.0, True
                reason = f"Keeping the battery for the house while {car} charges"
        if (
            mode in (CHARGE, HOLD)
            and not self.override
            and amber_demand_window(
                self.hass, (self.options.get(CONF_PLAN) or {}).get(CONF_LIVE_IMPORT)
            )
        ):
            # The network charges for the highest use in this window. The battery
            # runs the house so that the grid peak stays low.
            mode, kw, reason = SELF_USE, 0.0, DEMAND_WINDOW
        if mode == SELF_USE and self._at_reserve(m) and self.inverter.can(HOLD):
            # The inverter itself only knows the owner's lowest level, not this one.
            mode = HOLD
            reason = "The battery is at its reserve, so the grid is running the house"
        data.action, data.why = mode, reason
        data.action_charge_kw = kw if mode == CHARGE else 0.0
        if (aside := self.guard.aside(now)) is not None:
            # Something else steers the battery. One order gives it back to normal,
            # then nothing more is sent. An order that did not arrive is still owed:
            # it is sent again until it does, and also when HECS stops.
            data.why = aside
            if self.hass.state is CoreState.running:
                if self.guard.give_back():
                    self.battery.tries = 0
                if self.battery.owned:
                    await self._battery(
                        now, data, SELF_USE, 0.0, 100.0, aside, hold_off=True
                    )
            return
        if self.inverter.preset is None or not self.control:
            if mode != SELF_USE:
                if self.watch_only:
                    where = "watching only"
                elif not self.control:
                    where = "learning mode, control is off"
                else:
                    where = "no inverter control"
                data.why = f"{reason} (advice only: {where})"
        elif not self.inverter.can(mode):
            mode = SELF_USE
        # The car already draws bought power, so the hold does not wait its turn. After
        # helping with the limit it does, or each short peak would send two orders.
        if now - self.battery.helped_at < MIN_DWELL_S:
            for_car = False
        urgent = mode == HOLD and (for_car or self.battery.mode in (CHARGE, EXPORT))
        await self._battery(now, data, mode, kw, target, reason, urgent=urgent)

    def _holds_for_cars(self, now: float) -> bool:
        """Whether the home battery is kept for the house while a car buys power.

        Only where HECS can hold it: control on, an inverter that can hold, no test
        running, nothing else steering the battery and nobody asking for something
        else. Not inside a demand window either: there the battery runs the house
        so that the grid peak stays low, and the car gets the room left on the grid.
        The same while nobody knows whether the window is on.
        """
        demand = self.foresight.demand
        return (
            self.has_battery
            and self.control
            and self.inverter.preset is not None
            and self.inverter.can(HOLD)
            and self.override is None
            and not self.guard.selftest.active
            and self.guard.aside(now) is None
            and not (demand is not None and demand.headroom is not None)
            and amber_demand_window(
                self.hass, (self.options.get(CONF_PLAN) or {}).get(CONF_LIVE_IMPORT)
            )
            is False
        )

    def _bought_car(self, now: float) -> str | None:
        """A car charging on bought power, which the home battery must not run.

        Only a car that really charges: one asked to start that did not must not
        keep the battery from the house.
        """
        if not self._holds_for_cars(now):
            return None
        for car in self.cars.values():
            command = car.command
            if (
                car.can_start
                and car.state.ready
                and car.control.ours
                and car.state.charging
                and command.on
                and command.reason in ev.BOUGHT
            ):
                return car.name
        return None

    def _car_draws_too_much(self) -> bool:
        """Whether a car that HECS charges draws clearly more than it was told."""
        return any(
            car.control.ours
            and car.state.charging
            # The voltage may be a little higher than the one in the settings.
            and car.state.home_kw > car.control.spec.kw(car.control.amps) * 1.1
            for car in self.cars.values()
        )

    def _sun_to_store(self, now: float, m: Meters) -> bool:
        """Whether the sun covers the house and the car, with some left to store.

        Not every inverter charges in a hold, so this sun would be sold. The battery
        has nothing to give then either. Both ways of measuring count, as in
        battery_room, and an unknown reading is no spare sun. A hold that has begun
        stays for a while, so that clouds do not send order after order.
        """
        if (
            m.load is None
            or m.pv is None
            or m.grid_in is None
            or m.grid_out is None
            or m.batt_in is None
            or m.batt_out is None
        ):
            return False
        spare = min(m.pv - m.load, m.grid_out - m.grid_in + m.batt_in - m.batt_out)
        if self.battery.mode != HOLD:
            return spare > 0.2
        if m.soc is None or m.soc >= FULL_SOC:
            return False
        return spare > 0.5 and now - self.battery.since >= MIN_DWELL_S

    def _at_reserve(self, m: Meters) -> bool:
        """Whether the house would now use power that is kept back."""
        floor = max(self.reserve_soc, self.storm_soc if self.storm else 0.0)
        if m.soc is None or floor <= self.battery_spec().min_soc:
            return False
        slack = 2.0 if self.battery.mode == HOLD else 0.0
        level = m.soc
        if self.guard.unconfirmed_soc is not None:
            level = min(level, self.guard.unconfirmed_soc)
        return level <= floor + slack and (m.load or 0.0) >= (m.pv or 0.0)

    async def _battery(
        self,
        now: float,
        data: Data,
        mode: str,
        kw: float,
        target: float,
        reason: str,
        *,
        test: bool = False,
        hold_off: bool = False,
        urgent: bool = False,
    ) -> None:
        permitted = self.control and not hold_off
        permitted = (permitted or test) and self.inverter.preset is not None
        if self.hass.state is not CoreState.running:
            return  # the inverter's own entities may not be there yet
        if self._running_since is None:
            self._running_since = now
        settling = now - self._running_since < SETTLE_S and self.override is None
        settling = settling and not test and not urgent
        if settling and permitted and mode not in (SELF_USE, self.battery.mode):
            data.why = f"{reason} (waiting a moment after the start)"
            return
        order = self.battery.want(
            now,
            mode,
            kw,
            target,
            permitted=permitted,
            reason=reason,
            asked=test or urgent or self.override is not None,
            ceiling_kw=self.battery_room(mode, data.meters)
            if mode in (CHARGE, EXPORT)
            else None,
            once=self.watch_only or (not self.control and self.guard.taken_over()),
        )
        if order is None:
            if permitted and mode not in (SELF_USE, self.battery.mode):
                data.why = f"{reason} (waiting a few minutes after the last change)"
            return
        _LOGGER.debug("Battery: %s %.1f kW, %s", order.mode, order.kw, order.reason)
        aside = not test and self.guard.aside(now) is not None
        # Written down first, so a power cut cannot leave an order nobody remembers.
        self.battery.unsent = True  # until it has arrived
        await self.store.async_save(self._dump())
        try:
            async with asyncio.timeout(SEND_WITHIN_S):
                await self.inverter.send(
                    self._request(order.mode, order.kw, order.target_soc),
                    Context(),
                )
        except Exception as err:
            problem = what_failed(err)
            self.battery.failed(problem)
            data.problems["inverter"] = (
                f"The inverter did not take the order: {problem}"
            )
            if aside and self.battery.tries == RELEASE_TRIES:
                persistent_notification.async_create(
                    self.hass,
                    "HECS stepped aside, but could not put the battery back to normal "
                    f"({problem}). HECS keeps trying. If this does not go away, please "
                    "set the inverter to self-use in its own app.",
                    title="Check your battery",
                    notification_id=HAND_BACK,
                )
            return
        self.battery.unsent = False
        if order.mode == SELF_USE:
            self.save_soon()  # or the next start would send it once more
        self.guard.sent()
        persistent_notification.async_dismiss(self.hass, HAND_BACK)
        if aside:
            # It arrived. Whatever the battery does now is the other controller's.
            self.battery.owned, self.battery.problem = False, None
            self.save_soon()

    def _charge_target_reached(self, m: Meters, target: float) -> bool:
        """Stop on either reading. Planning still uses only the filtered level."""
        uncertain = self.guard.unconfirmed_soc
        return (m.soc is not None and m.soc >= target) or (
            uncertain is not None and uncertain >= target
        )

    def override_over(self, now: float, m: Meters) -> bool:
        """Whether a request from a person has been carried out."""
        o = self.override
        if o is None:
            return True
        reached = o.mode == CHARGE and self._charge_target_reached(m, o.target_soc)
        return now >= o.until or reached

    def _evening_window(self, here: datetime, car: Car) -> bool:
        """Only an explicit evening choice can use tomorrow's solar early."""
        return (
            car.key in self.evening_solar
            and 15 <= here.hour < 23
            and car.mode in (ev.SOLAR, ev.CHEAP)
            and not self.data.cheap
        )

    def _morning_request(
        self, now: float, car: Car, site: ev.SiteState
    ) -> MorningBudget | None:
        """Preview or allow a battery-only top-up for one confirmed parked car."""
        here = local(now)
        evening = self._evening_window(here, car)
        if not evening and (
            car.key not in self.morning_solar
            or car.mode != ev.SOLAR
            or 5 <= here.hour < 22
        ):
            return None
        if (
            not car.can_start
            or car.state.soc is None
            or car.raw_soc is None
            or car.state.charging is None
        ):
            return MorningBudget(
                0, "Waiting for the car at home, its plug and charge level"
            )
        # That its own charger has a lower limit is no reason to stop this car.
        note = f"{car.name}: {OWN_LIMIT}"
        faults = any(
            key != f"car_{car.key}" or not text.startswith(note)
            for key, text in self.data.problems.items()
            if key not in stuck_watch.KEYS  # a warning only
        )
        if (
            not self.has_solar
            or not self.has_battery
            or self.storm
            or self.nobody_home
            or self.override
            or self.guard.aside(now)
            or self.guard.selftest.active
            or self.guard.unconfirmed_soc is not None
            or not self.data.ok
            or self.data.action != SELF_USE
            or self.foresight.goals(now)
            or self.tariff.live
            or self.tariff.events
            or self.tariff.dynamic_import
            or self.tariff.dynamic_export
            or any(s.sell != 0 or s.buy < 0 for s in self.data.plan.slots)
            or self.allow_export
            or self.foresight.demand
            or self.foresight.demand_problem
            or self._replan
            or faults
            or site.import_kw > 0.05
            or site.grid_charging_kw > 0
            or self._morning_active not in (None, car.key)
            or any(
                c is not car
                and c.state.location_ok
                and (c.state.charging or c.command.on)
                for c in self.cars.values()
            )
        ):
            return MorningBudget(0, "Keeping the home battery for the house")
        if car.state.charging and not car.control.ours:
            return MorningBudget(0, ev.NOT_SURE if car.control.unsure else ev.OTHERS)
        pack = self.foresight.spec(self.battery_spec())
        charger = car.control.spec
        least = charger.min_amps if charger.adjustable else charger.max_amps
        needed = ev.energy_needed(
            car.pack_kwh, max(car.state.soc, car.raw_soc), car.target_soc
        )
        cases = three_days(
            self.solar.relative_std, self.load_model.relative_std, self.trim.value
        )
        _, sun, use = self.foresight.scenarios(cases)[0]
        # Bound the present rate separately from the forecast. A concurrent
        # house load or a second charger may have reduced physical headroom.
        home = max(0.0, site.battery_out_kw - car.state.home_kw)
        maximum = min(
            charger.kw(charger.max_amps),
            pack.max_discharge - home,
            site.import_limit_kw - site.import_kw - home,
        )
        since = car.control.above_since
        wait = max(
            0.0,
            ev.START_HOLD_S - (now - since if since is not None else 0.0),
            car.control.restart_wait - (now - car.control.stopped_at),
        )
        return morning_budget(
            here,
            self.data.plan.slots,
            pack,
            soc=site.battery_soc,
            start_wait_s=wait,
            reserve_soc=self.reserve_soc,
            margin_kwh=self.margin.value,
            solar_factor=sun,
            load_factor=use,
            max_kw=maximum,
            min_kw=charger.kw(least),
            needed_kwh=needed,
            evening=evening,
            running=self._morning_active == car.key,
            departure=car.learned_ready(here) or self._deadline(here, car.ready_by),
        )

    async def _run_car(
        self,
        now: float,
        car: Car,
        site: ev.SiteState,
        spare: float,
        cheap: bool,
        feed: float,
        running_kw: float,
    ) -> tuple[float, float]:
        """Decide for one car. Returns the spare sun and battery feed left over."""
        booking = self.bookings.get(car.key)
        mode = car.mode if self.control and car.controllable else ev.OFF
        # v2 X2: wait while this half hour heads for a new monthly high. Charge
        # now is the owner's own ask, so it keeps the whole house limit.
        paused = self.foresight.car_pauses(car, mode)
        if mode == ev.NOW:
            site = replace(site, import_limit_kw=self.import_limit)
        dark = self.grid.off and mode != ev.OFF  # no charge starts in an outage
        paused = paused and not dark
        previous_top_up = self._morning_active
        advice = self._morning_request(now, car, site)
        evening = self._evening_window(local(now), car)
        top_up = (
            advice.kw
            if advice and mode in (ev.SOLAR, ev.CHEAP) and not (paused or dark)
            else 0.0
        )
        ended = self._morning_active == car.key and not top_up
        if ended:
            self._morning_active = None
        # Drop a previous HECS top-up promptly at the deadline or loss of
        # headroom. Never cancel a user's explicit Charge now or other mode.
        cancel = ended and (mode == ev.SOLAR or (mode == ev.CHEAP and not cheap))
        permitted = (
            feed
            if car.from_battery and mode == ev.SOLAR and self._morning_active is None
            else 0.0
        )
        if advice:
            permitted = top_up
        most = (
            self.phase_control.bound(car.key)
            if self.phase_control and mode != ev.OFF
            else None
        )
        car.command = (
            car.control.decide(
                ev.OFF if paused or cancel else ev.SOLAR if top_up else mode,
                car.state,
                site,
                spare,
                cheap=cheap,
                booked=bool(booking and 0 in booking.slots),
                feed_kw=permitted,
                battery_budget_kw=top_up or None,
                running_kw=running_kw,
                sun_share=1.0 if advice else self._sun_share(car),
                most_amps=most,
            )
            if not dark
            else car.control.stand_down(car.state, site, GRID_OFF)
        )
        if car.command.reason == ev.FED:
            if top_up:
                self._morning_active = car.key
                car.command = replace(
                    car.command,
                    reason="Evening top-up from spare storage"
                    if evening
                    else "Topping up before morning solar",
                )
            feed = 0.0  # one car at a time, so the battery is drawn gently
        elif self._morning_active == car.key and not car.command.on:
            self._morning_active = None
        if most is not None:
            car.command = self._phase_words(car, car.command, most)
        if self.watch_only and not car.command.on:
            booked = bool(booking and 0 in booking.slots)
            word = self._car_watch(car, booked, spare, cheap)
            if advice and car.can_start:
                note = (
                    f"would top up at up to {advice.kw:.1f} kW "
                    + ("this evening" if evening else "before morning solar")
                    if advice.kw
                    else advice.reason
                )
                word = f"{WATCHING_ONLY}: {note}"
            car.command = replace(car.command, reason=word)
        elif (
            car.state.location_ok
            and mode == ev.OFF
            and car.mode != ev.OFF
            and not car.command.on
        ):
            word = "Learning: control is off"
            if not car.controllable:
                word = (
                    "Using the car's own timer"
                    if car.has_timer and self.control and car.mode == ev.SMART
                    else "Watching: no charger control"
                )
            car.command = replace(car.command, reason=word)
        if (
            car.has_timer
            and car.timer.hands_off
            and car.mode == ev.SMART
            and self.control
        ):
            car.command = replace(
                car.command,
                reason="Timer changed by hand. Leave Smart and select it again to resume.",
            )
        if car.state.ready and car.returning is None:
            car.control.ended = False  # acted on, or not ours to stop
        if paused:  # v2 X2
            car.command = replace(car.command, reason=PAUSED)
        if self.grid.off and (why := self._grid_words(car)):
            car.command = replace(car.command, reason=why)
        # A short break in location or plug is not evidence of a new session. Keep
        # the deadline only while the charger still proves continuity.
        gap = car.gap or car.state.home is None or car.state.plugged is None
        if previous_top_up == car.key and car.control.ours and gap:
            self._morning_active = car.key
        if self._morning_active != previous_top_up:
            self.save_soon()
        if self.phase_control:
            self.phase_control.took(car.key, car.command)
        await self._send(car, car.apply(now, Context()))
        # Keep the car's place in line while a load completes its minimum run.
        sent = car.command.amps if car.command.on else 0
        spare -= car.control.spec.kw(max(sent, car.command.claim_amps))
        return spare, feed

    @staticmethod
    def _phase_words(car: Car, command: ev.CarCommand, most: int) -> ev.CarCommand:
        """Say that the phase is why, where the usual words would blame another."""
        spec = car.control.spec
        least = spec.min_amps if spec.adjustable else spec.max_amps
        if command.on and command.amps >= most:
            return replace(command, reason=PHASE_HELD)
        reason = command.reason
        limited = reason in (ev.NEAR_LIMIT, ev.PAUSED_LIMIT) or (
            reason.startswith("Waiting for ") and reason.endswith("spare sun")
        )
        if not command.on and most < least and limited:
            return replace(command, reason=PHASE_PAUSED)
        return command

    def _grid_words(self, car: Car) -> str | None:
        """Why this car waits in an outage. None keeps the words it has."""
        state = car.state
        if not state.location_ok or state.plugged is not True or car.mode == ev.OFF:
            return None
        if self.watch_only:
            return f"{WATCHING_ONLY}: the grid is off"
        if not self.control or not (car.controllable or car.has_timer):
            return None
        if car.control.power_fault:
            return None  # that warning matters more
        # A charger still drawing while HECS stops it is not somebody else's.
        ours = car.control.ours or car.command.on is False
        ours = ours or bool(car.stopping) or car.reset_pending
        return ev.OTHERS if state.charging and not ours else GRID_OFF

    def _sun_share(self, car: Car) -> float:
        """The car's share of spare sun. Full sun while the battery level is unknown."""
        if self.has_battery and self.data.meters.soc is None:
            return 1.0  # the battery might be what pays for the rest
        return car.sun_share

    @staticmethod
    def _car_watch(car: Car, booked: bool, spare: float, cheap: bool) -> str:
        """A car's status in Watch only: what HECS would do, and that it will not."""
        state, spec = car.state, car.control.spec
        if state.home is False:
            return f"{WATCHING_ONLY}: car is away"
        if not state.location_ok:
            return f"{WATCHING_ONLY}: car location is unknown"
        if state.plugged is not True:
            return (
                f"{WATCHING_ONLY}: not plugged in"
                if state.plugged is False
                else f"{WATCHING_ONLY}: plug status is unknown"
            )
        if not state.ready:
            return f"{WATCHING_ONLY}: waiting for fresh charger readings"
        if state.charging and not car.control.ours and car.mode != ev.NOW:
            return f"{WATCHING_ONLY}: charging outside HECS"
        if car.mode == ev.OFF:
            return WATCHING_ONLY
        if car.control.power_fault:
            return f"{WATCHING_ONLY}: check charger power and reconnect the car"
        if state.soc is not None and state.soc >= state.target_soc:
            return f"{WATCHING_ONLY}: charge target reached"
        least = car.reference_amps
        grid_ok = state.soc is None or state.soc < state.grid_soc
        if grid_ok and (booked or (car.mode == ev.CHEAP and cheap)):
            return f"{WATCHING_ONLY}: would charge now"
        if spare >= spec.kw(least):
            if not car.controllable and not spec.adjustable:
                return f"{WATCHING_ONLY}: spare sun covers the configured minimum"
            return f"{WATCHING_ONLY}: spare sun could charge it now"
        return WATCHING_ONLY

    def _load_watch(
        self, load: Load, booked: bool, spare: float, cheap: bool, wanted: bool = True
    ) -> str:
        """A load's status in Watch only: what HECS would do, and that it will not."""
        if load.is_on is None:
            return f"{WATCHING_ONLY}: no reading from it"
        if load.is_on:
            kw = self.insight.switched_kw(load)  # a quiet meter at rest says 0
            return f"{WATCHING_ONLY}: running, {kw:.1f} kW"
        if not wanted or (load.controllable and load.mode == loads.OFF):
            return WATCHING_ONLY
        if booked:
            return f"{WATCHING_ONLY}: would run now"
        if spare >= load.control.spec.kw:
            return f"{WATCHING_ONLY}: spare sun could run it now"
        if cheap:
            return f"{WATCHING_ONLY}: power is cheap now"
        return WATCHING_ONLY

    def _car_feed(self) -> float:
        """KW the home battery may give a car now.

        Only energy the plan never touches before the sun has filled the battery
        again counts, less the learned safety margin. Never while the battery is
        being held or charged, and never while power is cheap anyway.
        """
        data, slots = self.data, self.data.plan.slots
        if not self.has_battery or data.cheap or data.action != SELF_USE or not slots:
            return 0.0
        spec = self.battery_spec()
        full = min(FULL_SOC, spec.max_soc - 2.0)
        lowest, dipped, refilled = slots[0].soc, False, False
        for slot in slots:
            if slot.action == CHARGE:
                return 0.0  # the refill would be bought, so nothing here is spare
            if dipped and slot.soc >= full:
                refilled = True
                break
            dipped = dipped or slot.soc < full
            lowest = min(lowest, slot.soc)
        if dipped and not refilled:
            return 0.0  # nothing would put it back
        storm = self.storm_soc if self.storm else 0.0
        floor = max(self.reserve_soc, spec.min_soc, storm)
        spare = max(lowest - floor, 0.0) / 100 * spec.capacity - self.margin.value
        running = any(c.command.reason == ev.FED for c in self.cars.values())
        return ev.battery_feed(spare, running)

    async def _run_load(
        self,
        now: float,
        minute: int,
        load: Load,
        spare: float,
        data: Data,
        *,
        room_kw: float = float("inf"),
    ) -> float:
        """Decide for one load. Returns the spare sun left over."""
        load.occupied = self.house != HOUSE_AWAY and not self.nobody_home
        alarm = self.alarm
        if alarm and load.kind == KIND_AC:
            load.command = (
                load.control.stop(now, load.is_on, ALARM)
                if load.controllable
                else loads.LoadCommand(None, ALARM)
            )
            if load.controllable:
                await self._send(load, load.apply(Context()))
            return spare
        if load.key in self._mapping_conflicts:
            # HECS takes back what it started, and starts nothing.
            load.command = load.control.stop(
                now, load.is_on, "Not controlled, because its switch is used twice"
            )
            await self._send(load, load.apply(Context()))
            return spare
        asked = load.control.run_until is not None
        wanted = load.mode != loads.OFF or asked
        if self.grid.off and self.control and load.controllable and wanted:
            load.command = load.control.wait_out(now, load.is_on, GRID_OFF)
            await self._send(load, load.apply(Context()))
            if load.command.on is False:
                self.save_soon()
            if load.is_on and load.control.ours:
                spare -= max(load.kw, load.control.spec.kw)
            return spare
        booking = self.bookings.get(load.key)
        booked = bool(booking and 0 in booking.slots)
        satisfied = load.done
        allowed = load.allowed(minute) and not self._house_blocks(load)
        sun = spare
        mode = load.mode if self.control else loads.OFF
        if not load.controllable:
            if load.kind == KIND_AC:
                self._advise(load, spare, data)
            not_now = ""
            if self.grid.off:
                not_now = GRID_OFF
            elif satisfied:
                not_now = loads.DONE
            elif self._house_blocks(load):
                not_now = "Not needed while the house is empty"
            elif not allowed:
                not_now = "Outside its allowed hours"
            tip = self._tip(load, spare, data, not_now)
            if self.watch_only:
                tip = f"{WATCHING_ONLY}. {tip}"
            load.command = loads.LoadCommand(None, tip)
            return spare
        if load.kind == KIND_AC:
            self._advise(load, spare, data)
            advice = load.advice
            sun = spare if advice else 0.0  # never run it blindly
            booked = bool(advice and advice.action == "run")
            satisfied = bool(advice and advice.action != "run")
            if mode == loads.CHEAP:
                booked = booked and data.cheap
            if mode in (loads.SMART, loads.CHEAP):
                mode = loads.SMART
            if self.nobody_home and mode != loads.OFF:
                # An empty house is only worth cooling with sun nobody wants.
                soc = data.meters.soc
                full = not self.has_battery or (soc is not None and soc >= 95)
                mode, booked = loads.SOLAR, False
                sun = spare if advice and full else 0.0
        load.command = load.control.decide(
            mode,
            now,
            load.is_on,
            sun,
            cheap=data.cheap,
            booked=booked,
            allowed=allowed,
            satisfied=satisfied,
            room_kw=room_kw,
        )
        if load.kind == KIND_AC and load.command.reason in (
            loads.DONE,
            loads.WAITING,
        ):
            load.command = replace(
                load.command,
                reason=load.advice.reason if load.advice else NO_ADVICE,
            )
        elif (
            self._house_blocks(load)
            and load.command.reason == "Outside its allowed hours"
        ):
            load.command = replace(
                load.command, reason="Not needed while the house is empty"
            )
        if self.watch_only and not load.command.on:
            word = self._load_watch(
                load,
                booked,
                sun,
                data.cheap and load.kind != KIND_AC,
                wanted=allowed and not satisfied,
            )
            if self.grid.off and load.mode != loads.OFF:
                word = f"{WATCHING_ONLY}: the grid is off"
            load.command = replace(load.command, reason=word)
        elif not self.control and load.mode != loads.OFF and load.command.on is None:
            load.command = replace(load.command, reason="Learning: control is off")
        # v2 X2: a flexible load waits while this half hour heads for a new
        # monthly high. It is switched off only if HECS switched it on.
        self.foresight.hold_load(load, mode, now)
        await self._send(load, load.apply(Context()))
        if load.kind == KIND_AC and self.control and not self.watch_only:
            await self._send(load, load.follow_home(Context()))
        if load.command.on is False:
            self.save_soon()  # or a crash makes our stop look like one by hand
        if load.command.on and load.problem and load.started is False:
            load.control.ours = False
            load.control.awaiting_on = None
        if load.command.on or (load.is_on and load.control.ours):
            spare -= max(load.kw, load.control.spec.kw)
        return spare

    @staticmethod
    def _tip(load: Load, spare: float, data: Data, not_now: str = "") -> str:
        """What to tell the owner of a load HECS can watch but not switch.

        `not_now` says why this is no time to run it, whatever the sun and the
        price do.
        """
        if load.is_on is None:
            return "No reading from its power sensor"
        if load.kind == KIND_AC:
            advice = load.advice
            if advice is None:
                return NO_ADVICE
            if advice.action == "run" and not load.is_on:
                return not_now or f"Worth switching on now. {advice.reason}"
            return str(advice.reason)
        if load.is_on:
            return f"Running, {load.kw:.1f} kW"
        if not_now:
            return not_now
        if spare >= load.control.spec.kw:
            return "There is enough spare solar power to run it now"
        if data.cheap:
            return "Power is cheap now"
        return "Off. No spare sun or cheap power right now"

    def _stored_spare(self, data: Data) -> float | None:
        """KWh in the battery that the plan does not need in the next 12 hours."""
        if not self.has_battery or not data.plan.slots or data.meters.soc is None:
            return None
        spec = self.battery_spec()
        # A future top-up is not energy the house can spare right now.
        now = dt_util.utcnow().timestamp()
        lowest = data.meters.soc
        for slot in data.plan.slots:
            start = slot.start.timestamp()
            if start >= now + 12 * 3600:
                break
            if start + slot.hours * 3600 > now:
                lowest = min(lowest, slot.soc)
        floor = max(
            self.reserve_soc, spec.min_soc, self.storm_soc if self.storm else 0.0
        )
        return max(lowest - floor, 0.0) / 100 * spec.capacity

    def _advise(self, load: Load, spare: float, data: Data) -> None:
        """Ask the house physics whether running the air-con now saves money."""
        load.advice = None
        data.coast_hours = None
        load.choose_direction(data.t_in, data.t_out)
        if data.t_in is None or not self.slots:
            return
        now = dt_util.utcnow().timestamp()
        ahead = [s for s in self.slots if s.start.timestamp() + s.hours * 3600 > now][
            :24
        ]
        if not ahead or ahead[0].start.timestamp() > now + 1:
            return
        first = min(
            ahead[0].hours,
            (ahead[0].start.timestamp() + ahead[0].hours * 3600 - now) / 3600,
        )
        weather = [(s.t_out, s.sun) for s in ahead if s.t_out is not None]
        if len(weather) != len(ahead):
            return
        _, too_hot, heat_to, too_cold = load.comfort
        if data.t_in > too_hot:
            load.cooling = True
        elif data.t_in < too_cold:
            load.cooling = False
        else:
            load.cooling = max(w[0] for w in weather) - too_hot >= too_cold - min(
                w[0] for w in weather
            )
        typed: list[tuple[float, float]] = [(float(t or 0), s) for t, s in weather]
        load.advice = advise(
            self.thermal,
            cooling=load.cooling,
            t_in=data.t_in,
            comfort=too_hot if load.cooling else too_cold,
            pre_target=load.cool_target if load.cooling else heat_to,
            weather=typed,
            prices=[s.buy for s in ahead],
            surplus_kw=spare,
            ac_kw=load.control.spec.kw,
            step_h=0.5,
            first_step_h=first,
            running=bool(load.is_on and load.control.ours),
            stored_kwh=(
                data.stored_spare * self.battery_spec().one_way
                if data.stored_spare is not None
                else None
            ),
        )
        data.coast_hours = self.thermal.coast_hours(
            data.t_in,
            too_hot if load.cooling else too_cold,
            typed,
            0.5,
            load.cooling,
            first_step_h=first,
        )

    # ----------------------------------------------------- numbers for people

    def _day_load(self, start: datetime, end: datetime) -> float:
        """Count elapsed hours, including time changes and partial hours."""
        stop = int(end.timestamp())
        return sum(
            self.expected_load(local(ts)) * min(3600, stop - ts) / 3600
            for ts in range(int(start.timestamp()), stop, 3600)
        )

    def _outlook_numbers(self, here: datetime, data: Data) -> None:
        if self.has_solar:
            solar = self.solar.live(here.timestamp(), self.solar_slots())
            today, tomorrow = midnight(here, 1), midnight(here, 2)
            now = here.timestamp()
            made = sum(
                r.pv for r in self.ledger.between(midnight(here).timestamp(), now)
            )
            left = 0.0
            for slot, kwh in solar.items():
                if slot + SLOT_S > now and slot < today.timestamp():
                    left += kwh * min((slot + SLOT_S - now) / SLOT_S, 1.0)
            # After sunset, a forecast that only spoke of this morning still counts.
            dawn = midnight(here).timestamp()
            known = any(dawn <= slot < today.timestamp() for slot in solar)
            data.solar_left = left if known else None
            data.solar_today = made + left if known else None
            next_solar = [
                kwh
                for slot, kwh in solar.items()
                if today.timestamp() <= slot < tomorrow.timestamp()
            ]
            data.solar_tomorrow = sum(next_solar) if next_solar else None
        day = midnight(here, 1)
        data.load_tomorrow = self._day_load(day, midnight(here, 2))
        today_key = here.date().isoformat()
        if self.expect.get("day") != today_key:
            start = midnight(here)
            self.expect = {
                "day": today_key,
                "fair": here.hour < 7,
                "solar": data.solar_today,
                "load": self._day_load(start, day),
                "control": self.control,
            }

    async def _keep_days(self, here: datetime) -> None:
        """Write down the days that ended, and add up what follows from them."""
        today = here.date()
        rows = list(self.ledger.rows.values())
        try:
            if await self.hass.async_add_executor_job(
                self.daybook.update, rows, self.tariff, local, today
            ):
                await self.days_store.async_save(self.daybook.dump())
            self.payback = {
                item.key: payback(item, self.daybook, today)
                for item in self.payback_items
            }
            self.year = year_view(self.daybook, today)
        except Exception:
            self.payback, self.year = {}, None
            _LOGGER.exception("Could not add up the past days")

    def _money(self, here: datetime, data: Data) -> None:
        now = here.timestamp()
        start = midnight(here)
        first = start.replace(day=1).timestamp()
        # A saved hour can start before local midnight and end after it.
        rows = self.ledger.between(first - 3600, now + 3600)
        rows = rows_since(rows, first, now, self.tariff, local)
        today = rows_since(rows, start.timestamp(), now, self.tariff, local)
        data.today = bill(today, self.tariff, local, (start.timestamp(), now))
        known = min(self.ledger.rows, default=now)
        data.month = bill(rows, self.tariff, local, (first, now), known)
        data.gap_month = cost_gap(rows, self.tariff, local)
        solar_error = self.solar.day_error.value if self.has_solar else None
        data.trust = trust(
            self.load_model.days_learned, solar_error, self.load_model.day_error.value
        )

    def _health(self, now: float, m: Meters, data: Data) -> None:
        """Collect what is wrong, in plain words."""
        problems = data.problems
        for key in (
            "meters",
            "forecast",
            "inverter",
            "panels",
            "sums",
            "battery_sign",
            "outdoor",
            "house_meter",
            "alarm",
            "export_limit",
            "grid_sensor",
        ):
            problems.pop(key, None)
        if self.grid.silent(dt_util.utcnow().timestamp()):
            problems["grid_sensor"] = (
                "The grid sensor gives no answer. It last said the grid is off, so "
                "HECS still waits"
                if self.grid.off
                else "The grid sensor gives no answer, so HECS cannot tell whether "
                "the grid is off"
            )
        limit_sensor = self.options.get(CONF_EXPORT_LIMIT_ENTITY)
        unit = self._export_limit_unit()
        instead = "so the fixed export limit is used instead"
        if self._export_limit_unknown:
            instead = (
                "and no fixed export limit is set, so HECS does not sell from the "
                "battery"
            )
            problems["export_limit"] = (
                f"The export limit sensor gives no usable reading {instead}"
            )
        if readings.number(self.hass, limit_sensor) is not None and (
            unit not in POWER_UNITS
        ):
            problems["export_limit"] = (
                f"The export limit sensor reads in {unit or 'no unit'}, not W, kW "
                f"or MW, {instead}"
            )
        outdoor = self.options.get(CONF_OUTDOOR)
        old = readings.age(self.hass, [outdoor] if outdoor else None)
        if old is not None and old > OUTDOOR_MAX_AGE_S:
            problems["outdoor"] = (
                f"The outside temperature has not been reported for {old / 3600:.0f} "
                "hours, so the forecast is used instead"
            )
        quiet = readings.age(self.hass, self.options.get(CONF_LOAD_POWER), oldest=True)
        if quiet is not None and quiet > STALE_AFTER_S:
            problems["house_meter"] = (
                f"The house power sensor has not reported for {quiet / 60:.0f} minutes, "
                "so the other meters are used to work out what the house uses"
            )
        if self.alarm:
            problems["alarm"] = (
                "A smoke or gas alarm is on, so the air conditioning is kept off"
            )
        if m.missing:
            problems["meters"] = (
                self.links.problem or f"No reading from: {', '.join(m.missing)}"
            )
        stale = now - self.forecasts.good_at
        # A home never asked is told at once: nothing is late, nothing was sent.
        unasked = self.forecasts.problems.get(OPEN_METEO) is NOT_ASKED
        alone = unasked and len(self.forecasts.problems) == 1
        waiting = self.has_solar or self.forecasts.problems
        if stale > 6 * 3600 and waiting and not alone:
            detail = "; ".join(f"{k}: {v}" for k, v in self.forecasts.problems.items())
            problems["forecast"] = f"No new forecast for over 6 hours ({detail})"
        elif unasked:
            problems["forecast"] = NOT_ASKED[0].upper() + NOT_ASKED[1:]
        if self.battery.problem:
            problems["inverter"] = self.battery.problem
        if self._dead or self.weak_strings:
            names = [self._friendly(e) for e in self._dead]
            names += [
                f"{self._friendly(e)} ({drop:.0%} below normal)"
                for e, drop in self.weak_strings
                if e not in self._dead
            ]
            problems["panels"] = f"Check these panels: {', '.join(names)}"
        rows = self.ledger.between(now - 3 * DAY_S, now)
        error = balance_error(rows)
        if error is not None and error > 0.15:
            problems["sums"] = (
                f"Energy in and out differ by {error:.0%}. A meter is wrong or flipped"
            )
        if self.has_battery and battery_sign_ok(rows, self.rated) is False:
            problems["battery_sign"] = (
                "The battery level rises when the meter says it is emptying. "
                "Flip the battery direction in the settings. After that this goes "
                "away by itself, within a day of normal battery use"
            )
        for car in self.cars.values():
            problems.pop(f"car_{car.key}", None)
            if car.key in self._mapping_conflicts:
                problems[f"car_{car.key}"] = (
                    f"{car.name}: charging blocked. Check for shared vehicle sensors or controls in settings."
                )
            elif car.problem:
                problems[f"car_{car.key}"] = f"{car.name}: {car.problem}"
            elif car.control.power_fault and car.state.plugged is not False:
                problems[f"car_{car.key}"] = (
                    f"{car.name}: charging is blocked because its power could not be checked. Check the charger, then unplug the car and plug it in again."
                )
            problems.pop(f"carmeter_{car.key}", None)
            if words := car.match.problem:
                problems[f"carmeter_{car.key}"] = f"{car.name}: {words}"
        for load in self.loads.values():
            problems.pop(f"load_{load.key}", None)
            if load.key in self._mapping_conflicts:
                problems[f"load_{load.key}"] = (
                    f"{load.name}: not controlled. Another car or load in HECS uses the same switch. Give each its own switch in settings."
                )
            elif load.problem:
                problems[f"load_{load.key}"] = f"{load.name}: {load.problem}"
            elif load.kind == KIND_POOL and load.is_on and load.powered is not True:
                problems[f"load_{load.key}"] = (
                    f"{load.name}: switch is on but pump power is unconfirmed. Runtime paused."
                )
        self.guard.problems(now, data)
        for key in stuck_watch.KEYS:
            problems.pop(key, None)
        try:
            problems.update(self.stuck.problems(now, self._linked))
        except Exception:
            # A warning must never interrupt a control tick.
            self.stuck = StuckWatch(self)
            _LOGGER.exception("Could not look for stuck sensors")
        self._repairs()

    def _stage(self, now: float, data: Data) -> None:
        """Learning mode, ready for control, or in control."""
        if self.since is None:
            self.since = now
        watched = (now - self.since) / DAY_S
        learned = self.load_model.days_learned
        data.days_to_go = days_to_go(learned, watched)
        data.stage = stage(
            watch_only=self.watch_only,
            control=self.control,
            days_learned=learned,
            days_watched=watched,
            # A sensor that looks stuck is a warning, and decides nothing.
            healthy=all(k in stuck_watch.KEYS for k in data.problems),
        )

    def _friendly(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.name if state else entity_id

    def _repairs(self) -> None:
        for key in ("sums", "battery_sign", "inverter", "export_limit"):
            detail = self.data.problems.get(key)
            if detail:
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    key,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=key,
                    translation_placeholders={"detail": detail},
                )
            else:
                ir.async_delete_issue(self.hass, DOMAIN, key)

    # ------------------------------------------------------------- once a day

    def _remember_morning(self, here: datetime) -> None:
        """Freeze the forecast early in the day, so it is judged fairly later."""
        today = here.date().isoformat()
        if self.morning.get("day") == today or not self.has_solar:
            return
        start, end = midnight(here).timestamp(), midnight(here, 1).timestamp()
        tables: dict[str, dict[str, float]] = {}
        for name, table in self.forecasts.solar.items():
            hours: dict[str, float] = {}
            for slot, kwh in table.items():
                if start <= slot < end:
                    key = str(local(slot).hour)
                    hours[key] = hours.get(key, 0.0) + kwh
            if hours:
                tables[name] = hours
        if tables:
            blend = {
                slot: kwh
                for slot, kwh in self.solar_slots().items()
                if start <= slot < end
            }
            self.morning = {
                "day": today,
                "fair": here.hour < 7,
                "tables": tables,
                "total": sum(blend.values()),
            }

    async def _end_of_day(self, here: datetime) -> None:
        """Learn from yesterday."""
        yesterday = self._day or here.date() - timedelta(days=1)
        self._day = here.date()
        start = dt_util.start_of_local_day(yesterday)
        rows = self.ledger.between(
            start.timestamp(), midnight(dt_util.as_local(start), 1).timestamp()
        )
        self.learn_day(yesterday, rows)
        try:  # v2 X2: how careful to be with the solar forecast
            self.foresight.end_of_day(yesterday, rows)
        except Exception:
            _LOGGER.exception("Could not learn the solar caution")
        await self._judge(yesterday, rows)
        self.weak_strings = self.strings.end_day()
        for load in self.loads.values():
            load.control.new_day()
        self.guard.new_day()
        for listener in self.day_listeners:
            try:
                listener()
            except Exception:
                # A report on the day must never stop the day from being closed.
                _LOGGER.exception("A job at the end of the day failed")
        self._replan = True
        await self.async_save()

    def _today_ratio(self, now: float) -> float:
        """How far the house has run from its forecast since midnight.

        1 until the day looks like the ones the correction was tested on: from
        the split hour on, with most of the morning measured.
        """
        here = local(now)
        if here.hour < SPLIT_HOUR:
            return 1.0
        start = dt_util.start_of_local_day(here.date()).timestamp()
        rows = self.ledger.between(start, now)
        good = [r for r in rows if r.complete and self.use_known(r)]
        if self.house == HOUSE_NORMAL:
            # An hour does not say whether it was Away or Guests, so once that is
            # over there is nothing to compare it with.
            good = [r for r in good if not r.unusual_s]
        else:
            # Nor can hours of the other one be compared with the setting of now.
            other = self.insight.other_until()
            good = [r for r in good if not r.unusual_s or r.ts >= other]
        hours = by_clock_hour(good, [r.base_load for r in good])
        if len([h for h in hours if h < SPLIT_HOUR]) < MORNING_HOURS:
            return 1.0
        measured = [r for r in good if r.t_out is not None]
        temps = by_clock_hour(measured, [float(r.t_out or 0) for r in measured])
        rest, weekday = self.rest_day(here.date()), here.weekday()
        # The forecast this corrects has Away or Guests in it already, and the AI's say.
        extra = self.house_factor() - 1
        house = by_clock_hour(
            good, [1 + extra * min(r.unusual_s / r.seconds, 1.0) for r in good]
        )
        predicted = sum(
            self.load_model.predict(h, rest, temps.get(h), weekday) * house[h]
            for h in hours
        )
        predicted *= self.ai_vote(here.date().isoformat())[2]
        return InDay.ratio(sum(hours.values()), predicted, len(hours))

    def sun_measured(self, day: date, rows: list[HourRow]) -> bool:
        """Whether every hour of real sun on a finished day was measured.

        The forecast is for the whole day, so a sun hour missing from the readings
        would look like a miss. A gap at dawn or dusk leaves no row between two
        others, so the hours with sun in that morning's forecast count as well.
        """
        have = {r.ts for r in rows if r.complete}
        least = REAL_SUN * sum(r.pv for r in rows)
        sunny = [r.ts for r in rows if r.pv > least]
        if sunny and any(
            ts not in have for ts in range(min(sunny), max(sunny) + 1, 3600)
        ):
            return False
        expected: set[int] = set()
        if self.morning.get("day") == day.isoformat():
            for table in self.morning["tables"].values():
                least = REAL_SUN * sum(table.values())
                expected |= {int(hour) for hour, kwh in table.items() if kwh > least}
        # A saved hour that starts at half past touches two clock hours.
        return not any(
            ts not in have and expected & {local(ts).hour, local(ts + 3599).hour}
            for ts in day_hours(day)
        )

    def not_learned(self) -> str | None:
        """Why the house model did not learn yesterday, in plain words."""
        today = dt_util.now().date()
        start, end = (
            dt_util.start_of_local_day(day).timestamp()
            for day in (today - timedelta(days=1), today)
        )
        if not self.ledger.rows or min(self.ledger.rows) > start + 3600:
            return "HECS learns a day once it is over, and has not seen a whole day yet"
        # A saved hour can start before local midnight and end after it.
        good = [r for r in self.ledger.between(start, end) if r.complete]
        return why_not_learned(
            len(good),
            sum(self.use_known(r) for r in good),
            sum(r.unusual_s for r in good) > UNUSUAL_DAY_S,
            self.data.meters.missing if self.data.meters else (),
        )

    def learn_day(self, day: date, rows: list[HourRow]) -> None:
        """Teach the models one finished day."""
        good = [r for r in rows if r.complete]
        if len(good) < DAY_HOURS:
            return
        # Only house use is in doubt in an unclear hour. Its sun still counts.
        clear = [r for r in good if self.use_known(r)]
        hours = by_clock_hour(clear, [r.base_load for r in clear])
        measured = [(r, r.t_out) for r in clear if r.t_out is not None]
        temps = by_clock_hour([r for r, _ in measured], [t for _, t in measured])
        # What the house was set to on that day counts, not what it is set to now.
        if sum(r.unusual_s for r in good) <= UNUSUAL_DAY_S:
            rest, weekday = self.rest_day(day), day.weekday()
            predicted = {
                h: self.load_model.predict(h, rest, temps.get(h), weekday)
                for h in hours
            }
            # Scored before learning, so the day is a fair test of the forecast.
            if self.load_model.days_learned >= 7:
                self.in_day.score(hours, predicted)
                # By hour, so only hours measured on both days are compared.
                self.load_skill.score(weekday, hours, predicted)
            self.load_model.learn_day(hours, temps, rest, weekday)
        if self.morning.get("day") != day.isoformat() or not self.morning.get("fair"):
            return
        actual = sum(r.pv for r in good)
        throttled = sum(r.throttled_s for r in good) > 1800
        whole = self.sun_measured(day, rows)
        if whole:
            for name, table in self.morning["tables"].items():
                self.solar.skill(name).score_day(sum(table.values()), actual, throttled)
        else:
            _LOGGER.info(
                "Some sun hours of %s were not measured, so its forecast is not scored",
                day,
            )
        if throttled:
            return
        total = float(self.morning["total"])
        if whole and total > 2:
            self.solar.day_error.update(abs(actual - total) / total)
        merged: dict[int, float] = {}
        for table in self.morning["tables"].values():
            for key, kwh in table.items():
                merged[int(key)] = merged.get(int(key), 0.0) + kwh
        self.solar.shade.learn(merged, by_clock_hour(good, [r.pv for r in good]))

    def _judge_inputs(
        self, day: date
    ) -> (
        tuple[str, list[HourRow], list[Slot], list[Slot], float, BatterySpec, Limits]
        | None
    ):
        """A finished day as the planner would have seen it, had it known."""
        start = dt_util.start_of_local_day(day)
        end = midnight(dt_util.as_local(start), 1)
        rows = self.ledger.between(start.timestamp(), end.timestamp())
        if not rows:
            return None
        before = self.ledger.rows.get(rows[0].ts - 3600)
        start_soc = before.soc if before and before.soc is not None else rows[0].soc
        if start_soc is None:
            return None

        stops = self.foresight.selling_stops(dt_util.utcnow().timestamp())

        def as_slot(row: HourRow) -> Slot:
            buy, sell, tier = planned_rates(row, self.tariff, local)
            lossy = stops and sell < 0  # not sold, so it costs nothing
            when = local(row.ts)
            return Slot(
                when, 1.0, row.pv, row.load, buy, sell, stopped=lossy, tier=tier
            )

        # What came after midnight: the hours already measured, then the forecast.
        after: list[HourRow] = []
        for row in self.ledger.between(end.timestamp(), end.timestamp() + 24 * 3600):
            if not row.complete or row.ts != rows[-1].ts + 3600 * (len(after) + 1):
                break
            after.append(row)
        edge = local(rows[-1].ts + 3600 * (len(after) + 1))
        # The forecast starts now. It only follows on if the measured hours reach it.
        joins = bool(self.slots) and self.slots[0].start - edge <= timedelta(hours=1)
        forecast = [s for s in self.slots if s.start >= edge] if joins else []
        later = [as_slot(r) for r in after] + forecast[: 2 * (24 - len(after))]
        limits = replace(self.limits(), storm_soc=0.0)
        return (
            day.isoformat(),
            rows,
            [as_slot(r) for r in rows],
            later,
            start_soc,
            self.battery_spec(),
            limits,
        )

    async def _judge(self, day: date, rows: list[HourRow]) -> None:
        """Plan yesterday again with hindsight, and learn how careful to be."""
        if not self.has_battery:
            return
        inputs = self._judge_inputs(day)
        if inputs is None:
            return
        look = await self.hass.async_add_executor_job(look_back, *inputs)
        if look is None:
            return
        self.hindsight = remember(self.hindsight, look)
        good = [r for r in rows if r.complete]
        seen = self.expect if self.expect.get("day") == day.isoformat() else {}
        usual = sum(r.unusual_s for r in good) <= UNUSUAL_DAY_S
        # Only a day HECS ran from start to end says anything about its own caution.
        # And only a day measured in full: a hole in the meters looks like a loss.
        ran = bool(seen.get("control") and self.control)
        if seen:
            look = replace(look, run_by=HECS_RAN if ran else OTHERS_RAN)
            self.hindsight = remember(self.hindsight, look)
        ours = ran and self.override is None
        if ours and usual and len(good) == len(rows):
            self.trim.learn(look)
        sun_miss = use_miss = None
        if seen.get("fair"):
            solar, load = seen.get("solar") or 0.0, seen.get("load") or 0.0
            throttled = sum(r.throttled_s for r in good) > 1800
            # An hour nobody measured is neither less sun nor less use.
            if solar > 2 and not throttled and self.sun_measured(day, rows):
                sun_miss = sum(r.pv for r in good) / solar - 1
            known = {r.ts for r in good if self.use_known(r)}
            whole = known.issuperset(day_hours(day))
            if load > 1 and usual and whole:
                use_miss = sum(r.base_load for r in good) / load - 1
        self.review = {
            "day": look.day,
            "text": reason(look, sun_miss, use_miss),
            "sun_miss": sun_miss,
            "use_miss": use_miss,
        }

    async def async_catch_up(self, days: int = 14) -> int:
        """Judge recent days that have no verdict yet. Returns how many were added."""
        if not self.has_battery:
            return 0
        today = dt_util.now().date()
        known = {look.day for look in self.hindsight}
        added = 0
        newest = None
        for back in range(days, 0, -1):
            day = today - timedelta(days=back)
            if day.isoformat() in known:
                continue
            inputs = self._judge_inputs(day)
            if inputs is None:
                continue
            look = await self.hass.async_add_executor_job(look_back, *inputs)
            if look is not None:
                self.hindsight = remember(self.hindsight, look)
                newest = look
                added += 1
        # The score and the review describe the same day. With no forecast kept
        # for a caught-up day, the review cannot speak about the sun or the use.
        if newest is not None and (self.review.get("day") or "") < newest.day:
            self.review = {
                "day": newest.day,
                "text": reason(newest, None, None),
                "sun_miss": None,
                "use_miss": None,
            }
        return added

    async def _refresh_holidays(self, today: date) -> None:
        """Ask the Workday sensor about the coming days, then about the past ones."""
        # Bills look back two months at most, so older days are dropped.
        oldest = today - timedelta(days=HOLIDAY_KEEP_DAYS)
        self.holidays = {d: v for d, v in self.holidays.items() if d >= oldest}
        entity_id = self.options.get(CONF_WORKDAY)
        if not entity_id or not self.hass.services.has_service("workday", "check_date"):
            return
        try:
            async with asyncio.timeout(SEND_WITHIN_S):
                for offset in (*range(-1, 3), *range(-2, -HOLIDAY_KEEP_DAYS - 1, -1)):
                    day = today + timedelta(days=offset)
                    if day in self.holidays or day.weekday() >= 5:
                        continue
                    answer = await self.hass.services.async_call(
                        "workday",
                        "check_date",
                        {"entity_id": entity_id, "check_date": day.isoformat()},
                        blocking=True,
                        return_response=True,
                    )
                    found: Any = (answer or {}).get(entity_id)
                    if isinstance(found, dict) and "workday" in found:
                        self.holidays[day] = not found["workday"]
        except Exception as err:  # a fault in Workday must never stop the start
            _LOGGER.debug("Workday did not answer: %s", err)

    # ------------------------------------------------------ things people ask

    async def async_charge_battery(
        self, target_soc: float, kw: float | None, hours: float
    ) -> None:
        """Charge the battery from the grid now."""
        if not self.has_battery or not self.inverter.can(CHARGE):
            raise HomeAssistantError("HECS cannot charge this battery from the grid")
        if not self.control:
            raise HomeAssistantError("Turn on HECS control first")
        self._replan = True
        self.override = Override(
            CHARGE,
            dt_util.utcnow().timestamp() + hours * 3600,
            min(kw or 1e9, self.battery_spec().max_charge),
            target_soc,
        )
        self.save_soon()
        persistent_notification.async_dismiss(self.hass, "hecs_charge_ended")
        await self.async_request_refresh()

    async def async_charge_car(
        self,
        key: str,
        target_soc: float | None,
        hours: float | None = None,
        kwh: float | None = None,
    ) -> None:
        """Charge a car now, whatever the price, for a time or an amount if given."""
        car = self.cars[key]
        if hours is not None and kwh is not None:
            raise ServiceValidationError("Give hours or kWh, not both")
        if not self.control:
            raise HomeAssistantError("Turn on HECS control first")
        if not car.controllable:
            raise HomeAssistantError(
                f"HECS cannot start {car.name}. Set up a charging switch or start and stop actions first."
            )
        if car.state.plugged is False:
            raise HomeAssistantError(f"{car.name} is not plugged in")
        if not car.location_ok:
            raise HomeAssistantError(f"Cannot confirm {car.name} is at home")
        if not car.can_start or not car.state.ready:
            raise HomeAssistantError(
                f"Cannot confirm {car.name} is plugged in with current readings"
            )
        if kwh is not None:
            if not car.data.get(CONF_POWER):
                raise HomeAssistantError(
                    f"HECS cannot measure the energy going into {car.name}. "
                    "Add its charging power sensor, or give hours."
                )
            if car.home_charge_power() is None:
                raise HomeAssistantError(
                    f"Cannot read the charging power of {car.name} right now"
                )
        car.charge_now()
        if target_soc is not None:
            car.target_soc = target_soc
        if hours is not None or kwh is not None:
            now = dt_util.utcnow().timestamp()
            car.ask = Ask.new(now, hours, kwh)
            car.ask.add(now, car.home_charge_power())
        self.save_soon()
        self.replan()

    async def async_end_charge_for(self, key: str) -> None:
        """End a charge that has an end, right now. Nothing else is touched."""
        self.cars[key].end_ask()
        self.save_soon()
        self.replan()

    async def async_run_load(self, key: str, minutes: float | None) -> None:
        """Run a load now for a while, then go back to its mode."""
        load = self.loads[key]
        if not load.controllable:
            raise HomeAssistantError(
                f"HECS can only watch {load.name}. Give it a switch to run it."
            )
        if key in self._mapping_conflicts:
            raise HomeAssistantError(
                f"HECS does not control {load.name}. "
                "Another car or load uses the same switch."
            )
        if not self.control:
            raise HomeAssistantError("Turn on HECS control first")
        usual = load.control.spec.daily_minutes or 60
        load.control.run_for(dt_util.utcnow().timestamp(), minutes or usual)
        self.save_soon()
        self.replan()

    async def async_back_to_auto(self) -> None:
        """Forget everything people asked for."""
        self._cancel_requests()
        for load in self.loads.values():
            load.control.hands_off = False
        self.foresight.clear_once()  # v2 X2: the one-off battery goal too
        self.save_soon()
        self.replan()

    def set_event(self, start: datetime, end: datetime, price: float) -> None:
        """Use a special price for a while, such as a free-power hour."""
        # Offers refer to unique instants. Local clock windows, in contrast,
        # apply on both occurrences of a repeated time.
        start, end = dt_util.as_utc(start), dt_util.as_utc(end)
        kept = [e for e in self.tariff.events if e[1] <= start or e[0] >= end]
        self.tariff.events = [*kept, (start, end, price)]
        self.data.next_change = None
        self.save_soon()
        self.replan()

    def clear_events(self) -> None:
        """Forget every special price."""
        self.tariff.events = []
        self.data.next_change = None
        self.save_soon()
        self.replan()

    def best_time(
        self, minutes: float, kw: float, before: datetime | None
    ) -> dict[str, Any]:
        """Cheapest unbroken time to run something."""
        need = kw * minutes / 60
        # A slot that starts before this moment must also end before it.
        latest = local(before.timestamp() // SLOT_S * SLOT_S) if before else None
        job = Job("x", kw, need, latest=latest, contiguous=True)
        spare = spare_energy(self.data.plan)
        if len(spare) != len(self.slots) or not self.slots:
            raise HomeAssistantError("There is no plan yet. Try again in a minute")
        # What the plan buys already counts against a daily limit.
        bought = [made.grid_in for made in self.data.plan.slots]
        bookings, _ = schedule(
            [job], self.slots, spare, self.import_limit, counted=bought
        )
        found = bookings[0].starts(self.slots)
        if found is None:
            raise HomeAssistantError("It does not fit before that time")
        now_cost, used = 0.0, Used()
        for slot, buys in zip(self.slots, bought, strict=True):
            used.charge(slot.tier, buys)
        for slot, sun in zip(self.slots, spare, strict=True):
            kwh = min(kw * slot.hours, need)
            now_cost += slot_cost(slot, sun, kwh)
            now_cost += used.charge(slot.tier, max(kwh - sun, 0.0))
            need -= kwh
        end = local(found.timestamp() + minutes * 60)
        return {
            "start": found.isoformat(timespec="minutes"),
            "end": end.isoformat(timespec="minutes"),
            "cost": round(bookings[0].cost, 2),
            "cost_if_started_now": round(now_cost, 2),
        }

    def priced_rows(self, days: int) -> list[HourRow]:
        """Complete hours whose real price can still be told."""
        now = dt_util.utcnow().timestamp()
        rows = [r for r in self.ledger.between(now - days * DAY_S, now) if r.complete]
        if not self.tariff.live:
            return rows
        # The special price of an earlier fixed plan is also kept, but it was no
        # live price: then fewer seconds are live than were kept.
        kept, live = self.ledger.kept_s, self.ledger.live_s
        return [
            r
            for r in rows
            if r.price_in is not None and live.get(r.ts, 0.0) + 1 >= kept.get(r.ts, 0.0)
        ]

    @property
    def company_plans(self) -> list[Tariff]:
        """Checked plans sold where the house is, compared without being added."""
        taken = {self.tariff.name, *(p.name for p in self.other_plans)}
        # A local import offer does not establish eligibility for a buyback scheme.
        # Only an explicitly added plan can change the house's export terms.
        return [
            replace(
                build_tariff(o, self.is_holiday),
                export_rate=self.tariff.export_rate,
                export_windows=list(self.tariff.export_windows),
            )
            for o in company_plans(self.hass.config.time_zone, taken)
        ]

    def compare(
        self, days: int
    ) -> tuple[int, list[tuple[str, float | None]], dict[str, float | None]]:
        """(days of history, cost on each plan cheapest first, best case per plan).

        The cost is None for a plan that cannot be compared. The best case is the
        cost with the battery timed in hindsight for that plan's prices.
        """
        now = dt_util.utcnow().timestamp()
        rows = self.priced_rows(days)
        if len(rows) < 24:  # too few live prices: compare the other plans
            known = {r.ts for r in rows}
            rows = [
                r if r.ts in known else replace(r, price_in=None)
                for r in self.ledger.between(now - days * DAY_S, now)
                if r.complete
            ]
        own = replace(self.tariff, events=[], dynamic_import=[], dynamic_export=[])
        plans = [own, *self.other_plans, *self.company_plans]
        # On a fixed plan only a special price is kept, and never as a live one.
        kept, live = self.ledger.kept_s, self.ledger.live_s
        special = {
            r.ts
            for r in rows
            if not own.live
            and r.ts in kept
            and not live.get(r.ts)
            and r.ts >= self.live_until
        }
        demand: float | None = None if self.foresight.demand_problem else 0.0
        if tracker := self.foresight.demand:
            this, last = tracker.dump(), self.foresight.last_month
            peaks = {this["month"]: this["peak"]}
            if last:
                peaks[last["month"]] = last["kw"]
            demand = demand_charge(rows, tracker.spec, peaks, local)
        costs = compare_plans(rows, plans, local, own, special, demand)
        best = (
            retimed_costs(
                rows,
                plans,
                self.battery_spec(),
                self.limits(),
                local,
                own,
                special,
                demand=demand is None or tracker is not None,
                sales_stop=self.foresight.selling_stops(now),
                # A stop does not wait for this: the best case is then left out.
                stopped=lambda: self._closing,
            )
            if self.has_battery
            else {}
        )
        return days_of_use(rows), costs, best

    def measured_round_trip(self) -> float | None:
        """Round-trip efficiency over the last month."""
        now = dt_util.utcnow().timestamp()
        # SoC belongs to the end of its hour. Pair every energy interval
        # with its own start and end so a gap cannot become a battery loss.
        hours = 0
        charged = discharged = change = 0.0
        for row in self.ledger.between(now - 30 * DAY_S, now):
            before = self.ledger.rows.get(row.ts - 3600)
            if (
                not row.complete
                or row.ts + 3600 > now
                or row.soc is None
                or before is None
                or not before.complete
                or before.soc is None
            ):
                continue
            charged += row.batt_in
            discharged += row.batt_out
            change += row.soc - before.soc
            hours += 1
        if hours < 48:
            return None
        return round_trip(charged, discharged, self.battery_spec().capacity, change)

    @property
    def custom_inverter(self) -> bool:
        """Whether the owner wrote the inverter actions."""
        return self.options.get(CONF_INVERTER) == CUSTOM

    @property
    def ai_entity(self) -> str | None:
        """The AI Task entity used for the second opinion, if any."""
        return self.options.get(CONF_AI_TASK)

    @property
    def ai_calendar(self) -> str | None:
        """The calendar the owner lets the AI read, if any."""
        return self.options.get(CONF_AI_CALENDAR) if self.ai_entity else None

    def _restore_ai(self, saved: dict[str, Any]) -> None:
        """Keep paired errors and forecasts only for the same task and calendar."""
        if not self.ai_entity:
            return
        today = dt_util.now().date()
        days = [(today + timedelta(days=n)).isoformat() for n in (-1, 0, 1)]
        current = saved.get("ai")
        if isinstance(current, dict) and current.get("day") in days:
            # Even legacy storage can prevent a duplicate request tonight.
            self.ai = {"day": current["day"]}
        if saved.get("ai_source") != [self.ai_entity, self.ai_calendar]:
            return
        # Older accuracy scores could include partial days. Requalify on
        # complete pairs, retaining the request marker above across upgrades.
        if not self.comparison.restore(saved.get("ai_comparison")):
            return
        self.ai_error.load(saved.get("ai_error"))
        self.own_error.load(saved.get("own_error"))
        pending = saved.get("ai_pending")
        if not isinstance(pending, dict):
            return
        for day in days:
            pair = pending.get(day)
            if not isinstance(pair, dict):
                continue
            values = {
                key: saved_number(pair.get(key), -1.0)
                for key in ("solar", "load", "own_solar", "own_load")
            }
            if (
                min(values.values()) >= 0
                and max(values["solar"], values["load"]) <= 500
            ):
                self.ai_pending[day] = values
        if isinstance(current, dict) and self.ai:
            day = self.ai["day"]
            self.ai.update(self.ai_pending.get(day, {}))
            note = current.get("note")
            if isinstance(note, str):
                self.ai["note"] = note[:250]

    def offer_ai_setup(self) -> None:
        """One local, dismissible invitation after upgrading an existing setup."""
        if not self._offer_ai or self.ai_invited:
            return
        persistent_notification.async_create(
            self.hass,
            "HECS can compare an optional AI forecast with its own. "
            "Open [Devices & services](/config/integrations/integration/hecs), "
            "then select Configure and AI second opinion. "
            "You can keep using HECS locally. Nothing is sent unless you opt in.",
            title="Compare energy forecasts",
            notification_id="hecs_ai_setup",
        )
        self.ai_invited = True
        self.save_soon()

    async def async_save_ai_usage(self) -> None:
        """Write and confirm a reservation before contacting an external provider."""
        expected = self.ai_usage.dump()
        await self.store.async_save(self._dump())
        # Storage can log a write error without raising it to the caller.
        check: Store[dict[str, Any]] = Store(
            self.hass, 1, f"{DOMAIN}.{self.config_entry.entry_id}"
        )
        data = await check.async_load()
        if not isinstance(data, dict) or data.get("ai_usage") != expected:
            raise OSError("Could not confirm AI request allowance")

    def reset_ai_evidence(self) -> None:
        """A different model has to earn its score again."""
        self.ai_error = Ewma(alpha=0.2, low=0.0, high=5.0)
        self.own_error = Ewma(alpha=0.2, low=0.0, high=5.0)
        self.ai_pending.clear()
        self.ai.clear()
        self.comparison = Comparison(self)
        self.save_soon()

    def record_ai_baseline(self, tomorrow: str) -> None:
        """Freeze both policy inputs before the external request."""
        self.comparison.capture(tomorrow)

    def record_ai_result(
        self, day: str, ai: dict[str, float], pv: float, used: float
    ) -> None:
        """Use the measured day exactly once."""
        self.comparison.record(day, ai, pv, used)

    def ai_vote(self, day: str | None = None) -> tuple[float, float, float]:
        """The say the AI has earned, and what it does to the sun and the use.

        Nothing moves unless the owner switched this on, the AI has been scored
        for ten days, and its guesses have been closer than the ones made here.
        Without a day it is about the latest answer.
        """
        ai = self.ai
        if day is not None and ai.get("day") != day:
            # At 20:30 the answer about tomorrow takes over. Today's pair is kept
            # until it is scored, so it still counts for the rest of today.
            ai = {"day": day, **self.ai_pending.get(day, {})}
        if (
            not self.ai_entity
            or self.options.get(CONF_AI_VOTE) is not True
            or ai.get("day")
            not in {
                dt_util.now().date().isoformat(),
                (dt_util.now().date() + timedelta(days=1)).isoformat(),
            }
            or "load" not in ai
            or self.ai_error.n != self.own_error.n
            or self.comparison.suspension() is not None
        ):
            return 0.0, 1.0, 1.0
        share = opinion.weight(
            self.ai_error.value, self.own_error.value, self.ai_error.n
        )
        solar_ok, load_ok = self.comparison.channels()
        return (
            share if solar_ok or load_ok else 0.0,
            opinion.factor(
                share if solar_ok else 0.0, ai.get("solar"), ai.get("own_solar")
            ),
            opinion.factor(
                share if load_ok else 0.0, ai.get("load"), ai.get("own_load")
            ),
        )
