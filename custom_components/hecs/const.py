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
CONF_WATCH_ONLY: Final = "watch_only"
CONF_IMPORT_LIMIT: Final = "import_limit"
CONF_EXPORT_LIMIT: Final = "export_limit"
CONF_EXPORT_LIMIT_ENTITY: Final = "export_limit_entity"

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
CONF_HEAT_TO: Final = "heat_to"
CONF_TOO_HOT: Final = "too_hot"
CONF_TOO_COLD: Final = "too_cold"
KIND_POOL: Final = "pool"
KIND_HOT_WATER: Final = "hot_water"
KIND_AC: Final = "ac"
KIND_OTHER: Final = "other"
KINDS: Final = (KIND_POOL, KIND_HOT_WATER, KIND_AC, KIND_OTHER)

CONF_KWH: Final = "kwh"
CONF_MINUTES: Final = "minutes"

HOUSE_NORMAL: Final = "normal"
HOUSE_AWAY: Final = "away"
HOUSE_GUESTS: Final = "guests"
HOUSE_MODES: Final = (HOUSE_NORMAL, HOUSE_AWAY, HOUSE_GUESTS)
