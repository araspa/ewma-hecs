# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Actions for scripts, automations and voice."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, cast

import probatio as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service import verify_domain_control
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
from homeassistant.util import yaml as yaml_util

from . import report
from .const import DOMAIN
from .coordinator import local
from .core.battery import BatterySpec
from .core.savings import StoppedError, what_if
from .core.timed import MAX_HOURS, MAX_KWH, MIN_HOURS, MIN_KWH
from .dashboard import VISUAL, build, build_cars, control_card, power_flow_card, visual

if TYPE_CHECKING:
    from .coordinator import HecsCoordinator


def _finite(value: Any) -> float:
    """A number that can be calculated with."""
    number = float(value)
    if not math.isfinite(number):
        raise vol.Invalid("expected a normal number")
    return number


_NUMBER = vol.All(vol.Coerce(float), _finite)
_HOURS = vol.All(_NUMBER, vol.Range(min=0.1, max=48))
_MINUTES = vol.All(_NUMBER, vol.Range(min=1, max=1440))
_PERCENT = vol.All(_NUMBER, vol.Range(min=10, max=100))
_CAR_TARGET = vol.All(_NUMBER, vol.Range(min=20, max=100))
_KW = vol.All(_NUMBER, vol.Range(min=0.05, max=50))
_DAYS = vol.All(vol.Coerce(int), vol.Range(min=7, max=365))

LAYOUT = {vol.Optional("classic", default=False): cv.boolean}
DASHBOARD = vol.Schema(
    {**LAYOUT, vol.Optional("view", default="energy"): vol.In(["energy", "cars"])}
)
SET_EVENT = vol.Schema(
    {
        vol.Required("price"): vol.All(_NUMBER, vol.Range(min=-5, max=50)),  # $/kWh
        vol.Optional("start"): cv.datetime,
        vol.Optional("end"): cv.datetime,
        vol.Optional("hours"): _HOURS,
    }
)
BEST_TIME = vol.Schema(
    {
        vol.Required("minutes"): _MINUTES,
        vol.Required("power"): _KW,
        vol.Optional("before"): cv.datetime,
    }
)
WHAT_IF = vol.Schema(
    {
        vol.Optional("battery_kwh"): vol.All(_NUMBER, vol.Range(min=0, max=200)),
        vol.Optional("solar_scale", default=1.0): vol.All(
            _NUMBER, vol.Range(min=0, max=10)
        ),
        vol.Optional("days", default=30): _DAYS,
    }
)
RUN_LOAD = vol.Schema(
    {vol.Required(ATTR_DEVICE_ID): cv.string, vol.Optional("minutes"): _MINUTES}
)
CHARGE_CAR = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): cv.string,
        vol.Optional("target"): _CAR_TARGET,
        vol.Optional("hours"): vol.All(
            vol.Coerce(float), vol.Range(min=MIN_HOURS, max=MAX_HOURS)
        ),
        vol.Optional("kwh"): vol.All(
            vol.Coerce(float), vol.Range(min=MIN_KWH, max=MAX_KWH)
        ),
    }
)
CHARGE_BATTERY = vol.Schema(
    {
        vol.Optional("target", default=100): _PERCENT,
        vol.Optional("power"): _KW,
        vol.Optional("hours", default=12): _HOURS,
        vol.Optional("by"): cv.datetime,  # v2 X2: a goal for later, not a charge now
    }
)
COMPARE = vol.Schema({vol.Optional("days", default=30): _DAYS})
EMPTY = vol.Schema({})


def _hub(hass: HomeAssistant) -> HecsCoordinator:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return cast("HecsCoordinator", entry.runtime_data)
    raise ServiceValidationError("HECS is not running")


def _part(hub: HecsCoordinator, device_id: str, known: Mapping[str, Any]) -> str:
    """Subentry id of the car or load behind a device."""
    device = dr.async_get(hub.hass).async_get(device_id)
    prefix = f"{hub.config_entry.entry_id}_"
    for domain, key in device.identifiers if device else ():
        if domain == DOMAIN and key.removeprefix(prefix) in known:
            return key.removeprefix(prefix)
    names = ", ".join(x.name for x in known.values()) or "none set up"
    raise ServiceValidationError(f"Pick one of these HECS devices: {names}")


def _when(value: datetime) -> datetime:
    """Times without a zone are local."""
    if value.tzinfo is None:
        return value.replace(tzinfo=dt_util.get_default_time_zone())
    return value


async def _set_event(call: ServiceCall) -> None:
    hub = _hub(call.hass)
    # A free hour lasts sixty minutes even when the local clock moves.
    start = (
        dt_util.as_utc(_when(call.data["start"]))
        if "start" in call.data
        else dt_util.utcnow()
    )
    if "end" in call.data:
        end = dt_util.as_utc(_when(call.data["end"]))
    else:
        end = start + timedelta(hours=call.data.get("hours", 1))
    if end <= start or end <= dt_util.utcnow():
        raise ServiceValidationError("The end has to be after the start and after now")
    hub.set_event(start, end, call.data["price"])


async def _best_time(call: ServiceCall) -> ServiceResponse:
    before = _when(call.data["before"]) if "before" in call.data else None
    hub = _hub(call.hass)
    if not hub.slots:
        # A price or setting change can invalidate a calculation in flight.
        # Wait for the normal coordinator, without triggering device control
        # from a read-only question or resurrecting the withdrawn plan.
        ready = asyncio.Event()

        @callback
        def updated() -> None:
            if hub.slots:
                ready.set()

        remove = hub.async_add_listener(updated)
        try:
            async with asyncio.timeout(45):
                while not hub.slots:
                    ready.clear()
                    await ready.wait()
        except TimeoutError as err:
            raise ServiceValidationError(
                "Waiting for a new energy plan. Check the meters and try again."
            ) from err
        finally:
            remove()
    return hub.best_time(call.data["minutes"], call.data["power"], before)


async def _what_if(call: ServiceCall) -> ServiceResponse:
    hub = _hub(call.hass)
    rows = hub.priced_rows(call.data["days"])
    if len(rows) < 7 * 24:
        what = "history with live prices" if hub.tariff.live else "history"
        raise ServiceValidationError(f"This needs at least a week of {what}")
    spec = hub.battery_spec() if hub.has_battery else BatterySpec(0.0, 5.0, 5.0)
    size = call.data.get("battery_kwh")
    if size is not None:
        # A bigger battery usually comes with more power, up to a point.
        grow = max(size / spec.capacity, 1.0) if spec.capacity else 1.0
        spec = replace(
            spec,
            capacity=size,
            max_charge=min(spec.max_charge * grow, max(spec.max_charge, 10.0)),
            max_discharge=min(spec.max_discharge * grow, max(spec.max_discharge, 10.0)),
        )
    limits = replace(hub.limits(), storm_soc=0.0)
    tariff = replace(hub.tariff, events=[], dynamic_import=[], dynamic_export=[])
    # On a fixed plan only a special price is kept, and never as a live one. These
    # hours keep the price that was paid, as they do when plans are compared.
    kept, live = hub.ledger.kept_s, hub.ledger.live_s
    special = {
        r.ts
        for r in rows
        if not tariff.live
        and r.ts in kept
        and not live.get(r.ts)
        and r.ts >= hub.live_until
    }

    sales_stop = hub.foresight.selling_stops(dt_util.utcnow().timestamp())

    def work() -> tuple[float, float]:
        return what_if(
            rows,
            tariff,
            spec,
            limits,
            local,
            solar_scale=call.data["solar_scale"],
            special=special,
            sales_stop=sales_stop,
            stopped=lambda: hub._closing,
        )

    try:
        self_use, simulated = await hub.hass.async_add_executor_job(work)
    except StoppedError as err:
        raise ServiceValidationError("HECS is stopping") from err
    days = len(rows) / 24
    return {
        "days": round(days, 1),
        "self_use_cost": round(self_use, 2),
        "simulated_cost": round(simulated, 2),
        "difference_per_year": round((self_use - simulated) / days * 365, 0),
        "battery_kwh": round(spec.capacity, 1),
    }


async def _run_load(call: ServiceCall) -> None:
    hub = _hub(call.hass)
    key = _part(hub, call.data[ATTR_DEVICE_ID], hub.loads)
    await hub.async_run_load(key, call.data.get("minutes"))


async def _charge_car(call: ServiceCall) -> None:
    hub = _hub(call.hass)
    key = _part(hub, call.data[ATTR_DEVICE_ID], hub.cars)
    await hub.async_charge_car(
        key, call.data.get("target"), call.data.get("hours"), call.data.get("kwh")
    )


async def _charge_battery(call: ServiceCall) -> None:
    if "by" in call.data:  # v2 X2
        _battery_goal(call)
        return
    await _hub(call.hass).async_charge_battery(
        call.data["target"], call.data.get("power"), call.data["hours"]
    )


def _battery_goal(call: ServiceCall) -> None:
    """Be at least this full by a set time, buying only if the plan has to."""
    hub = _hub(call.hass)
    if not hub.has_battery:
        raise ServiceValidationError("There is no home battery to set a goal for")
    when = _when(call.data["by"])
    if when <= dt_util.now():
        raise ServiceValidationError("The goal time has to be after now")
    hub.foresight.set_once(call.data["target"], when)


async def _clear_events(call: ServiceCall) -> None:
    _hub(call.hass).clear_events()


async def _back_to_auto(call: ServiceCall) -> None:
    await _hub(call.hass).async_back_to_auto()


def _own_note(hub: HecsCoordinator) -> dict[str, str]:
    """Why the house's own plan has no cost, when a demand charge is the reason."""
    foresight = hub.foresight
    if not (foresight.demand_problem or (foresight.demand and not hub.tariff.live)):
        return {}  # with live prices, a missing price can be the reason too
    return {
        "note": "The demand charge of your own plan is not known for all of these days"
    }


async def _compare(call: ServiceCall) -> ServiceResponse:
    hub = _hub(call.hass)
    days, plans, best = await hub.hass.async_add_executor_job(
        hub.compare, call.data["days"]
    )
    if not days:
        raise ServiceValidationError("There is no full day of history yet")
    added = {p.name for p in hub.company_plans}
    note = _own_note(hub)
    return {
        "days": days,
        "plans": [
            {
                "plan": name,
                "cost": None if cost is None else round(cost, 2),
                "comparable": cost is not None,
                "battery_retimed_best_case": None
                if (found := best.get(name)) is None
                else round(found, 2),
                "added_by_hecs": name in added,
                **(note if cost is None and name == hub.tariff.name else {}),
            }
            for name, cost in plans
        ],
    }


async def _dashboard(call: ServiceCall) -> ServiceResponse:
    hub = _hub(call.hass)
    if call.hass.data.get(VISUAL) and not call.data["classic"]:
        view = visual(hub, call.data["view"])
    else:
        view = build_cars(hub) if call.data.get("view") == "cars" else build(hub)
    return {"yaml": yaml_util.dump(view)}


async def _control_card(call: ServiceCall) -> ServiceResponse:
    hub = _hub(call.hass)
    card = (
        visual(hub, "control")
        if call.hass.data.get(VISUAL) and not call.data["classic"]
        else control_card(hub)
    )
    return {"yaml": yaml_util.dump(card)}


async def _power_flow_card(call: ServiceCall) -> ServiceResponse:
    return {"yaml": yaml_util.dump(power_flow_card(_hub(call.hass)))}


async def _report(call: ServiceCall) -> ServiceResponse:
    version = (await async_get_integration(call.hass, DOMAIN)).version
    return report.build(_hub(call.hass), str(version or "unknown"))


def _order(
    handler: Callable[[ServiceCall], Awaitable[None]],
) -> Callable[[ServiceCall], Coroutine[Any, Any, None]]:
    """Refuse an order from a person who may look at HECS but not control it.

    Home Assistant checks this for buttons and switches, but not for actions like
    these. An automation has no person behind it, and is let through.
    """
    allowed = verify_domain_control(DOMAIN)(handler)

    async def run(call: ServiceCall) -> None:
        _hub(call.hass)  # with HECS removed, say that and not that it is forbidden
        await allowed(call)

    return run


@callback
def async_register(hass: HomeAssistant) -> None:
    """Register every action. The ones that change something are orders."""
    only = SupportsResponse.ONLY
    add = hass.services.async_register
    add(DOMAIN, "set_event", _order(_set_event), SET_EVENT)
    add(DOMAIN, "clear_events", _order(_clear_events), EMPTY)
    add(DOMAIN, "best_time", _best_time, BEST_TIME, supports_response=only)
    add(DOMAIN, "what_if", _what_if, WHAT_IF, supports_response=only)
    add(DOMAIN, "run_load", _order(_run_load), RUN_LOAD)
    add(DOMAIN, "charge_car", _order(_charge_car), CHARGE_CAR)
    add(DOMAIN, "charge_battery", _order(_charge_battery), CHARGE_BATTERY)
    add(DOMAIN, "back_to_auto", _order(_back_to_auto), EMPTY)
    add(DOMAIN, "compare_plans", _compare, COMPARE, supports_response=only)
    add(DOMAIN, "get_dashboard", _dashboard, DASHBOARD, supports_response=only)
    add(
        DOMAIN,
        "get_control_card",
        _control_card,
        vol.Schema(LAYOUT),
        supports_response=only,
    )
    add(DOMAIN, "get_power_flow_card", _power_flow_card, EMPTY, supports_response=only)
    add(DOMAIN, "get_report", _report, EMPTY, supports_response=only)
