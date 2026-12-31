# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
# Required Notice: Copyright (c) 2026 the HECS author (https://github.com/araspa/ewma-hecs)
"""A bounded, local HECS support report. Never retain messages or arbitrary text."""

from __future__ import annotations

import logging
from collections import deque
from math import isfinite
from time import monotonic
from typing import TYPE_CHECKING, Any

from homeassistant.const import __version__ as ha_version
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .core import replay_file
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .guard import FAILED, NOT_RUN, PASSED, RUNNING, UNCLEAR
from .inverters import CUSTOM, DIRECT, PRESETS
from .link import DRIVERS

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator

LOG: HassKey[SupportLog] = HassKey("hecs_support_log")
SCHEMA = "hecs-support/1"
# Constants are output fields. Never take keys, addresses, labels, exception
# text, custom units or identifiers directly from a record or configuration.
_MODULES = frozenset(
    {
        "coordinator",
        "services",
        "devices",
        "bootstrap",
        "second_opinion",
        "alerts",
        "assist",
        "care",
        "home",
        "dashboard",
        "forecasts",
        "forecast",
        "meters",
        "insight",
        "links",
        "push",
        "providers",
        "guard",
        "readings",
        "price_feed",
        "inverters",
        "config_flow",
        "core",
        "link",
        "sensor",
    }
)
_PROBLEMS = frozenset(
    {
        "inverter",
        "battery_sign",
        "sums",
        "price",
        "sell_price",
        "export_limit",
        "demand_window",
        "battery",
        "forecast",
        "solar",
        "grid",
        "grid_sensor",
        "load",
        "readings",
        "stuck_power",
        "stuck_soc",
        "stuck_outdoor",
    }
)
_ACTIONS = (CHARGE, HOLD, SELF_USE, EXPORT)
_SOURCES = (
    "solar_power",
    "grid_power",
    "grid_import",
    "grid_export",
    "load_power",
    "battery_power",
    "battery_charge",
    "battery_discharge",
    "battery_soc",
)
_UNITS = ("W", "kW", "MW", "Wh", "kWh", "V", "A", "%")
_LOGGER = "custom_components.hecs"
_VERDICTS = (RUNNING, NOT_RUN, PASSED, FAILED, UNCLEAR)
# SunSpec is one driver for several makes. Only these words are ever taken from it.
_SUNSPEC_MAKERS = ("Fronius", "SolarEdge", "SMA")


def _number(value: Any) -> float | None:
    """Preserve zero, reject booleans, impossible magnitudes and non-finite values."""
    if type(value) not in (int, float) or abs(value) > 1e8 or not isfinite(value):
        return None
    return round(float(value), 4)


def _action(value: str) -> str:
    return value if value in _ACTIONS else "other"


def _problems(hub: HecsCoordinator) -> list[str]:
    return sorted({key if key in _PROBLEMS else "other" for key in hub.data.problems})


def _meters(hub: HecsCoordinator) -> dict[str, Any]:
    m = hub.data.meters
    return {
        "pv_kw": _number(m.pv),
        "load_kw": _number(m.load),
        "grid_in_kw": _number(m.grid_in),
        "grid_out_kw": _number(m.grid_out),
        "battery_in_kw": _number(m.batt_in),
        "battery_out_kw": _number(m.batt_out),
        "battery_pct": _number(m.soc),
        "missing_count": len(m.missing),
        "load_independent": bool(m.independent_load),
    }


class SupportLog(logging.Handler):
    """Collect HECS warning sites and decision changes without retaining records."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.started = monotonic()
        self.warnings: deque[tuple[float, dict[str, Any]]] = deque(maxlen=100)
        self.decisions: deque[tuple[float, dict[str, Any]]] = deque(maxlen=60)
        self.warning_count = 0
        self.decision_count = 0
        self._last: tuple[Any, ...] = ()

    def emit(self, record: logging.LogRecord) -> None:
        """The logging lock is held. Do not interpolate arguments or read tracebacks."""
        if record.name != _LOGGER and not record.name.startswith(_LOGGER + "."):
            return
        module = record.name.removeprefix(_LOGGER + ".").split(".", 1)[0]
        item = {
            "module": module if module in _MODULES else "integration",
            "line": record.lineno
            if type(record.lineno) is int and 0 < record.lineno < 100000
            else None,
            "severity": "critical"
            if record.levelno >= logging.CRITICAL
            else "error"
            if record.levelno >= logging.ERROR
            else "warning",
            "exception": bool(record.exc_info),
        }
        self.warning_count += 1
        self.warnings.append((monotonic(), item))

    @callback
    def capture(self, hub: HecsCoordinator) -> None:
        """Only transitions and five-minute samples. No I/O or device calls."""
        now = monotonic()
        state = {
            "refresh_ok": bool(hub.last_update_success),
            "readings_ok": bool(hub.data.ok),
            "control": bool(hub.control),
            "battery_owned": bool(hub.battery.owned),
            "action": _action(hub.data.action),
            "problems": _problems(hub),
        }
        signature = tuple(state.values())
        if (
            self.decisions
            and self._last == signature
            and now - self.decisions[-1][0] < 300
        ):
            return
        self._last = signature
        self.decision_count += 1
        self.decisions.append((now, {**state, **_meters(hub)}))

    def snapshot(self) -> dict[str, Any]:
        """Use relative ages so events can be matched without local timestamps."""
        now = monotonic()
        self.acquire()
        try:
            warnings = list(self.warnings)
            count = self.warning_count
        finally:
            self.release()

        def stamp(pair: tuple[float, dict[str, Any]]) -> dict[str, Any]:
            ts, fields = pair
            return {"seconds_ago": max(0, int(now - ts)), **fields}

        return {
            "since_setup_s": max(0, int(now - self.started)),
            "warnings_omitted": count - len(warnings),
            "decisions_omitted": self.decision_count - len(self.decisions),
            "warnings": [stamp(r) for r in warnings],
            "decisions": [stamp(r) for r in self.decisions],
        }


@callback
def install(hub: HecsCoordinator) -> None:
    """Single-entry integration. Release both subscriptions on unload."""
    journal = SupportLog()
    logger = logging.getLogger(_LOGGER)
    hub.hass.data[LOG] = journal
    logger.addHandler(journal)

    @callback
    def close() -> None:
        logger.removeHandler(journal)
        journal.close()
        if hub.hass.data.get(LOG) is journal:
            hub.hass.data.pop(LOG, None)

    hub.config_entry.async_on_unload(close)
    hub.config_entry.async_on_unload(
        hub.async_add_listener(lambda: journal.capture(hub))
    )
    journal.capture(hub)


def _sources(hub: HecsCoordinator) -> list[dict[str, Any]]:
    """Show availability, units and report age in configuration order."""
    sources = []
    now = dt_util.utcnow()
    for role in _SOURCES:
        configured = hub.options.get(role)
        ids = configured if isinstance(configured, (list, tuple)) else [configured]
        for index, entity in enumerate(ids[:32], 1):
            if not isinstance(entity, str) or not entity:
                continue
            state = hub.hass.states.get(entity)
            item: dict[str, Any] = {"role": role, "index": index, "status": "missing"}
            if state is not None:
                unit = state.attributes.get("unit_of_measurement")
                item["unit"] = unit if unit in _UNITS else "other" if unit else None
                item["last_reported_s_ago"] = max(
                    0, int((now - state.last_reported).total_seconds())
                )
                if state.attributes.get("restored"):
                    item["status"] = "restored"
                elif state.state in ("unknown", "unavailable"):
                    item["status"] = state.state
                else:
                    try:
                        value = _number(float(state.state))
                    except (ValueError, TypeError, OverflowError):
                        value = None
                    item["status"] = "numeric" if value is not None else "invalid"
            sources.append(item)
    return sources


def _hours(hub: HecsCoordinator) -> list[dict[str, Any]]:
    """Keep gaps visible. Never invent energy for a missing or partial hour."""
    cutoff = (int(dt_util.utcnow().timestamp()) // 3600) * 3600
    hours = []
    for age in range(24, 0, -1):
        row = hub.ledger.rows.get(cutoff - age * 3600)
        point: dict[str, Any] = {"hours_ago": age, "status": "missing"}
        if row is not None:
            point["coverage_s"] = _number(row.seconds)
            point["status"] = "complete" if row.complete else "partial"
            if row.complete:
                for key in (
                    "pv",
                    "load",
                    "ev",
                    "flex",
                    "grid_in",
                    "grid_out",
                    "batt_in",
                    "batt_out",
                ):
                    point[key + "_kwh"] = _number(getattr(row, key))
        hours.append(point)
    return hours


def _phase_snapshot(hub: HecsCoordinator) -> dict[str, Any]:
    """Whitelist numbers and known states. No labels, entity IDs, timestamps or reasons."""
    attrs = hub.phase_monitor.attrs
    statuses = ("ok", "unconfigured", "missing", "stale", "invalid", "unavailable")
    return {
        "limit_a": _number(attrs.get("limit_a")),
        "phases": [
            {
                "status": row.get("status")
                if row.get("status") in statuses
                else "other",
                **{
                    k: _number(row.get(k))
                    for k in ("phase", "amps", "volts", "power_kw", "age_s")
                },
            }
            for row in attrs.get("phases", [])
        ],
        "cars": [
            {
                "index": i,
                **{
                    k: _number(row.get(k))
                    for k in (
                        "phase",
                        "suggested_phase",
                        "samples",
                        "minimum_kw",
                        "typical_kw",
                        "wait_s",
                    )
                },
            }
            for i, row in enumerate(attrs.get("cars", []), 1)
        ],
    }


def planner_replay(hub: HecsCoordinator, version: str) -> dict[str, Any] | None:
    """What the last plan was made from, for dev/replay_diagnostics.py."""
    if hub.last_plan is None:
        return None
    try:
        return replay_file.dump(hub.last_plan, version)
    except Exception:  # the rest of the report is still wanted
        logging.getLogger(__name__).exception("Could not add the plan to the report")
        return None


def battery_test(hub: HecsCoordinator, version: str) -> dict[str, Any]:
    """Which inverter connection was tested and how it went. Safe to post.

    Only words from HECS's own lists: no notes, models, serials or addresses.
    """
    preset = hub.inverter.preset.key if hub.inverter.preset else None
    links = hub.inverter.links
    used = (
        [s for s in links.saved if s.get("modes")] if preset == DIRECT and links else []
    )
    drivers = {str(s.get("driver")) for s in used}
    makers = {
        maker
        for s in used
        for maker in _SUNSPEC_MAKERS
        if s.get("driver") == "sunspec"
        and str(s.get("model", "")).lower().startswith(maker.lower())
    }
    state = hub.guard.test_state()
    steps = hub.guard.selftest.results
    # A failed test is kept when the settings change. It must not be posted under
    # an inverter it never ran on.
    if state != NOT_RUN and hub.guard.tested_for != hub.guard.settings_print():
        state, steps = "unknown", []
    return {
        "integration_version": version,
        "connection": preset
        if preset in PRESETS or preset in (DIRECT, CUSTOM)
        else None,
        "drivers": sorted(drivers & DRIVERS.keys()),
        "makers": sorted(makers),
        "result": state if state in (*_VERDICTS, "unknown") else "other",
        "steps": [
            {"mode": _action(step.mode), "result": step.result} for step in steps
        ],
    }


def report(hub: HecsCoordinator, version: str) -> dict[str, Any]:
    """Return only the narrow support schema, never the HA diagnostics envelope."""
    data = hub.data
    journal = hub.hass.data.get(LOG)
    return {
        "schema": SCHEMA,
        "integration_version": version,
        "home_assistant_version": ha_version,
        "scope": "HECS only. Relative times and made-up dates. It holds the hours "
        "ahead: expected use, sun, prices and battery level. Review privately "
        "before sharing. Only battery_test is meant for a public page.",
        "battery_test": battery_test(hub, version),
        "status": {
            "watch_only": bool(hub.watch_only),
            "control": bool(hub.control),
            "refresh_ok": bool(hub.last_update_success),
            "readings_ok": bool(data.ok),
            "battery_owned": bool(hub.battery.owned),
            "blind_plan": bool(hub._planned_blind),
            "action": _action(data.action),
            "problems": _problems(hub),
            "problem_count": len(data.problems),
            "forecast_fault_count": len(hub.forecasts.problems),
            "load_count": len(hub.loads),
            "car_count": len(hub.cars),
            "ai_configured": bool(hub.ai_entity),
        },
        "configuration": {
            "has_battery": bool(hub.has_battery),
            "has_solar": bool(hub.has_solar),
            "grid_flip": bool(hub.options.get("grid_flip")),
            "battery_flip": bool(hub.options.get("battery_flip")),
            "direct_links": len(hub.options.get("links") or []),
            **{
                key: _number(hub.options.get(key))
                for key in (
                    "capacity",
                    "max_charge",
                    "max_discharge",
                    "min_soc",
                    "round_trip",
                    "import_limit",
                    "export_limit",
                    "wear",
                )
            },
        },
        "meters": _meters(hub),
        "sources": _sources(hub),
        **(
            {"phase_monitor": _phase_snapshot(hub)} if hub.phase_monitor.enabled else {}
        ),
        "cars": [
            {
                "index": i,
                "plugged": car.state.plugged,
                "charging": car.state.charging,
                "home_power_kw": _number(car.state.home_kw),
                "ready": bool(car.state.ready),
                "switch_lost": bool(car.switch_lost),
                "current_known": bool(car.state.current_known),
                "volts": _number(car.data.get("volts")),
                "phases": _number(car.data.get("phases")),
            }
            for i, car in enumerate(hub.cars.values(), 1)
        ],
        "forecast": {
            "tomorrow_solar_kwh": _number(data.solar_tomorrow),
            "tomorrow_base_kwh": _number(data.load_tomorrow),
            "stored_forecast_pairs": len(hub.comparison.results),
        },
        **(
            {"price_forecast_record": hub.price_record.figures()}
            if hub.price_record
            else {}
        ),
        "plan": [
            {
                "offset": i,
                "duration_h": _number(slot.hours),
                "action": _action(slot.action),
                "soc_pct": None if hub._planned_blind else _number(slot.soc),
                "buy_per_kwh": _number(slot.buy),
                "sell_per_kwh": _number(slot.sell),
            }
            for i, slot in enumerate(data.plan.slots[:12])
        ],
        "hours": _hours(hub),
        replay_file.KEY: planner_replay(hub, version),
        "log": journal.snapshot() if journal is not None else None,
    }
