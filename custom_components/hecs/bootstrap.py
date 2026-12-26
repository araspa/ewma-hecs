# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Learn from the past on day one, using Home Assistant's own statistics."""

from __future__ import annotations

import logging
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.recorder import get_instance
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_CHARGE,
    CONF_BATTERY_DISCHARGE,
    CONF_BATTERY_FLIP,
    CONF_BATTERY_LAYOUT,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_GRID_EXPORT,
    CONF_GRID_FLIP,
    CONF_GRID_IMPORT,
    CONF_GRID_LAYOUT,
    CONF_GRID_POWER,
    CONF_HAS_BATTERY,
    CONF_HAS_SOLAR,
    CONF_KIND,
    CONF_LOAD_POWER,
    CONF_OUTDOOR,
    CONF_POWER,
    CONF_SOLAR_POWER,
    KIND_AC,
    LAYOUT_SPLIT,
)
from .core.ledger import HourRow
from .core.savings import price_history
from .meters import makes_power, no_export

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.core import HomeAssistant

    from .coordinator import HecsCoordinator

_LOGGER = logging.getLogger(__name__)

DAYS = 60
SUN_DOWN = -0.833  # degrees: the top of the sun is just under the horizon
CAR_MARGIN = 1.1

type Means = dict[str, dict[int, float]]


def _total(means: Means, ids: list[str] | None, hour: int) -> float | None:
    """Sum of sensors for an hour; None when any of them has no data."""
    if not ids:
        return None
    # A sensor that was saved twice counts once.
    values = [means.get(i, {}).get(hour) for i in dict.fromkeys(ids)]
    return None if None in values else sum(v for v in values if v is not None)


def _dark(hass: HomeAssistant, hour: int) -> bool:
    """Whether the sun was down for the whole of a past hour."""
    # Imported late because only this needs it.
    from astral import Observer  # noqa: PLC0415
    from astral.sun import elevation  # noqa: PLC0415

    place = Observer(hass.config.latitude, hass.config.longitude)
    return all(
        elevation(place, dt_util.utc_from_timestamp(ts), with_refraction=False)
        < SUN_DOWN
        for ts in (hour, hour + 3600)
    )


def fill_nights(hass: HomeAssistant, means: Means, solar: list[str]) -> None:
    """Many inverters go to sleep after sunset, so solar with no reading is zero then.

    By day a missing reading stays unknown, and so does a sensor with no past at all.
    """
    tables = [table for name in solar if (table := means.get(name))]
    for hour in {h for table in means.values() for h in table}:
        asleep = [table for table in tables if hour not in table]
        if asleep and _dark(hass, hour):
            for table in asleep:
                table[hour] = 0.0


def build_rows(
    means: Means,
    options: Mapping[str, Any],
    ev_ids: list[str],
    flex_ids: list[str],
) -> list[HourRow]:
    """Turn hourly averages in kW into history rows. Incomplete hours are skipped."""

    def pair(
        layout: str, net: str, flip: str, first: str, second: str, hour: int
    ) -> tuple[float, float] | None:
        if options.get(layout) == LAYOUT_SPLIT:
            a = _total(means, options.get(first), hour)
            b = _total(means, options.get(second), hour)
            if not options.get(second) and (
                not makes_power(options)
                or (second == CONF_GRID_EXPORT and no_export(options))
            ):
                b = 0.0
            return None if a is None or b is None else (abs(a), abs(b))
        value = _total(means, options.get(net), hour)
        if value is None:
            return None
        if options.get(flip):
            value = -value
        return max(value, 0.0), max(-value, 0.0)

    rows = []
    hours = sorted({h for table in means.values() for h in table})
    # Solar or a battery that only a direct connection reads has no past, and no past
    # is not zero.
    has_battery = bool(
        options.get(CONF_HAS_BATTERY)
        or options.get(CONF_BATTERY_POWER)
        or options.get(CONF_BATTERY_DISCHARGE)
    )
    has_solar = bool(options.get(CONF_HAS_SOLAR) or options.get(CONF_SOLAR_POWER))
    for hour in hours:
        grid = pair(
            CONF_GRID_LAYOUT,
            CONF_GRID_POWER,
            CONF_GRID_FLIP,
            CONF_GRID_IMPORT,
            CONF_GRID_EXPORT,
            hour,
        )
        battery: tuple[float, float] | None = (0.0, 0.0)
        if has_battery:
            battery = pair(
                CONF_BATTERY_LAYOUT,
                CONF_BATTERY_POWER,
                CONF_BATTERY_FLIP,
                CONF_BATTERY_CHARGE,
                CONF_BATTERY_DISCHARGE,
                hour,
            )
        pv: float | None = 0.0
        if has_solar:
            pv = _total(means, options.get(CONF_SOLAR_POWER), hour)
        if grid is None or battery is None or pv is None:
            continue
        load = _total(means, options.get(CONF_LOAD_POWER), hour)
        if load is None:
            load = pv + grid[0] + battery[1] - grid[1] - battery[0]
        load = max(load, 0.0)
        car = sum(means.get(i, {}).get(hour, 0.0) for i in ev_ids)
        # More than the whole house used was charged somewhere else. Meters differ a
        # little, so a tenth more still counts as here.
        car = 0.0 if car > load * CAR_MARGIN else min(car, load)
        flex = min(sum(means.get(i, {}).get(hour, 0.0) for i in flex_ids), load - car)
        rows.append(
            HourRow(
                ts=hour,
                pv=max(pv, 0.0),
                load=load,
                ev=max(car, 0.0),
                flex=max(flex, 0.0),
                grid_in=grid[0],
                grid_out=grid[1],
                batt_in=battery[0],
                batt_out=battery[1],
                seconds=3600.0,
                t_out=means.get(str(options.get(CONF_OUTDOOR)), {}).get(hour),
                soc=means.get(str(options.get(CONF_BATTERY_SOC)), {}).get(hour),
            )
        )
    return rows


def use_unknown(hub: HecsCoordinator, means: Means, row: HourRow) -> bool:
    """Whether a car or a load may be in this hour's house use, with nothing to say so.

    A house that used too little to hold it rules it out. A car's meter that never
    kept averages leaves every hour open, and so does one that says more than the
    house used: a part of it may have been here. For a load only a hole in its
    history counts: one that nobody metered yet was always part of the house. So was
    a car that HECS can only watch.
    """
    for car in hub.cars.values():
        if not (car.controllable or car.has_timer):
            continue
        meter, spec = car.data.get(CONF_POWER), car.control.spec
        kw = means.get(meter, {}).get(row.ts) if meter else 0.0
        unknown = kw is None or (kw > 0 and not row.ev)
        if unknown and row.load >= spec.kw(spec.max_amps) / 2:
            return True
    for load in hub.loads.values():
        if load.data.get(CONF_KIND) == KIND_AC or not load.controllable:
            continue
        table = means.get(str(load.data.get(CONF_POWER)), {})
        hole = table and row.ts not in table and min(table) < row.ts < max(table)
        if hole and row.load >= load.control.spec.kw / 2:
            return True
    return False


async def async_backfill(hub: HecsCoordinator) -> int:
    """Fill the history from the recorder. Returns the number of days learned."""
    hass, options = hub.hass, hub.options
    if "recorder" not in hass.config.components:
        return 0
    # Imported here so that HECS also runs without the recorder.
    from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
        get_metadata,
        statistics_during_period,
    )

    ids: set[str] = set()
    for key in (
        CONF_GRID_POWER,
        CONF_GRID_IMPORT,
        CONF_GRID_EXPORT,
        CONF_SOLAR_POWER,
        CONF_BATTERY_POWER,
        CONF_BATTERY_CHARGE,
        CONF_BATTERY_DISCHARGE,
        CONF_LOAD_POWER,
    ):
        ids.update(options.get(key) or ())
    for key in (CONF_BATTERY_SOC, CONF_OUTDOOR):
        if options.get(key):
            ids.add(options[key])
    ev_ids = [
        c.data[CONF_POWER]
        for c in hub.cars.values()
        if c.data.get(CONF_POWER) and (c.controllable or c.has_timer)
    ]
    flex_ids = [
        x.data[CONF_POWER]
        for x in hub.loads.values()
        if x.data.get(CONF_POWER)
        and x.data.get(CONF_KIND) != KIND_AC
        and x.controllable
    ]
    ids.update(ev_ids, flex_ids)

    # A power statistic with no unit is in W, as a live reading with no unit is.
    # The recorder cannot convert it, so it comes back as it was kept.
    powers = ids - {options.get(CONF_BATTERY_SOC), options.get(CONF_OUTDOOR)}
    meta = await get_instance(hass).async_add_executor_job(
        partial(get_metadata, hass, statistic_ids=powers)
    )
    in_watts = {
        name for name, (_, data) in meta.items() if not data.get("unit_of_measurement")
    }
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    found = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        end - timedelta(days=DAYS),
        end,
        ids,
        "hour",
        {"power": "kW", "temperature": "°C"},
        {"mean"},
    )
    means: Means = {
        str(name): {
            int(row["start"]): float(mean) / (1000 if name in in_watts else 1)
            for row in rows
            if (mean := row.get("mean")) is not None
        }
        for name, rows in found.items()
    }
    fill_nights(hass, means, options.get(CONF_SOLAR_POWER) or [])
    today = dt_util.now().date()
    by_day: dict[Any, list[HourRow]] = {}
    for row in build_rows(means, options, ev_ids, flex_ids):
        if row.ts in hub.ledger.rows:
            continue
        hub.ledger.rows[row.ts] = row
        if use_unknown(hub, means, row):
            hub.unclear_s[row.ts] = row.seconds
        when = dt_util.as_local(dt_util.utc_from_timestamp(row.ts))
        by_day.setdefault(when.date(), []).append(row)
    hub.ledger.rows = dict(sorted(hub.ledger.rows.items()))
    # Without a cost these hours would look free in this month's bill.
    new = {row.ts for rows in by_day.values() for row in rows}
    price_history(
        hub.ledger.rows.values(),
        new,
        hub.tariff,
        lambda ts: dt_util.as_local(dt_util.utc_from_timestamp(ts)),
    )
    learned = 0
    for day, rows in sorted(by_day.items()):
        if day < today and len(rows) >= 20:
            hub.learn_day(day, rows)
            learned += 1
    if by_day:
        _LOGGER.info("Learned from %s days of Home Assistant history", learned)
        hub.forget_bills()
        hub.replan()
        await hub.async_save()
    return learned
