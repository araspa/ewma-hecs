"""Sensors."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import KIND_AC
from .coordinator import Data, HecsConfigEntry, HecsCoordinator
from .core.flows import Flows
from .core.health import LEARN_DAYS, STAGES, WATCH_DAYS
from .core.hindsight import HECS_RAN, OTHERS_RAN, Hindsight, by_runner, totals
from .core.planner import CHARGE, EXPORT, HOLD, SELF_USE
from .energy import meter_sensors
from .entity import HecsEntity, parts

PARALLEL_UPDATES = 0
MONEY = "money"
PRICE = "price"


@dataclass(frozen=True, kw_only=True)
class HecsSensor(SensorEntityDescription):
    """A sensor and how to fill it."""

    value: Callable[[HecsCoordinator, Data], Any]
    attrs: Callable[[HecsCoordinator, Data], Mapping[str, Any]] | None = None
    when: Callable[[HecsCoordinator], bool] = lambda _hub: True


@dataclass(frozen=True, kw_only=True)
class PartSensor(SensorEntityDescription):
    """A sensor of one car, load or appliance."""

    value: Callable[[Any], Any]
    attrs: Callable[[Any], Mapping[str, Any]] | None = None
    when: Callable[[Any], bool] = field(default=lambda _part: True)


# Another plan is only named as cheapest when it would save more than both of
# these over the 30 days. A smaller gap is within what a month can change.
SWITCH_SHARE = 0.02  # of the cost on the house's own plan
SWITCH_LEAST = 1.0  # in the house's currency


def _spare(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    """Who gets the spare sun, and how far the home battery has handed over."""
    share = data.spare_share
    return {
        "order": hub.spare_names(),
        "battery_hands_over": None if share is None else round(share * 100),
    }


def _switch_saving(hub: HecsCoordinator, data: Data) -> float | None:
    """What the cheapest other plan would have saved over the house's own plan."""
    costs = {n: c for n, c in data.plans if c is not None}
    own = costs.pop(hub.tariff.name, None)
    if own is None or not costs:
        return None
    return max(own - min(costs.values()), 0.0)


def _cheapest_plan(hub: HecsCoordinator, data: Data) -> str | None:
    """The house's own plan, unless another would clearly have cost less."""
    priced = [n for n, c in data.plans if c is not None]
    if len(priced) < 2:
        return None  # with only one plan that can be priced, nothing to compare
    own = dict(data.plans).get(hub.tariff.name)
    saving = _switch_saving(hub, data)
    if own is None or saving is None:
        return priced[0]
    if saving > SWITCH_SHARE * abs(own) and saving > SWITCH_LEAST:
        return priced[0]
    return hub.tariff.name


def _plan(_hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    return {
        "action": data.action,
        "planned_action": data.plan.action,
        "target_soc": data.plan.target_soc,
        "plan": [
            {
                "start": s.start.isoformat(timespec="minutes"),
                "action": s.action,
                "battery": round(s.soc),
                "solar": round(s.pv / s.hours, 2),
                "house": round(s.load / s.hours, 2),
                "cars_and_loads": round(s.flex / s.hours, 2),
                "grid_in": round(s.grid_in / s.hours, 2),
                "grid_out": round(s.grid_out / s.hours, 2),
                "price": round(s.buy, 4),
            }
            for s in data.plan.slots
        ],
    }


def _providers(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    return {
        "providers": {
            name: {
                "correction": round(skill.multiplier, 2),
                "say": round(skill.weight, 2),
                "days_scored": skill.ratio.n,
            }
            for name, skill in hub.solar.skills.items()
        }
    }


def _solar_error(hub: HecsCoordinator, _data: Data) -> float | None:
    error = hub.solar.day_error.value
    return None if error is None else error * 100


def _load_error(hub: HecsCoordinator, _data: Data) -> float | None:
    error = hub.load_model.day_error.value
    return None if error is None else error * 100


def _round_trip(hub: HecsCoordinator, _data: Data) -> float | None:
    value = hub.measured_round_trip()
    return None if value is None else value * 100


def _ai(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    def percent(value: float | None) -> float | None:
        return None if value is None else round(value * 100, 1)

    ai = hub.ai
    share, sun, use = hub.ai_vote()
    return {
        "for_day": ai.get("day"),
        "ai_solar": ai.get("solar"),
        "ai_house": ai.get("load"),
        "hecs_solar": ai.get("own_solar"),
        "hecs_house": ai.get("own_load"),
        "ai_typical_error": percent(hub.ai_error.value),
        "hecs_typical_error": percent(hub.own_error.value),
        "days_scored": hub.ai_error.n,
        "say_in_the_forecast": percent(share),
        "solar_moved_by": percent(sun - 1),
        "house_moved_by": percent(use - 1),
    }


def _look(hub: HecsCoordinator) -> Hindsight | None:
    return hub.hindsight[-1] if hub.hindsight else None


def _missed(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    look = _look(hub)
    if look is None:
        return {}
    lost, _ = totals(hub.hindsight)
    return {
        "day": look.day,
        "paid": round(look.paid, 2),
        "best_possible": round(look.perfect, 2),
        "without_planning": round(look.simple, 2),
        "from_running_short": round(look.short, 2),
        "from_buying_too_much": round(look.spare, 2),
        "from_other_causes": round(max(look.lost - look.short - look.spare, 0.0), 2),
        "days_judged": len(hub.hindsight),
        "missed_in_those_days": round(lost, 2),
    }


def _score(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    _, score = totals(hub.hindsight)
    split = by_runner(hub.hindsight)
    hecs_days, hecs_score = split[HECS_RAN]
    other_days, other_score = split[OTHERS_RAN]
    return {
        "day": look.day if (look := _look(hub)) else None,
        "score_over_days_judged": None if score is None else round(score),
        "days_judged": len(hub.hindsight),
        "score_when_hecs_ran": None if hecs_score is None else round(hecs_score),
        "days_hecs_ran": hecs_days,
        "score_when_others_ran": None if other_score is None else round(other_score),
        "days_others_ran": other_days,
        "caution": round(hub.trim.value, 2),
        "days_caution_learned_from": hub.trim.days,
    }


def _review(hub: HecsCoordinator, _data: Data) -> dict[str, Any]:
    def percent(value: Any) -> float | None:
        return round(value * 100) if isinstance(value, int | float) else None

    review = hub.review
    return {
        "day": review.get("day"),
        "sun_against_forecast": percent(review.get("sun_miss")),
        "use_against_forecast": percent(review.get("use_miss")),
        "ai_note": review.get("ai_note"),
        "ai_tip": review.get("ai_tip"),
    }


def _solar(hub: HecsCoordinator) -> bool:
    return hub.has_solar


def _battery(hub: HecsCoordinator) -> bool:
    return hub.has_battery


def _indoor(hub: HecsCoordinator) -> bool:
    return bool(hub.options.get("indoor_temp"))


def _saves(hub: HecsCoordinator) -> bool:
    return hub.has_solar or hub.has_battery


def _both(hub: HecsCoordinator) -> bool:
    return hub.has_solar and hub.has_battery


def _stage(hub: HecsCoordinator, data: Data) -> dict[str, Any]:
    return {
        "days_to_go": data.days_to_go,
        "days_learned": hub.load_model.days_learned,
        "days_needed": LEARN_DAYS,
        "days_watching_needed": WATCH_DAYS,
        "would_do_now": data.action,
    }


def _flow(
    key: str, value: Callable[[Flows], float], when: Callable[[HecsCoordinator], bool]
) -> HecsSensor:
    """One of the seven flows: who feeds whom right now."""
    return HecsSensor(
        key=f"flow_{key}",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda _h, d: None if d.flows is None else round(value(d.flows), 3),
        when=when,
    )


FLOWS: tuple[HecsSensor, ...] = (
    _flow("solar_house", lambda f: f.solar_house, _solar),
    _flow("solar_battery", lambda f: f.solar_battery, _both),
    _flow("solar_grid", lambda f: f.solar_grid, _solar),
    _flow("battery_house", lambda f: f.battery_house, _battery),
    _flow("battery_grid", lambda f: f.battery_grid, _battery),
    _flow("grid_house", lambda f: f.grid_house, lambda _hub: True),
    _flow("grid_battery", lambda f: f.grid_battery, _battery),
)


SENSORS: tuple[HecsSensor, ...] = (
    HecsSensor(key="why", value=lambda _h, d: d.why[:255], attrs=_plan),
    HecsSensor(
        key="stage",
        device_class=SensorDeviceClass.ENUM,
        options=STAGES,
        value=lambda _h, d: d.stage,
        attrs=_stage,
    ),
    *FLOWS,
    HecsSensor(
        key="battery_spare",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.stored_spare,
        when=_battery,
    ),
    HecsSensor(
        key="battery_action",
        device_class=SensorDeviceClass.ENUM,
        options=[SELF_USE, HOLD, CHARGE, EXPORT],
        value=lambda h, _d: h.battery.mode,
        when=_battery,
    ),
    HecsSensor(
        key="runs_low_at",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda _h, d: d.runs_low_at,
        when=_battery,
    ),
    HecsSensor(
        key="plan_cost",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.plan.cost if d.plan.slots else None,
    ),
    HecsSensor(
        key="price",
        native_unit_of_measurement=PRICE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value=lambda _h, d: d.price,
    ),
    HecsSensor(
        key="sell_price",
        native_unit_of_measurement=PRICE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=3,
        value=lambda _h, d: d.sell,
        when=_solar,
    ),
    HecsSensor(key="price_period", value=lambda _h, d: d.period),
    HecsSensor(
        key="next_price_change",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda _h, d: d.next_change,
    ),
    HecsSensor(
        key="solar_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.solar_today,
        attrs=_providers,
        when=_solar,
    ),
    HecsSensor(
        key="solar_left",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.solar_left,
        when=_solar,
    ),
    HecsSensor(
        key="solar_tomorrow",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.solar_tomorrow,
        when=_solar,
    ),
    HecsSensor(
        key="load_tomorrow",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda _h, d: d.load_tomorrow,
    ),
    HecsSensor(
        key="house_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda _h, d: d.load_kw,
    ),
    HecsSensor(
        key="spare_power",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value=lambda _h, d: d.spare_kw,
        attrs=_spare,
        when=_solar,
    ),
    HecsSensor(
        key="cost_today",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.today.actual if d.today else None,
        attrs=lambda _h, d: {"supply_charge": d.today.supply} if d.today else {},
    ),
    HecsSensor(
        key="saved_today",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.today.saved_total if d.today else None,
        attrs=lambda _h, d: (
            {"by_battery": round(d.today.saved_battery, 2)} if d.today else {}
        ),
        when=_saves,
    ),
    HecsSensor(
        key="cost_month",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.month.actual if d.month else None,
        attrs=lambda _h, d: (
            {"supply_charge": round(d.month.supply, 2), "days": d.month.days}
            if d.month
            else {}
        ),
    ),
    HecsSensor(
        key="saved_month",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.month.saved_total if d.month else None,
        attrs=lambda _h, d: (
            {"by_battery": round(d.month.saved_battery, 2)} if d.month else {}
        ),
        when=_saves,
    ),
    HecsSensor(
        key="cost_gap",
        native_unit_of_measurement=MONEY,
        value=lambda _h, d: d.gap_month,
    ),
    HecsSensor(
        key="cheapest_plan",
        value=_cheapest_plan,
        attrs=lambda h, d: {
            "switch_would_save": (
                None if (s := _switch_saving(h, d)) is None else round(s, 2)
            ),
            "last_30_days": {
                n: "not comparable" if c is None else round(c, 2) for n, c in d.plans
            },
            "battery_retimed_best_case": {
                n: round(c, 2) for n, c in d.plans_retimed.items() if c is not None
            },
            "added_by_hecs": d.plans_added,
        },
        when=lambda h: bool(h.other_plans or h.company_plans),
    ),
    HecsSensor(
        key="backup_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        value=lambda h, _d: h.backup_hours(),
        when=_battery,
    ),
    HecsSensor(
        key="capacity",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h, _d: h.capacity.estimate(h.rated)[0],
        attrs=lambda h, _d: {
            "confirmed": h.capacity.estimate(h.rated)[1],
            "label_size": h.rated,
            "deep_discharges_measured": len(h.capacity.drops),
        },
        when=_battery,
    ),
    HecsSensor(
        key="round_trip",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_round_trip,
        when=_battery,
    ),
    HecsSensor(
        key="margin",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h, _d: h.margin.value,
        when=_battery,
    ),
    HecsSensor(
        key="trust",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda _h, d: d.trust,
        attrs=lambda h, _d: {
            "days_learned": h.load_model.days_learned,
            "days_by_weekday": h.load_model.days_by_weekday,
            "load_vs_simple_guess": h.load_skill.value,
            "today_so_far_on": h.in_day.on,
            "today_so_far_ratio": round(h.today_ratio, 3),
        },
    ),
    HecsSensor(
        key="solar_error",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_solar_error,
        when=_solar,
    ),
    HecsSensor(
        key="load_error",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=_load_error,
    ),
    HecsSensor(
        key="house_holds",
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda h, _d: h.thermal.time_constant if h.thermal.ready else None,
        when=_indoor,
    ),
    HecsSensor(
        key="coast_time",
        native_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        value=lambda h, d: d.coast_hours if h.thermal.ready else None,
        when=_indoor,
    ),
    HecsSensor(
        key="health",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda _h, d: (
            "; ".join(d.problems.values())[:255] if d.problems else "All good"
        ),
        attrs=lambda _h, d: {"problems": list(d.problems.values())},
    ),
    HecsSensor(
        key="missed_saving",
        native_unit_of_measurement=MONEY,
        value=lambda h, _d: look.lost if (look := _look(h)) else None,
        attrs=_missed,
        when=_battery,
    ),
    HecsSensor(
        key="plan_score",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value=lambda h, _d: look.score if (look := _look(h)) else None,
        attrs=_score,
        when=_battery,
    ),
    HecsSensor(
        key="review",
        value=lambda h, _d: (h.review.get("text") or "")[:255] or None,
        attrs=_review,
        when=_battery,
    ),
    HecsSensor(
        key="second_opinion",
        value=lambda h, _d: h.ai.get("note"),
        attrs=_ai,
        when=lambda h: bool(h.ai_entity),
    ),
)

CAR_SENSORS: tuple[PartSensor, ...] = (
    PartSensor(
        key="car_status",
        value=lambda c: c.command.reason[:255],
        attrs=lambda c: {
            "amps": c.command.amps if c.command.on else 0,
            "battery_kwh": round(c.pack_kwh, 1),
            "battery_measured": c.pack.estimate(0.0)[1],
            "house_meters_see": (
                None if c.match.seen is None else round(c.match.seen * 100)
            ),
        },
    ),
    PartSensor(
        key="next_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda c: c.next_start,
    ),
)

LOAD_SENSORS: tuple[PartSensor, ...] = (
    PartSensor(key="load_status", value=lambda x: x.command.reason[:255]),
    PartSensor(
        key="minutes_today",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_display_precision=0,
        value=lambda x: x.control.minutes_today,
    ),
    PartSensor(
        key="next_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda x: x.next_start,
        when=lambda x: x.kind != KIND_AC and x.controllable,
    ),
    PartSensor(
        key="comfort_advice",
        value=lambda x: x.advice.reason[:255] if x.advice else None,
        attrs=lambda x: {"action": x.advice.action} if x.advice else {},
        when=lambda x: x.kind == KIND_AC,
    ),
)

APPLIANCE_SENSORS: tuple[PartSensor, ...] = (
    PartSensor(
        key="last_run_cost",
        native_unit_of_measurement=MONEY,
        value=lambda t: t.last_run.cost if t.last_run else None,
        attrs=lambda t: {"runs": t.runs},
    ),
    PartSensor(
        key="last_run_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value=lambda t: t.last_run.kwh if t.last_run else None,
    ),
    PartSensor(
        key="usual_run_energy",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value=lambda t: t.typical_kwh.value,
    ),
)


async def async_setup_entry(
    _hass: HomeAssistant,
    entry: HecsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors that make sense for this house."""
    hub = entry.runtime_data
    entities: list[Any] = [Sensor(hub, d) for d in SENSORS if d.when(hub)]
    for key, car in hub.cars.items():
        entities += [
            PartEntity(hub, d, car, key, car.name) for d in CAR_SENSORS if d.when(car)
        ]
    for key, load in hub.loads.items():
        entities += [
            PartEntity(hub, d, load, key, load.name)
            for d in LOAD_SENSORS
            if d.when(load)
        ]
    for key, (name, _, tracker) in hub.appliances.items():
        entities += [PartEntity(hub, d, tracker, key, name) for d in APPLIANCE_SENSORS]
    entities += meter_sensors(hub)
    for part, group in parts(hub, entities):
        async_add_entities(group, config_subentry_id=part)


class _Base(HecsEntity, SensorEntity):
    """Fills in the currency."""

    _unrecorded_attributes = frozenset(
        {"plan", "providers", "last_30_days", "problems"}
    )

    def __init__(
        self, hub: HecsCoordinator, description: SensorEntityDescription, *part: str
    ) -> None:
        super().__init__(hub, description, *part)
        currency = hub.hass.config.currency
        if description.native_unit_of_measurement == MONEY:
            self._attr_native_unit_of_measurement = currency
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_suggested_display_precision = 2
        elif description.native_unit_of_measurement == PRICE:
            self._attr_native_unit_of_measurement = f"{currency}/kWh"


class Sensor(_Base):
    """A sensor of the house."""

    entity_description: HecsSensor

    @property
    def native_value(self) -> Any:
        """The value."""
        return self.entity_description.value(self.hub, self.hub.data)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """More detail."""
        attrs = self.entity_description.attrs
        return attrs(self.hub, self.hub.data) if attrs else None


class PartEntity(_Base):
    """A sensor of one car, load or appliance."""

    entity_description: PartSensor

    def __init__(
        self,
        hub: HecsCoordinator,
        description: PartSensor,
        source: Any,
        part: str,
        name: str,
    ) -> None:
        """Keep the thing it reads from."""
        super().__init__(hub, description, part, name)
        self.source = source

    @property
    def native_value(self) -> Any:
        """The value."""
        return self.entity_description.value(self.source)

    @property
    def extra_state_attributes(self) -> Mapping[str, Any] | None:
        """More detail."""
        attrs = self.entity_description.attrs
        return attrs(self.source) if attrs else None
