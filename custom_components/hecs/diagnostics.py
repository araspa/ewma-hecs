# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Local diagnostics with partial redaction. Keep the results private."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant, State
from homeassistant.loader import async_get_integration

from .const import (
    CONF_FORECAST_ENTRIES,
    CONF_INVERTER_ACTIONS,
    CONF_LINKS,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_PASSWORD,
    CONF_PLAN_NAME,
    CONF_START,
    CONF_STOP,
    DOMAIN,
)
from .coordinator import HecsConfigEntry
from .core import payback
from .core.replay_file import KEY as REPLAY
from .support import LOG, planner_replay

# Names people chose, direct connections, and actions that can contain anything.
SECRET = {
    CONF_FORECAST_ENTRIES,
    CONF_INVERTER_ACTIONS,
    CONF_LINKS,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_PLAN_NAME,
    CONF_START,
    CONF_STOP,
    "latitude",
    "longitude",
    "title",
    # What was paid and when.
    payback.SOLAR_COST,
    payback.SOLAR_SINCE,
    payback.SOLAR_SAVED,
    payback.BATTERY_COST,
    payback.BATTERY_SINCE,
    payback.BATTERY_SAVED,
    payback.BOTH_COST,
}
# Their states can be the name of a place, a person or an event.
PRIVATE_DOMAINS = {"calendar", "device_tracker", "input_text", "person", "text", "zone"}
# Besides a number, the only states shown. Other words can name a place.
PLAIN_STATES = {"on", "off", "unavailable", "unknown", "none"}
_ENTITY = re.compile(r"\b([a-z_]+)\.([a-z0-9_]+)\b")
# Web addresses, mail addresses and IP addresses can turn up in error messages.
_ADDRESS = re.compile(
    r"\b[a-z][a-z0-9+.-]*://\S+|\b\S+@\S+|\b\d{1,3}(?:\.\d{1,3}){3}\b", re.IGNORECASE
)


class Masker:
    """Replaces names, addresses and entity ids in anything it is given."""

    def __init__(self, names: Iterable[str]) -> None:
        """Remember the names. The longest are replaced first."""
        self.seen: dict[str, str] = {}
        known = sorted({n.strip() for n in names} - {""}, key=lambda n: (-len(n), n))
        self.names = {n.casefold(): f"[name {i}]" for i, n in enumerate(known, 1)}
        self._any_name = re.compile(
            "|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in known) or r"(?!)",
            re.IGNORECASE,
        )

    def text(self, value: str) -> str:
        """Mask one text."""
        value = self._any_name.sub(
            lambda m: self.names.get(m[0].casefold(), "[name]"), value
        )
        value = _ADDRESS.sub("[address]", value)

        def swap(match: re.Match[str]) -> str:
            name = f"{match[1]}.{len(self.seen) + 1}"
            return self.seen.setdefault(match[0], name)

        return _ENTITY.sub(swap, value)

    def clean(self, value: Any) -> Any:
        """Mask a whole structure."""
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {
                self.text(k) if isinstance(k, str) else k: self.clean(v)
                for k, v in value.items()
            }
        if isinstance(value, list | tuple | set):
            return [self.clean(v) for v in value]
        return value


def _typed(value: Any) -> Iterator[str]:
    """Every name somebody typed in a part of the settings."""
    if isinstance(value, list | tuple):
        for item in value:
            yield from _typed(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in (CONF_NAME, CONF_PLAN_NAME) and isinstance(item, str):
                yield item
            else:
                yield from _typed(item)


def _texts(value: Any) -> Iterator[str]:
    """Every text in a structure."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list | tuple):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _texts(item)


def _shown(state: State) -> str:
    """A state that can not say where or who: a number or a plain word."""
    if state.domain in PRIVATE_DOMAINS:
        return "hidden"
    if state.state not in PLAIN_STATES:
        try:
            float(state.state)
        except ValueError:
            return "hidden"
    return state.state


def _without_warning(why: str) -> str:
    """The reason without the words of a warning, which can name a place."""
    head, mark, _ = why.partition(". Storm reserve: ")
    return f"{head}{mark}[warning]" if mark else why


def _names(hass: HomeAssistant, entry: HecsConfigEntry) -> Iterator[str]:
    """Everything that could tell whose house this is."""
    yield entry.title
    yield hass.config.location_name
    yield from _typed(dict(entry.options))
    for link in entry.options.get(CONF_LINKS) or ():
        for key, value in link.items():
            # The password is never a word to mask: the links are redacted whole,
            # and masking a short code like 1234 everywhere would show which
            # number it is.
            if isinstance(value, str) and key not in ("driver", "model", CONF_PASSWORD):
                yield value  # its address, serial number or user name
    used = [dict(entry.options)]
    for part in entry.subentries.values():
        yield part.title
        yield from _typed(dict(part.data))
        used.append(dict(part.data))
    for other in hass.config_entries.async_entries():
        if other.entry_id in (entry.options.get(CONF_FORECAST_ENTRIES) or ()):
            yield other.title
    for text in _texts(used):
        if state := hass.states.get(text) if "." in text else None:
            yield state.name


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HecsConfigEntry
) -> dict[str, Any]:
    """Settings, meters, models and plan, without names or places."""
    hub = entry.runtime_data
    data, mask = hub.data, Masker(_names(hass, entry))
    units = {
        e: {
            "state": _shown(state),
            "unit": state.attributes.get("unit_of_measurement"),
        }
        for key, value in entry.options.items()
        if key != CONF_NOTIFY
        for e in (value if isinstance(value, list) else [value])
        if isinstance(e, str) and (state := hass.states.get(e)) is not None
    }
    raw = {
        "options": async_redact_data(dict(entry.options), SECRET),
        "parts": [
            {"type": s.subentry_type, "data": async_redact_data(dict(s.data), SECRET)}
            for s in entry.subentries.values()
        ],
        "entities": units,  # clean() below numbers the ids, once
        "meters": {
            k: getattr(data.meters, k)
            for k in (
                "pv",
                "grid_in",
                "grid_out",
                "batt_in",
                "batt_out",
                "soc",
                "load",
                "missing",
            )
        },
        "battery": hub.battery.dump(),
        "control": hub.control,
        "action": data.action,
        "why": _without_warning(data.why),
        "plan": [
            [
                s.start.strftime("%H:%M"),
                s.action,
                None if hub._planned_blind else round(s.soc, 1),  # a guessed level
                round(s.buy, 4),
            ]
            for s in data.plan.slots
        ],
        "problems": list(data.problems),
        "forecast_providers": len(hub.forecasts.solar),
        "forecast_problems": list(hub.forecasts.problems),
        "models": {
            "solar": hub.solar.dump(),
            "load": hub.load_model.dump(),
            "thermal": hub.thermal.dump(),
            "capacity": hub.capacity.dump(),
            "margin": hub.margin.dump(),
        },
        "history_hours": len(hub.ledger.rows),
        "readings_refused": hub.guard.refused(),
    }
    if hub.phase_control:
        raw["phase_limit"] = hub.phase_control.attrs
    result = {key: mask.clean(value) for key, value in raw.items()}
    # Numbers and the planner's own words only, so there is nothing to mask. Masking
    # would break it for somebody who named a car "car".
    version = str((await async_get_integration(hass, DOMAIN)).version)
    result[REPLAY] = planner_replay(hub, version)
    if journal := hass.data.get(LOG):
        result["hecs_log"] = journal.snapshot()
    return result
