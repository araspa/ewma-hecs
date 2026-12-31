# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Constants and option keys."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "hecs"
NAME: Final = "EWMA + HECS"

TICK_S: Final = 30
PLAN_EVERY_S: Final = 300
FORECAST_EVERY_S: Final = 3600
SLOT_MINUTES: Final = 30
HORIZON_HOURS: Final = 36
STALE_AFTER_S: Final = 900
SAVE_EVERY_S: Final = 900

# What the house has
CONF_HAS_SOLAR: Final = "has_solar"
CONF_HAS_BATTERY: Final = "has_battery"

# Meters. Every power option is a list of entity ids that are added together.
CONF_GRID_LAYOUT: Final = "grid_layout"
CONF_GRID_POWER: Final = "grid_power"
CONF_GRID_IMPORT: Final = "grid_import"
CONF_GRID_EXPORT: Final = "grid_export"
CONF_GRID_BOUGHT: Final = "grid_bought"  # the meter's own energy counters
CONF_GRID_SOLD: Final = "grid_sold"
CONF_NO_EXPORT: Final = "no_export"
CONF_GRID_FLIP: Final = "grid_flip"
CONF_LOAD_POWER: Final = "load_power"
CONF_SOLAR_POWER: Final = "solar_power"
CONF_SOLAR_STRINGS: Final = "solar_strings"
CONF_BATTERY_LAYOUT: Final = "battery_layout"
CONF_BATTERY_POWER: Final = "battery_power"
CONF_BATTERY_CHARGE: Final = "battery_charge"
CONF_BATTERY_DISCHARGE: Final = "battery_discharge"
CONF_BATTERY_FLIP: Final = "battery_flip"
CONF_BATTERY_SOC: Final = "battery_soc"
LAYOUT_NET: Final = "net"
LAYOUT_SPLIT: Final = "split"

# Battery and inverter
CONF_CAPACITY: Final = "capacity"
CONF_MAX_CHARGE: Final = "max_charge"
CONF_MAX_DISCHARGE: Final = "max_discharge"
CONF_MIN_SOC: Final = "min_soc"
CONF_ROUND_TRIP: Final = "round_trip"
CONF_WEAR: Final = "wear"
CONF_INVERTER: Final = "inverter"
CONF_INVERTER_ROLES: Final = "inverter_roles"
CONF_INVERTER_ACTIONS: Final = "inverter_actions"

# Inverters HECS talks to itself: a list of saved connections
CONF_LINKS: Final = "links"
CONF_USER: Final = "user"
CONF_PASSWORD: Final = "password"  # noqa: S105 (the name of a field)
CONF_HOST: Final = "host"
CONF_PORT: Final = "port"
CONF_UNIT: Final = "unit"
CONF_DRIVER: Final = "driver"

# Power plan
CONF_PLAN: Final = "plan"
CONF_PLAN_TYPE: Final = "plan_type"
CONF_PLAN_NAME: Final = "plan_name"
CONF_BASE_RATE: Final = "base_rate"
CONF_EXPORT_RATE: Final = "export_rate"
CONF_SUPPLY: Final = "supply"
CONF_PRICE_UNIT: Final = "price_unit"
CONF_WINDOWS: Final = "windows"
CONF_LIVE_IMPORT: Final = "live_import"
CONF_LIVE_EXPORT: Final = "live_export"
CONF_LIVE_EXTRA: Final = "live_extra"
CONF_SHORT_STEPS: Final = "short_steps"
PLAN_FLAT: Final = "flat"
PLAN_TOU: Final = "tou"
PLAN_LIVE: Final = "live"
UNIT_SMALL: Final = "small"  # cents, pence, ore
UNIT_WHOLE: Final = "whole"  # dollars, pounds, euros, kroner

# Forecasts
CONF_OPEN_METEO: Final = "open_meteo"
CONF_ARRAYS: Final = "arrays"
CONF_FORECAST_ENTRIES: Final = "forecast_entries"
CONF_WEATHER: Final = "weather"
CONF_OUTDOOR: Final = "outdoor_temp"
CONF_INDOOR: Final = "indoor_temp"
CONF_SOLAR_LIMIT: Final = "solar_limit"

# House
CONF_WORKDAY: Final = "workday"
CONF_PRESENCE: Final = "presence"
CONF_ALARMS: Final = "alarms"
CONF_EMPTY_SUN: Final = "empty_sun"
CONF_FROM_BATTERY: Final = "from_battery"
CONF_STORM: Final = "storm"
CONF_GRID_SENSOR: Final = "grid_sensor"
CONF_GRID_OFF: Final = "grid_off_state"
CONF_WATCH_ONLY: Final = "watch_only"
CONF_IMPORT_LIMIT: Final = "import_limit"
CONF_EXPORT_LIMIT: Final = "export_limit"
CONF_EXPORT_LIMIT_ENTITY: Final = "export_limit_entity"
CONF_ALWAYS_ON_FROM: Final = "always_on_from"
CONF_ALWAYS_ON_UNTIL: Final = "always_on_until"

# Who gets the spare sun
CONF_SPARE_ORDER: Final = "spare_order"
CONF_SHARE_FROM: Final = "share_from"
CONF_SHARE_FULL: Final = "share_full"
CONF_SHARE_EARLY: Final = "share_early"

# Alerts
CONF_NOTIFY: Final = "notify"
CONF_ALERTS: Final = "alerts"
CONF_QUIET_START: Final = "quiet_start"
CONF_QUIET_END: Final = "quiet_end"
CONF_AI_TASK: Final = "ai_task"
CONF_AI_VOTE: Final = "ai_vote"
CONF_AI_SEEN: Final = "ai_seen"
CONF_AI_REVIEW: Final = "ai_review"
CONF_AI_MONTHLY_CALLS: Final = "ai_monthly_calls"
CONF_AI_CALL_COST: Final = "ai_call_cost"
CONF_AI_FREE: Final = "ai_free"
CONF_AI_BUDGET: Final = "ai_budget"
CONF_AI_CALENDAR: Final = "ai_calendar"

ALERT_MORNING: Final = "morning"
ALERT_NIGHT: Final = "night"
ALERT_BATTERY_LOW: Final = "battery_low"
ALERT_HIGH_LOAD: Final = "high_load"
ALERT_CAR: Final = "car"
ALERT_APPLIANCE: Final = "appliance"
ALERT_PANELS: Final = "panels"
ALERT_HEALTH: Final = "health"
ALERTS: Final = (
    ALERT_HEALTH,
    ALERT_BATTERY_LOW,
    ALERT_HIGH_LOAD,
    ALERT_CAR,
    ALERT_PANELS,
    ALERT_APPLIANCE,
    ALERT_MORNING,
    ALERT_NIGHT,
)
DEFAULT_ALERTS: Final = [
    ALERT_HEALTH,
    ALERT_BATTERY_LOW,
    ALERT_CAR,
    ALERT_PANELS,
]

# Subentries
SUB_CAR: Final = "car"
SUB_LOAD: Final = "load"
SUB_APPLIANCE: Final = "appliance"
SUB_PLAN: Final = "plan"

CONF_NAME: Final = "name"
CONF_DEVICE: Final = "device"
CONF_PLUGGED: Final = "plugged"
CONF_SWITCH: Final = "switch"
CONF_START: Final = "start_actions"
CONF_STOP: Final = "stop_actions"
CONF_CURRENT: Final = "current"
CONF_POWER: Final = "power"
CONF_SOC: Final = "soc"
CONF_TRACKER: Final = "tracker"
CONF_WAKE: Final = "wake"
CONF_VOLTS: Final = "volts"
CONF_PHASES: Final = "phases"
CONF_PHASE_CONTROL: Final = "phase_control"  # off unless turned on
CONF_PHASE_LIMIT: Final = "phase_limit"
CONF_PHASE_MARGIN: Final = "phase_margin"
PHASE_MARGIN_A: Final = 3.0  # safety margin when none is typed
CONF_MIN_AMPS: Final = "min_amps"
CONF_MAX_AMPS: Final = "max_amps"
CONF_CAR_KWH: Final = "car_kwh"

CONF_KIND: Final = "kind"
CONF_ENTITY: Final = "entity"
CONF_KW: Final = "kw"
CONF_DAILY_MINUTES: Final = "daily_minutes"
CONF_FROM: Final = "from"
CONF_TO: Final = "to"
CONF_MIN_ON: Final = "min_on"
CONF_MIN_OFF: Final = "min_off"
CONF_DONE: Final = "done"
CONF_COOL_TO: Final = "cool_to"
CONF_HOME_TEMP: Final = "home_temp"
CONF_START_FAN: Final = "start_fan"
CONF_HEAT_TO: Final = "heat_to"
CONF_TOO_HOT: Final = "too_hot"
CONF_TOO_COLD: Final = "too_cold"
KIND_POOL: Final = "pool"
KIND_HOT_WATER: Final = "hot_water"
KIND_AC: Final = "ac"
KIND_OTHER: Final = "other"
KINDS: Final = (KIND_POOL, KIND_HOT_WATER, KIND_AC, KIND_OTHER)

HOUSE_NORMAL: Final = "normal"
HOUSE_AWAY: Final = "away"
HOUSE_GUESTS: Final = "guests"
HOUSE_MODES: Final = (HOUSE_NORMAL, HOUSE_AWAY, HOUSE_GUESTS)

# v2 Y1
CONF_GRID_SOC: Final = "grid_soc"
CONF_SUN_SHARE: Final = "sun_share"
CONF_LEARN_READY: Final = "learn_ready"
CONF_LIMIT_ENTITY: Final = "limit_entity"
CONF_TIMER_START: Final = "timer_start"
CONF_TIMER_END: Final = "timer_end"
CONF_BOOST: Final = "boost"
CONF_WATER_TEMP: Final = "water_temp"
HOT_WATER_MAX_C: Final = 75.0  # a tank is never boosted past this
# v2 X1
CONF_CURTAIL: Final = "curtail"
CONF_EXPORT_CONTROL: Final = "export_control"
CONF_WARNING_ENTITIES: Final = "warning_entities"
CONF_GUST_WEATHER: Final = "gust_weather"
TRIAL_S: Final = 86400.0  # a trial of control lasts a day
SOURCE_STALE_S: Final = 900.0  # a power meter this quiet is unknown for acting
SLOW_STALE_S: Final = 6 * 3600.0  # a level or temperature this quiet gets an alert
PRICE_INTERVALS: Final = 3  # a live price this many intervals old is out of date
PRICE_STALE_S: Final = 5400.0  # used when the price does not say how long it lasts
GUST_EVERY_S: Final = 1800.0  # how often the wind forecast is asked for
SPIKE_STEP_KW: Final = 15.0  # a rise this big is real when there is no import limit
# v2 N
# Phone alerts. Each message belongs to one topic the owner can switch off.
CONF_PUSH_TOPICS: Final = "push_topics"
CONF_REPORT_AT: Final = "report_at"
CONF_PLUG_AT: Final = "plug_at"
CONF_SKIP: Final = "skip"
TOPIC_SAFETY: Final = "safety"
TOPIC_MONEY: Final = "money"
TOPIC_BATTERY: Final = "battery"
TOPIC_CARS: Final = "cars"
TOPIC_LOADS: Final = "loads"
TOPIC_REPORTS: Final = "reports"
TOPIC_ADVICE: Final = "advice"
TOPICS: Final = (
    TOPIC_SAFETY,
    TOPIC_MONEY,
    TOPIC_BATTERY,
    TOPIC_CARS,
    TOPIC_LOADS,
    TOPIC_REPORTS,
    TOPIC_ADVICE,
)
DEFAULT_TOPICS: Final = [
    TOPIC_SAFETY,
    TOPIC_MONEY,
    TOPIC_BATTERY,
    TOPIC_CARS,
    TOPIC_REPORTS,
    TOPIC_ADVICE,
]
# What a house set up before topics existed hears: everything the old alerts
# could say. The old list of alerts still decides which of those are sent.
LEGACY_TOPICS: Final = (
    TOPIC_SAFETY,
    TOPIC_BATTERY,
    TOPIC_CARS,
    TOPIC_LOADS,
    TOPIC_REPORTS,
)
DEFAULT_REPORT_AT: Final = "20:00"
DEFAULT_PLUG_AT: Final = "19:30"
# Message keys. One key is one tag on the phone: a newer message replaces the older.
PUSH_TEST: Final = "test"
PUSH_CHEAP_START: Final = "cheap_start"
PUSH_CHEAP_END: Final = "cheap_end"
PUSH_PLUG_IN: Final = "plug"
PUSH_STALE: Final = "stale"
PUSH_REPORT: Final = "night"
PUSH_ADVICE: Final = "advice"
# Raised by the other parts of v2 through hub.push.tell(key, **values).
PUSH_STEPPED_ASIDE: Final = "stepped_aside"
PUSH_SELF_TEST: Final = "self_test"
PUSH_STORM_WATCH: Final = "storm_watch"
PUSH_NEGATIVE_PRICE: Final = "negative_price"
PUSH_CHARGER_NO_POWER: Final = "charger_no_power"
PUSH_CAR_LIMIT_BACK: Final = "car_limit_back"
PUSH_CAR_LIMIT_FAILED: Final = "car_limit_failed"
PUSH_CAR_READY: Final = "car_ready"
PUSH_HOT_WATER: Final = "hot_water"
PUSH_POOL: Final = "pool"
PUSH_SOURCE_SILENT: Final = "source_silent"
PUSH_SUN_LOST: Final = "sun_lost"
PUSH_ALWAYS_ON: Final = "always_on"
PUSH_REPLAY: Final = "replay"
# v2 W: a storm seen while HECS does not steer the battery, so nothing is kept
PUSH_STORM_SEEN: Final = "storm_seen"
# v2 Y2
STORE_INSIGHT: Final = (
    "insight"  # key in the main store: always-on use and what was told
)
MORNING_HOUR: Final = 5  # local hour after which the night is closed and insights run
INSIGHT_DAYS: Final = 28  # days of history the insights and the replay read
REPLAY_EVERY_S: Final = 7 * 86400  # a replay that worked is run again after a week
REPLAY_RETRY_S: Final = 86400  # one that had too little history, after a day
OLD_HOUSE_S: Final = 30 * 86400  # a 1.x house older than this is not told the replay
ALWAYS_ON_REPEAT_S: Final = 7 * 86400  # the always-on alert is said at most once a week
FIND_PLAN: Final = "find"  # the plan step's choice that looks up a published plan
FIND_COUNTRY: Final = "AU"  # the only country whose plans are published this way
CDR_REGISTER: Final = (
    "https://api.cdr.gov.au/cdr-register/v1/energy/data-holders/brands/summary"
)
CDR_PLANS_PATH: Final = "/cds-au/v1/energy/plans"
CDR_REGISTER_VERSION: Final = "2"  # x-v for the register's brand list
CDR_LIST_VERSION: Final = "1"  # x-v for a retailer's plan list
CDR_DETAIL_VERSION: Final = "3"  # x-v for one plan; lower versions return 406
CDR_MIN_VERSION: Final = "1"  # x-min-v, sent with every request
CDR_USER_AGENT: Final = "energy-plan-reader"
CDR_PAGE_SIZE: Final = 1000  # the most the data standard allows
CDR_MAX_PAGES: Final = 20
CDR_MAX_BYTES: Final = 32 * 1024 * 1024  # one answer; a full page of plans is far less
CDR_REQUEST_TIMEOUT_S: Final = 15.0
CDR_RETAILER_TIMEOUT_S: Final = 60.0
CDR_KIND_WORDS: Final = {  # how each kind of published plan is named in the list
    "MARKET": "market offer",
    "STANDING": "standing offer",
    "REGULATED": "regulated offer",
}
ALL_DAY_TIME: Final = "00:00"  # a window from 00:00 to 00:00 lasts all day
# v2 X2: smarter planning
# Demand charge, kept inside the power plan (CONF_PLAN) next to the rates.
CONF_DEMAND_RATE: Final = "demand_rate"  # per kW per day; 0 or missing is none
CONF_DEMAND_START: Final = "demand_start"
CONF_DEMAND_END: Final = "demand_end"
CONF_DEMAND_DAYS: Final = "demand_days"
CONF_DEMAND_KEEP_UNDER: Final = "demand_keep_under"
DEMAND_KEEP_UNDER: Final = 2.0  # kW
DEMAND_KEYS: Final = (
    CONF_DEMAND_RATE,
    CONF_DEMAND_START,
    CONF_DEMAND_END,
    CONF_DEMAND_DAYS,
    CONF_DEMAND_KEEP_UNDER,
)
DEMAND_START: Final = "16:00"
DEMAND_END: Final = "21:00"
ALERT_SUN_LOST: Final = "sun_lost"  # opt-in, not in ALERTS or DEFAULT_ALERTS
GOAL_BY: Final = "17:00"  # default time for the daily battery goal
GOAL_STEP: Final = 5  # percent
SUN_LOST_SAY_KWH: Final = 2.0  # say so at this much lost sun today
SUN_LOST_AHEAD_S: Final = 3600  # only while the first losing slot is this far off
BUSY_AFTER_START_S: Final = 120  # a car or load start upsets the taper readings
SLOW_SHARE: Final = 0.9  # "slows" means under this share of the rated charge
