# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Finds likely answers for the wizard. A person always confirms them."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration

from . import readings
from .const import (
    CONF_BASE_RATE,
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_FLIP,
    CONF_BATTERY_LAYOUT,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_CAPACITY,
    CONF_CURRENT,
    CONF_FORECAST_ENTRIES,
    CONF_GRID_BOUGHT,
    CONF_GRID_EXPORT,
    CONF_GRID_FLIP,
    CONF_GRID_IMPORT,
    CONF_GRID_LAYOUT,
    CONF_GRID_POWER,
    CONF_GRID_SOLD,
    CONF_HAS_BATTERY,
    CONF_HAS_SOLAR,
    CONF_LIVE_IMPORT,
    CONF_PLUGGED,
    CONF_POWER,
    CONF_SOC,
    CONF_SOLAR_POWER,
    CONF_SWITCH,
    CONF_TRACKER,
    CONF_WAKE,
    DOMAIN,
    LAYOUT_NET,
    LAYOUT_SPLIT,
)
from .inverters import CUSTOM, PRESETS, Preset, Role

START_URL = "https://my.home-assistant.io/redirect/config_flow_start/?domain="
HACS_URL = "https://my.home-assistant.io/redirect/hacs_repository/?category=integration"
ISTORE_URL = f"{HACS_URL}&owner=opilot87&repository=ha-istore-solar"
ENERGY_URL = "https://my.home-assistant.io/redirect/config_energy/"
BOM = "bureau_of_meteorology"


async def energy_preferences(hass: HomeAssistant) -> dict[str, Any]:
    """What the owner already told Home Assistant's Energy dashboard."""
    if "energy" not in hass.config.components:
        return {}
    from homeassistant.components.energy.data import (  # noqa: PLC0415
        async_get_manager,
    )

    manager = await async_get_manager(hass)
    return dict(manager.data or {})


def from_energy(hass: HomeAssistant, prefs: dict[str, Any]) -> dict[str, Any]:
    """Turn the Energy dashboard settings into wizard answers."""
    found: dict[str, Any] = {}
    lists: dict[str, list[str]] = {}

    def add(key: str, entity_id: Any) -> None:
        if isinstance(entity_id, str) and hass.states.get(entity_id):
            lists.setdefault(key, []).append(entity_id)

    def meter(source: dict[str, Any], net: str, out: str, into: str) -> str | None:
        """Returns the layout. `out` is power coming from the grid or battery."""
        config = source.get("power_config") or {}
        if config.get("stat_rate_from") and config.get("stat_rate_to"):
            add(out, config["stat_rate_from"])
            add(into, config["stat_rate_to"])
            return LAYOUT_SPLIT
        if config.get("stat_rate_inverted"):
            add(net, config["stat_rate_inverted"])
            return "inverted"
        single = config.get("stat_rate") or source.get("stat_rate")
        if single:
            add(net, single)
            return LAYOUT_NET
        return None

    layouts: dict[str, set[str]] = {"grid": set(), "battery": set()}
    prices: dict[str, set[Any]] = {CONF_BASE_RATE: set(), CONF_LIVE_IMPORT: set()}
    batteries: list[dict[str, Any]] = []
    arrays = 0
    counters: dict[str, int] = {}
    for source in prefs.get("energy_sources") or ():
        kind = source.get("type")
        if kind == "solar":
            found[CONF_HAS_SOLAR] = True
            arrays += 1
            add(CONF_SOLAR_POWER, source.get("stat_rate"))
            for entry_id in source.get("config_entry_solar_forecast") or ():
                lists.setdefault(CONF_FORECAST_ENTRIES, []).append(entry_id)
        elif kind == "grid":
            # Older versions of Home Assistant keep a list for each way.
            for key, flows, stat in (
                (CONF_GRID_BOUGHT, "flow_from", "stat_energy_from"),
                (CONF_GRID_SOLD, "flow_to", "stat_energy_to"),
            ):
                for item in (source, *(source.get(flows) or ())):
                    if counter := item.get(stat):
                        counters[key] = counters.get(key, 0) + 1
                        add(key, counter)
            layout = meter(source, CONF_GRID_POWER, CONF_GRID_IMPORT, CONF_GRID_EXPORT)
            if layout:
                layouts[kind].add(layout)
            if source.get("number_energy_price"):
                prices[CONF_BASE_RATE].add(source["number_energy_price"])
            if source.get("entity_energy_price"):
                prices[CONF_LIVE_IMPORT].add(source["entity_energy_price"])
        elif kind == "battery":
            found[CONF_HAS_BATTERY] = True
            batteries.append(source)
            layout = meter(
                source, CONF_BATTERY_POWER, CONF_BATTERY_DISCHARGE, CONF_BATTERY_CHARGE
            )
            if layout:
                layouts[kind].add(layout)
    # HECS keeps one layout and one sign for all the meters of a kind, one price, one
    # level and one size. What is true of only one of them is not filled in.
    for kind, layout_key, flip_key, flipped, keys in (
        (
            "grid",
            CONF_GRID_LAYOUT,
            CONF_GRID_FLIP,
            "inverted",
            (CONF_GRID_POWER, CONF_GRID_IMPORT, CONF_GRID_EXPORT),
        ),
        (
            "battery",
            CONF_BATTERY_LAYOUT,
            CONF_BATTERY_FLIP,
            # The Energy dashboard counts discharging as positive. We do not.
            LAYOUT_NET,
            (CONF_BATTERY_POWER, CONF_BATTERY_DISCHARGE, CONF_BATTERY_CHARGE),
        ),
    ):
        if len(layouts[kind]) == 1:
            (layout,) = layouts[kind]
            split = layout == LAYOUT_SPLIT
            found[layout_key] = LAYOUT_SPLIT if split else LAYOUT_NET
            found[flip_key] = layout == flipped
        else:
            for key in keys:
                lists.pop(key, None)
    # Power is added up over the sensors filled in, so a sum needs one for every
    # array or battery. One left out would count as giving nothing.
    for summed, number in (
        ((CONF_SOLAR_POWER,), arrays),
        (
            (CONF_BATTERY_POWER, CONF_BATTERY_DISCHARGE, CONF_BATTERY_CHARGE),
            len(batteries),
        ),
        *(((key,), number) for key, number in counters.items()),
    ):
        if any(len(lists[key]) < number for key in summed if key in lists):
            for key in summed:
                lists.pop(key, None)
    found |= {key: seen.pop() for key, seen in prices.items() if len(seen) == 1}
    levels = {source.get("stat_soc") for source in batteries}
    if len(levels) == 1 and (soc := levels.pop()) and hass.states.get(soc):
        found[CONF_BATTERY_SOC] = soc
    sizes = [source.get("capacity") or 0 for source in batteries]
    if sizes and all(sizes):
        found[CONF_CAPACITY] = round(sum(sizes), 3)
    # One sensor or forecast named by several sources holds all of them already. It is
    # listed once, or it would be added up once for every source.
    return found | {key: list(dict.fromkeys(ids)) for key, ids in lists.items()}


def _matches(entry: er.RegistryEntry, hints: Iterable[str]) -> bool:
    words = " ".join(
        str(part)
        for part in (entry.entity_id, entry.unique_id, entry.translation_key)
        if part
    ).lower()
    return any(re.search(hint, words) for hint in hints)


def guess_role(hass: HomeAssistant, preset: Preset, role: Role) -> Any:
    """The entity, entities or device that looks right for this role, or None."""
    if role.domains == ("device",):
        devices = dr.async_get(hass)
        ids = [
            device.id
            for entry in hass.config_entries.async_entries(preset.integration)
            for device in dr.async_entries_for_config_entry(devices, entry.entry_id)
            if role.key != "battery"
            # "ess" on its own: "wireless" and "access" are not a battery.
            or re.search(
                r"batter|luna|(?<![a-z])ess(?![a-z])",
                f"{device.name} {device.model}".lower(),
            )
        ]
        return ids[0] if ids else None
    entities = [
        e
        for e in er.async_get(hass).entities.values()
        if e.domain in role.domains and not e.disabled_by and _matches(e, role.hint)
    ]
    own = [e for e in entities if e.platform == preset.integration]
    ids = sorted((e.entity_id for e in own or entities), key=lambda i: (len(i), i))
    if not own and not entities:
        # YAML entities without a unique id are not in the registry.
        ids = sorted(
            (
                s.entity_id
                for s in hass.states.async_all(role.domains)
                if any(re.search(hint, s.entity_id) for hint in role.hint)
            ),
            key=lambda i: (len(i), i),
        )
    if not ids:
        return None
    return sorted(ids) if role.multiple else ids[0]


def guess_roles(hass: HomeAssistant, preset: Preset) -> dict[str, Any]:
    """A first guess for every role of a preset."""
    guesses = {role.key: guess_role(hass, preset, role) for role in preset.roles}
    return {key: value for key, value in guesses.items() if value}


def detect_preset(hass: HomeAssistant) -> str | None:
    """The preset whose integration is installed and whose entities exist."""
    for preset in PRESETS.values():
        if preset.key == CUSTOM:
            continue
        if preset.integration not in hass.config.components:
            continue
        found = guess_roles(hass, preset)
        if all(role.key in found for role in preset.roles if not role.optional):
            return preset.key
    return None


async def label(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """The entry's title, with the integration's name if that adds something."""
    name = (await async_get_integration(hass, entry.domain)).name
    return entry.title if name in entry.title else f"{entry.title} ({name})"


async def forecast_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Installed integrations that can forecast solar for the Energy dashboard."""
    if "energy" not in hass.config.components:
        return []
    from homeassistant.components.energy.websocket_api import (  # noqa: PLC0415
        async_get_energy_platforms,
    )

    try:
        platforms = await async_get_energy_platforms(hass)
    except HomeAssistantError:
        return []
    return [
        entry
        for domain in platforms
        if domain != DOMAIN
        for entry in hass.config_entries.async_entries(domain)
        if entry.state is ConfigEntryState.LOADED
    ]


def first_entity(hass: HomeAssistant, domain: str, platform: str = "") -> str | None:
    """The first entity of a domain, optionally from one integration."""
    if platform:
        ids = sorted(
            e.entity_id
            for e in er.async_get(hass).entities.values()
            if e.domain == domain and e.platform == platform and not e.disabled_by
        )
        return ids[0] if ids else None
    return next(iter(sorted(hass.states.async_entity_ids(domain))), None)


@dataclass(frozen=True)
class _Clue:
    key: str
    domains: tuple[str, ...]
    hints: tuple[str, ...]
    avoid: str = r"^$"
    device_class: str | None = None


_CAR_CLUES = (
    _Clue(
        CONF_SWITCH,
        ("switch",),
        (r"charge\b", r"charging\b", r"charger", r"charg", r"pause_resume"),
        r"port|schedul|cable|lock|limit|off_?peak|solar|boost|sentry",
    ),
    _Clue(
        CONF_CURRENT,
        ("number",),
        (r"charg\w*_(current|amps)", r"current", r"\bamps?\b", r"charge_rate"),
        r"limit_soc|percent",
    ),
    _Clue(
        CONF_PLUGGED,
        ("binary_sensor",),
        (r"cable", r"plug", r"connected", r"vehicle"),
        r"door|online|wifi|cloud|lock|asleep|user",
    ),
    _Clue(
        CONF_PLUGGED,
        ("sensor",),
        (r"charg\w*_(state|status)", r"connector|cable|\bstatus\b", r"_state\b"),
        r"firmware|update|limit",
    ),
    _Clue(CONF_POWER, ("sensor",), (r"charg\w*_power", r"power"), "", "power"),
    _Clue(CONF_SOC, ("sensor",), (r"batter|soc|charge",), r"range", "battery"),
    _Clue(CONF_TRACKER, ("device_tracker",), (r"location", r""), r"route|destination"),
    _Clue(CONF_WAKE, ("button",), (r"wake",)),
)


def guess_car(hass: HomeAssistant, device_ids: Iterable[str]) -> dict[str, str]:
    """Likely entities of a charger or car, from its device."""
    registry = er.async_get(hass)
    entries = [
        e
        for device in device_ids
        for e in er.async_entries_for_device(registry, device)
    ]
    found: dict[str, str] = {}
    for clue in _CAR_CLUES:
        if clue.key in found:
            continue
        options = [
            e
            for e in entries
            if e.domain in clue.domains
            and not (clue.avoid and re.search(clue.avoid, e.entity_id))
            and (
                clue.device_class is None
                or (e.device_class or e.original_device_class) == clue.device_class
            )
        ]
        for hint in clue.hints:
            hit = next((e for e in options if _matches(e, (hint,))), None)
            if hit:
                found[clue.key] = hit.entity_id
                break
    return found


PHASE_UNITS = {"current": ["A", "mA"], "voltage": ["V"], "power": ["W", "kW"]}
_PHASE_NAME = re.compile(
    r"(?P<meter>.+?)_(?:(?P<first>current|voltage|(?:real_|active_)?power)_(?:phase_?|l)(?P<end>[123])"
    r"|(?:phase_?|l)(?P<start>[123])_(?P<last>current|voltage|(?:real_|active_)?power))"
)


def phase_readable(hass: HomeAssistant, entity_id: str, role: str) -> bool:
    """Check manual picks as well as suggestions. Selectors alone cannot check units."""
    if not entity_id.startswith("sensor."):
        return False
    entry = er.async_get(hass).async_get(entity_id)
    state = hass.states.get(entity_id)
    if (
        (entry and entry.disabled)
        or state is None
        or state.attributes.get("restored")
        or state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) not in PHASE_UNITS[role]
    ):
        return False
    value = readings.number(hass, entity_id)
    return value is not None and (role != "voltage" or value > 0)


def guess_phases(hass: HomeAssistant, options: Mapping[str, Any]) -> dict[str, str]:
    """Suggest live siblings of a single configured grid meter, never a whole-site scan."""
    registry = er.async_get(hass)
    keys = (
        (CONF_GRID_IMPORT, CONF_GRID_EXPORT)
        if options.get(CONF_GRID_LAYOUT) == LAYOUT_SPLIT
        else (CONF_GRID_POWER,)
    )
    anchors = {eid for key in keys for eid in options.get(key) or ()}
    devices: set[str] = set()
    for eid in anchors:
        entry = registry.async_get(eid)
        if not entry or entry.disabled or not entry.device_id:
            return {}
        devices.add(entry.device_id)
    if len(devices) != 1:
        return {}

    found: dict[str, str] = {}
    meters: set[str] = set()
    for entry in er.async_entries_for_device(registry, devices.pop()):
        match = _PHASE_NAME.fullmatch(entry.entity_id)
        if not match or entry.entity_id in anchors:
            continue
        meter = match["meter"]
        if not all(eid.startswith(meter + "_") for eid in anchors):
            continue
        role = (match["first"] or match["last"]).split("_")[-1]
        phase = match["end"] or match["start"]
        key = f"phase_{role}_{phase}"
        if not phase_readable(hass, entry.entity_id, role):
            continue
        meters.add(meter)
        if key in found or len(meters) > 1:
            return {}
        found[key] = entry.entity_id
    return {
        key: value
        for key, value in found.items()
        if f"phase_current_{key[-1]}" in found
    }


_HACS = f"{HACS_URL}&owner="
_OTHER_WAYS = (
    # name, the integration's domain, where to get it
    (
        "Deye, Sunsynk and Solis",
        "solarman",
        f"{_HACS}davidrapan&repository=ha-solarman",
    ),
    ("Enphase", "enphase_envoy", f"{START_URL}enphase_envoy"),
    ("Fox ESS", "foxess_modbus", f"{_HACS}nathanmarlor&repository=foxess_modbus"),
    ("Fronius", "fronius", f"{START_URL}fronius"),
    ("GoodWe", "goodwe", f"{START_URL}goodwe"),
    ("Growatt", "growatt_server", f"{START_URL}growatt_server"),
    ("Huawei", "huawei_solar", f"{_HACS}wlcrs&repository=huawei_solar"),
    ("iStore online account", "istore_solar", ISTORE_URL),
    ("SolarEdge", "solaredge", f"{START_URL}solaredge"),
    ("SolaX", "solax", f"{START_URL}solax"),
    ("Tesla Powerwall", "powerwall", f"{START_URL}powerwall"),
)


def other_ways(hass: HomeAssistant) -> str:
    """Integrations that can read an inverter for us, as a Markdown list."""
    waiting = {flow["handler"] for flow in hass.config_entries.flow.async_progress()}
    first, rest = [], []
    for name, domain, url in _OTHER_WAYS:
        if domain in hass.config.components:
            first.append(f"- **{name}** is set up")
        elif domain in waiting:
            first.append(f"- Home Assistant has found **[{name}]({url})**")
        else:
            rest.append(f"[{name}]({url})")
    if rest:
        first.append(f"- {'Others: ' if first else ''}{', '.join(rest)}")
    return "\n".join(first)


def _weather_row(hass: HomeAssistant) -> tuple[bool, str, str, str]:
    """The national weather service where there is a good one, or any forecast."""
    why = "tells HECS how hot it will be when Open-Meteo is off or not answering"
    if hass.config.country == "AU":
        return (
            BOM in hass.config.components,
            "Bureau of Meteorology",
            f"{why} (through HACS)",
            f"{HACS_URL}&owner=bremor&repository=bureau_of_meteorology",
        )
    found = bool(hass.states.async_entity_ids("weather"))
    return (found, "A weather forecast", why, f"{START_URL}met")


def checklist(hass: HomeAssistant, *, solar: bool, prefs: dict[str, Any]) -> str:
    """What is installed and what would help, as a Markdown list."""
    has = hass.config.components
    rows: list[tuple[bool, str, str, str]] = [
        (
            bool(prefs.get("energy_sources")),
            "Energy dashboard",
            "lets the wizard fill in your meters for you",
            ENERGY_URL,
        ),
        (
            "recorder" in has,
            "Recorder",
            "lets HECS learn from your past 60 days on day one",
            "",
        ),
        _weather_row(hass),
        (
            "workday" in has,
            "Workday",
            "tells HECS about public holidays",
            f"{START_URL}workday",
        ),
        (
            "mobile_app" in has,
            "The phone app",
            "lets HECS send you alerts",
            "https://companion.home-assistant.io/",
        ),
    ]
    if solar:
        rows += [
            (
                "solcast_solar" in has,
                "Solcast PV Forecast",
                "a very good solar forecast, free for home use (through HACS)",
                f"{HACS_URL}&owner=BJReplay&repository=ha-solcast-solar",
            ),
            (
                "forecast_solar" in has,
                "Forecast.Solar",
                "another solar forecast, built in",
                f"{START_URL}forecast_solar",
            ),
        ]
    lines = []
    for found, name, why, url in rows:
        label = f"[{name}]({url})" if url and not found else name
        state = "set up" if found else "not added"
        lines.append(f"- **{label}**, {state}: {why}")
    return "\n".join(lines)
