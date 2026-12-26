# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A pretend house: meters, an inverter, a car, and a way to move time along."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from math import pi, sin
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryDataWithId
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.hecs.const import DOMAIN
from custom_components.hecs.coordinator import HecsCoordinator

TICK = 30

GRID = "sensor.test_grid_power"
SOLAR = "sensor.test_solar_power"
BATTERY = "sensor.test_battery_power"
SOC = "sensor.test_battery_level"

MODE = "input_select.test_storage_mode"
CHARGE_POWER = "input_number.test_charge_power"
DISCHARGE_POWER = "input_number.test_discharge_power"

NORMAL = "auto"
CHARGING = "charge_from_grid"
HOLDING = "block_discharging"
SELLING = "discharge_to_grid"

# Cheap at night, dear in the evening.
TOU: dict[str, Any] = {
    "plan_type": "tou",
    "plan_name": "Test plan",
    "base_rate": 0.30,
    "export_rate": 0.05,
    "supply": 1.0,
    "windows": [
        {
            "name": "Night",
            "rate": 0.08,
            "start": "00:00",
            "end": "06:00",
            "days": "all",
            "months": [],
            "direction": "import",
        },
        {
            "name": "Peak",
            "rate": 0.60,
            "start": "15:00",
            "end": "21:00",
            "days": "all",
            "months": [],
            "direction": "import",
        },
    ],
}
FLAT: dict[str, Any] = {
    "plan_type": "flat",
    "plan_name": "Test plan",
    "base_rate": 0.30,
    "export_rate": 0.05,
    "supply": 1.0,
    "windows": [],
}

BASE: dict[str, Any] = {
    "has_solar": True,
    "has_battery": True,
    "grid_layout": "net",
    "grid_power": [GRID],
    "solar_power": [SOLAR],
    "battery_layout": "net",
    "battery_power": [BATTERY],
    "battery_soc": SOC,
    "capacity": 10.0,
    "max_charge": 5.0,
    "max_discharge": 5.0,
    "min_soc": 10,
    "round_trip": 90,
    "wear": 0.0,
    "inverter": "none",
    "plan": TOU,
    "open_meteo": True,
    "arrays": [{"name": "Roof", "kwp": 5.0, "tilt": 20.0, "azimuth": 0.0}],
    "notify": [],
    "alerts": [],
}
FRONIUS: dict[str, Any] = {
    "inverter": "fronius_modbus",
    "inverter_roles": {
        "mode": MODE,
        "charge_power": CHARGE_POWER,
        "discharge_power": DISCHARGE_POWER,
    },
}


def sun_payload(now: datetime, peak: float = 800.0, warm: float = 25.0) -> dict:
    """An Open-Meteo answer: a smooth sunny day, every day."""
    first = int(dt_util.start_of_local_day(now).timestamp()) - 86400
    rows: dict[str, list[Any]] = {
        k: []
        for k in (
            "time",
            "global_tilted_irradiance",
            "shortwave_radiation",
            "temperature_2m",
            "wind_speed_10m",
        )
    }
    for index in range(1, 97):
        ends = first + index * 3600
        middle = dt_util.as_local(dt_util.utc_from_timestamp(ends - 1800))
        hour = middle.hour + middle.minute / 60
        light = max(sin((hour - 6) / 12 * pi), 0.0) if 6 <= hour <= 18 else 0.0
        rows["time"].append(ends)
        rows["global_tilted_irradiance"].append(peak * light)
        rows["shortwave_radiation"].append(peak * light)
        rows["temperature_2m"].append(warm - 5 + 10 * light)
        rows["wind_speed_10m"].append(2.0)
    return {"hourly": rows}


def part(
    kind: str, key: str, title: str, data: dict[str, Any]
) -> ConfigSubentryDataWithId:
    """A car, load, appliance or plan."""
    return ConfigSubentryDataWithId(
        data=data, subentry_id=key, subentry_type=kind, title=title, unique_id=None
    )


class House:
    """The house as Home Assistant sees it. All powers are in kW."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        """Start with a quiet house."""
        self.hass = hass
        self.freezer = freezer
        self.entry: MockConfigEntry | None = None
        self.pv = 0.0
        self.load = 0.5
        self.soc = 50.0
        self.obeys = True  # whether the battery does what the inverter is told
        self.battery: float | None = None  # a fixed battery power, + is charging
        self.silent = False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.extra: Callable[[], float] | None = None  # kW used by cars and loads
        hass.bus.async_listen(EVENT_CALL_SERVICE, self._heard)

    @callback  # or the calls could be noted in the wrong order
    def _heard(self, event: Event) -> None:
        name = f"{event.data['domain']}.{event.data['service']}"
        self.calls.append((name, dict(event.data["service_data"])))

    def sent(self, *names: str) -> list[tuple[str, dict[str, Any]]]:
        """Calls to the house's own devices (everything but notifications).

        Without names it sees four helper actions only. To say that nothing at all
        was written, use `written`.
        """
        wanted = names or (
            "input_select.select_option",
            "input_number.set_value",
            "input_boolean.turn_on",
            "input_boolean.turn_off",
        )
        return [c for c in self.calls if c[0] in wanted]

    def written(self) -> list[tuple[str, dict[str, Any]]]:
        """Every call that could change the house, whatever the action.

        Left out: notifications, the weather forecast (it only reads), HECS actions
        and calls whose targets are all HECS's own entities. Orders over a direct
        inverter link are not calls and are not seen here.
        """
        registry = er.async_get(self.hass)

        def ours(data: dict[str, Any]) -> bool:
            ids = data.get("entity_id")
            ids = [ids] if isinstance(ids, str) else ids or []
            found = [registry.async_get(entity_id) for entity_id in ids]
            return bool(found) and all(e and e.platform == DOMAIN for e in found)

        quiet = ("persistent_notification.", "notify.", f"{DOMAIN}.")
        return [
            (name, data)
            for name, data in self.calls
            if not name.startswith(quiet)
            and name != "weather.get_forecasts"
            and not ours(data)
        ]

    @property
    def hub(self) -> HecsCoordinator:
        """The running coordinator."""
        assert self.entry is not None
        hub = self.entry.runtime_data
        assert isinstance(hub, HecsCoordinator)
        return hub

    async def add_inverter(self) -> None:
        """Helpers that stand in for an inverter's entities."""
        hass = self.hass
        assert await async_setup_component(
            hass,
            "input_select",
            {
                "input_select": {
                    "test_storage_mode": {
                        "options": [NORMAL, CHARGING, HOLDING, SELLING],
                        "initial": NORMAL,
                    }
                }
            },
        )
        number = {
            "min": 0,
            "max": 10000,
            "step": 10,
            "initial": 0,
            "unit_of_measurement": "W",
        }
        assert await async_setup_component(
            hass,
            "input_number",
            {
                "input_number": {
                    "test_charge_power": number,
                    "test_discharge_power": number,
                }
            },
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    @property
    def mode(self) -> str:
        """What the inverter is set to."""
        state = self.hass.states.get(MODE)
        return state.state if state else NORMAL

    def _battery_kw(self, load: float) -> float:
        """What the battery does, + is charging."""
        if self.battery is not None:
            return self.battery
        spare = self.pv - load
        mode = self.mode if self.obeys else NORMAL
        if mode == CHARGING:
            power = self.hass.states.get(CHARGE_POWER)
            kw = float(power.state) / 1000 if power else 0.0
            return kw if self.soc < 100 else 0.0
        if mode == SELLING:
            power = self.hass.states.get(DISCHARGE_POWER)
            return -float(power.state) / 1000 if power and self.soc > 5 else 0.0
        if spare > 0:
            return min(spare, 5.0) if self.soc < 100 else 0.0
        if mode == HOLDING or self.soc <= 10:
            return 0.0
        return max(spare, -5.0)

    def report(self, seconds: float = 0.0) -> None:
        """Put the meters in the state machine."""
        load = self.load + (self.extra() if self.extra else 0.0)
        battery = self._battery_kw(load)
        self.soc += battery * seconds / 3600 / 10.0 * 100
        self.soc = min(max(self.soc, 0.0), 100.0)
        grid = load + battery - self.pv
        watts = {"unit_of_measurement": "W", "device_class": "power"}
        put = self.hass.states.async_set
        put(SOLAR, str(round(self.pv * 1000)), watts, force_update=True)
        put(GRID, str(round(grid * 1000)), watts, force_update=True)
        put(BATTERY, str(round(battery * 1000)), watts, force_update=True)
        put(
            SOC,
            f"{self.soc:.2f}",
            {"unit_of_measurement": "%", "device_class": "battery"},
            force_update=True,
        )

    async def start(
        self, options: dict[str, Any] | None = None, parts: list[Any] | None = None
    ) -> MockConfigEntry:
        """Add the entry and set it up."""
        self.report()
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            title="Test house",
            data={},
            options={**BASE, **(options or {})},
            subentries_data=parts or [],
        )
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done(wait_background_tasks=True)
        assert self.entry.state is ConfigEntryState.LOADED
        return self.entry

    async def tick(self, count: int = 1, seconds: int = TICK) -> None:
        """Let time pass, one update at a time."""
        for _ in range(count):
            self.freezer.tick(seconds)
            if not self.silent:
                self.report(seconds)
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done(wait_background_tasks=True)

    async def minutes(self, minutes: float) -> None:
        """Let some minutes pass."""
        await self.tick(round(minutes * 60 / TICK))

    async def jump(self, when: datetime) -> None:
        """Go to a moment, with the meters fresh on arrival."""
        self.freezer.move_to(when)
        self.report()
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done(wait_background_tasks=True)
        await self.tick()

    def entity(self, domain: str, key: str) -> str:
        """The entity id behind a unique id."""
        assert self.entry is not None
        registry = er.async_get(self.hass)
        found = registry.async_get_entity_id(
            domain, DOMAIN, f"{self.entry.entry_id}_{key}"
        )
        assert found, f"no {domain} called {key}"
        return found

    def state(self, domain: str, key: str) -> str:
        """The state of one of our entities."""
        state = self.hass.states.get(self.entity(domain, key))
        assert state is not None
        return state.state

    def attributes(self, domain: str, key: str) -> dict[str, Any]:
        """The attributes of one of our entities."""
        state = self.hass.states.get(self.entity(domain, key))
        assert state is not None
        return dict(state.attributes)

    async def call(
        self, name: str, entity: str | None = None, **data: Any
    ) -> dict[str, Any] | None:
        """Run an action and wait for it."""
        domain, _, service = name.partition(".")
        if entity:
            data["entity_id"] = entity
        answers = self.hass.services.supports_response(domain, service).value == "only"
        result = await self.hass.services.async_call(
            domain, service, data, blocking=True, return_response=answers
        )
        await self.hass.async_block_till_done(wait_background_tasks=True)
        return result

    async def control(self, on: bool = True) -> None:
        """Flip the HECS control switch, as a person would."""
        await self.call(
            f"switch.turn_{'on' if on else 'off'}", self.entity("switch", "control")
        )


def at(text: str) -> datetime:
    """A local time, written as ISO."""
    value = dt_util.parse_datetime(text)
    assert value is not None
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_util.get_default_time_zone())
    return value


def hours(count: float) -> timedelta:
    """Short for timedelta."""
    return timedelta(hours=count)
