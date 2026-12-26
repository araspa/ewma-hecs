# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Builds the tariff from the options, and reads live prices from other integrations."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import readings
from .const import (
    CONF_BASE_RATE,
    CONF_EXPORT_RATE,
    CONF_LIVE_EXPORT,
    CONF_LIVE_EXTRA,
    CONF_LIVE_IMPORT,
    CONF_PLAN_NAME,
    CONF_PLAN_TYPE,
    CONF_SUPPLY,
    CONF_WINDOWS,
    PLAN_LIVE,
)
from .core.allowance import MOST_LIMIT_KWH
from .core.tariff import Tariff, Window, parse_time

Table = list[tuple[datetime, datetime, float]]

START_KEYS = (
    "start",
    "start_time",
    "startsat",
    "starts_at",
    "valid_from",
    "from",
    "starttime",
    "datetime",
    "timestamp",
    "time",
    "hour",
)
END_KEYS = ("end", "end_time", "valid_to", "to", "till", "endtime", "ends_at")
PRICE_KEYS = (
    "value_inc_vat",
    "per_kwh",
    "price_per_kwh",
    "total",
    "value",
    "price",
    "electricity_price",
    "rate",
    "price_ct_per_kwh",
)
# Keys that carry their own unit. Their prices are in that unit, whatever the
# state of the sensor is measured in.
KEY_UNITS = {"price_ct_per_kwh": "ct/kWh"}
# Amber's prices end on the minute, and the next one starts one second later.
AMBER_HOLE = timedelta(seconds=2)


def _number(value: Any) -> float | None:
    """A saved number, or None when there is none that can be used."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if isfinite(value) else None


def _limit(item: Mapping[str, Any]) -> float | None:
    """The daily limit of a saved price period, or None for no limit."""
    value = _number(item.get("limit"))
    return value if value is not None and 0 < value <= MOST_LIMIT_KWH else None


def build_windows(items: Any, direction: str) -> list[Window]:
    """Windows for one direction ('import' or 'export') from the options."""
    return [
        Window(
            name=item["name"],
            rate=float(item["rate"]),
            start=parse_time(item["start"]),
            end=parse_time(item["end"]),
            days=item.get("days", "all"),
            months=frozenset(int(m) for m in item.get("months") or ()),
            limit=limit,
            after=_number(item.get("after")) if limit is not None else None,
        )
        for item in items or ()
        if item.get("direction", "import") == direction
        for limit in [_limit(item) if direction == "import" else None]
    ]


def build_tariff(
    options: Mapping[str, Any], is_holiday: Callable[[date], bool] | None = None
) -> Tariff:
    """The power plan described in the options."""
    return Tariff(
        name=options.get(CONF_PLAN_NAME) or "My plan",
        base_rate=float(options.get(CONF_BASE_RATE) or 0),
        windows=build_windows(options.get(CONF_WINDOWS), "import"),
        export_rate=float(options.get(CONF_EXPORT_RATE) or 0),
        export_windows=build_windows(options.get(CONF_WINDOWS), "export"),
        supply_per_day=float(options.get(CONF_SUPPLY) or 0),
        is_holiday=is_holiday or (lambda _: False),
        live=options.get(CONF_PLAN_TYPE) == PLAN_LIVE,
    )


def moment(value: Any) -> datetime | None:
    """A time from a sensor attribute or a service reply, in local time."""
    if isinstance(value, datetime):
        parsed: datetime | None = value
    elif isinstance(value, str):
        parsed = dt_util.parse_datetime(value)
    elif isinstance(value, int | float) and value > 1e9:
        parsed = datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    else:
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
    return parsed.astimezone(UTC)


def _pick(item: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    lowered = {str(k).lower(): v for k, v in item.items()}
    return next((lowered[k] for k in keys if lowered.get(k) is not None), None)


def _pick_price(item: Mapping[str, Any]) -> tuple[str | None, Any]:
    """The price in a record, and the key it was found under."""
    lowered = {str(k).lower(): v for k, v in item.items()}
    key = next((k for k in PRICE_KEYS if lowered.get(k) is not None), None)
    return key, lowered[key] if key else None


def parse_table(source: Any, scale: float = 1.0, extra: float = 0.0) -> Table:
    """Find every price list inside an attribute dictionary or service response.

    Integrations name things differently, so this looks for lists of records that
    have something like a start time and something like a price. `scale` is for
    prices in the sensor's own unit. A key that names its unit uses that unit.
    """
    found: dict[datetime, tuple[datetime | None, float]] = {}

    def walk(node: Any, depth: int) -> None:
        if depth > 4:
            return
        if isinstance(node, Mapping):
            for value in node.values():
                walk(value, depth + 1)
            return
        if not isinstance(node, list | tuple) or len(node) < 2:
            return
        for item in node:
            if not isinstance(item, Mapping):
                return
            start = moment(_pick(item, START_KEYS))
            key, price = _pick_price(item)
            factor = unit_scale(KEY_UNITS[key]) if key in KEY_UNITS else scale
            if isinstance(price, str):
                try:
                    price = float(price)
                except ValueError:
                    price = None
            if start is None or isinstance(price, bool):
                continue
            if isinstance(price, int | float) and isfinite(price):
                found.setdefault(
                    start, (moment(_pick(item, END_KEYS)), price * factor + extra)
                )

    walk(source, 0)
    starts = sorted(found)
    table: Table = []
    for index, start in enumerate(starts):
        end, price = found[start]
        following = starts[index + 1] if index + 1 < len(starts) else None
        if end is None or end <= start:
            end = following or start + (
                start - starts[index - 1] if index else timedelta(hours=1)
            )
        if following and end > following:
            end = following
        table.append((start, min(end, start + timedelta(hours=4)), price))
    return table


def unit_scale(unit: str | None) -> float:
    """Multiplier that turns a price unit into whole currency per kWh."""
    if not unit:
        return 1.0
    name, _, per = unit.partition("/")
    small = name.strip().lower() in (
        "c",
        "ct",
        "cent",
        "cents",
        "p",
        "pence",
        "øre",
        "öre",
        "ore",
        "¢",
        "gr",
        "grosz",
        "groszy",
        "cts",
        "c€",
        "€c",
        "€ct",
        "eurocent",
        "eurocents",
        "snt",
    ) or name.strip() in ("GBp", "GBX")  # pence. GBP is pounds
    scale = 0.01 if small else 1.0
    return scale / 1000 if per.strip().lower() == "mwh" else scale


def live_table(hass: HomeAssistant, entity_id: str | None, extra: float = 0.0) -> Table:
    """Known prices from a live price entity, starting with the price right now."""
    if not entity_id or (state := hass.states.get(entity_id)) is None:
        return []
    scale = unit_scale(state.attributes.get("unit_of_measurement"))
    table = parse_table(dict(state.attributes), scale, extra)
    now = dt_util.utcnow()
    current = readings.number(hass, entity_id)
    if current is not None and not any(s <= now < e for s, e, _ in table):
        start, end = current_interval(state.attributes, now)
        later = [s for s, _, _ in table if s > now]
        end = min([end, *later])
        if is_amber(hass, entity_id):
            # The next price starts just after the minute on which this one ends.
            end = end.replace(second=0, microsecond=0)
        table.insert(0, (start, end, current * scale + extra))
    return table


def is_amber(hass: HomeAssistant, entity_id: str | None) -> bool:
    """Whether Home Assistant's own Amber integration made this entity."""
    entry = er.async_get(hass).async_get(entity_id) if entity_id else None
    return entry is not None and entry.platform == "amberelectric"


def amber_price_missing(
    hass: HomeAssistant,
    plan: Mapping[str, Any],
    tariff: Tariff,
    when: datetime,
    *,
    selling: bool = False,
) -> bool:
    """Whether an Amber home has only a typed price for this moment.

    Buying asks for the buying price. Selling asks for both, because what is sold
    has to be bought back. Always False for a home that does not use Amber.
    """
    if not tariff.live:
        return False
    if is_amber(hass, plan.get(CONF_LIVE_IMPORT)) and not tariff.is_known(when):
        return True
    return (
        selling
        and is_amber(hass, plan.get(CONF_LIVE_EXPORT))
        and not any(start <= when < end for start, end, _ in tariff.dynamic_export)
    )


def join_rows(table: Table) -> Table:
    """Start each price where the one before it ends, when only a second is missing.

    A longer hole is a price that nobody gave, so it stays unknown.
    """
    joined: Table = []
    for start, end, price in table:
        before = joined[-1][1] if joined else start
        near = before < start <= before + AMBER_HOLE
        joined.append((before if near else start, end, price))
    return joined


def current_interval(
    attributes: Mapping[str, Any], now: datetime
) -> tuple[datetime, datetime]:
    """When the price now started and ends.

    Amber gives five-minute prices with their own start and end. Without those, the
    price is taken to last the half hour.
    """
    start = moment(_pick(attributes, START_KEYS))
    end = moment(_pick(attributes, END_KEYS))
    if start is not None and end is not None and start <= now < end:
        return start, end
    start = now.replace(minute=now.minute // 30 * 30, second=0, microsecond=0)
    return start, start + timedelta(minutes=30)


def _with_fetched(table: Table, fetched: Table, lead: bool = False) -> Table:
    """The entity's own list, or the fetched one when the entity knows only now.

    A fetched list that leads wins wherever it has a price, and the entity's own
    rows fill the rest.
    """
    if not fetched or (len(table) >= 3 and not lead):
        return table
    own = [r for r in table if not any(s < r[1] and r[0] < e for s, e, _ in fetched)]
    return sorted(fetched + own)


def refresh_live(
    hass: HomeAssistant,
    tariff: Tariff,
    options: Mapping[str, Any],
    buying: Table | None,
    selling: Table | None = None,
    lead: tuple[bool, bool] = (False, False),
) -> None:
    """Load live prices into the tariff, with tables fetched by a PriceFeed.

    Buying prices stay while the entity is away. A `buying` of None says that they
    are too old for that.
    """
    extra = float(options.get(CONF_LIVE_EXTRA) or 0)
    table = _with_fetched(
        live_table(hass, options.get(CONF_LIVE_IMPORT), extra),
        [(start, end, price + extra) for start, end, price in buying or ()],
        lead[0],
    )
    if is_amber(hass, options.get(CONF_LIVE_IMPORT)):
        table = join_rows(table)
    if table or buying is None:
        tariff.dynamic_import = table
    sold = _with_fetched(
        live_table(hass, options.get(CONF_LIVE_EXPORT)), selling or [], lead[1]
    )
    if is_amber(hass, options.get(CONF_LIVE_EXPORT)):
        sold = join_rows(sold)
    tariff.dynamic_export = sold
