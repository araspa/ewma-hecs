# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Money: what it cost, what it would have cost, and which plan is cheapest."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from math import ceil

from .allowance import Tier, Used
from .battery import BatterySpec
from .demand import DemandSpec
from .ewma import clamp
from .ledger import HourRow
from .planner import SELF_USE, Limits, Slot, plan_battery, step
from .tariff import Tariff

Clock = Callable[[int], datetime]  # UTC timestamp to local time

MIN_PRICED_KWH = 0.05  # less than this is too little to read a price from
PEAK_SLACK = 1.05  # an hour this far above the month's peak was not in that peak


def _later(when: datetime, minutes: int) -> datetime:
    """The local time after this much real time, also when the clocks change."""
    if when.tzinfo is None:
        return when + timedelta(minutes=minutes)
    later = when.astimezone(UTC) + timedelta(minutes=minutes)
    return later.astimezone(when.tzinfo)


def hour_rates(tariff: Tariff, when: datetime) -> tuple[float, float]:
    """Average buy and sell prices, weighted by the duration of each rate."""
    end = _later(when, 60)
    return tariff.import_over(when, end), tariff.export_over(when, end)


def row_rates(row: HourRow, tariff: Tariff, clock: Clock) -> tuple[float, float]:
    """The recorded prices of a live hour or an event, else what the plan says."""
    if row.price_in is not None and row.price_out is not None:
        return row.price_in, row.price_out
    return hour_rates(tariff, clock(row.ts))


def hour_tier(row: HourRow, tariff: Tariff, clock: Clock) -> Tier | None:
    """The daily limit that prices this saved hour, if one does."""
    if not tariff.limited:
        return None
    when = clock(row.ts)
    tier = tariff.tier(when, _later(when, 60))
    if tier is None:
        return None
    if row.price_in is not None and row.price_out is not None:
        # A special price that is forgotten by now, or a plan edited since.
        offered = []
        for *_, rate, window, key in tariff.segments(when, _later(when, 60)):
            offered.append(rate)
            if key is not None and window is not None:
                offered.append(tariff.after_rate(window))
        if not min(offered) - 0.001 <= row.price_in <= max(offered) + 0.001:
            return None
    elif row.grid_in >= MIN_PRICED_KWH:
        # A price the plan of now cannot give, so the plan was edited since.
        nominal = tariff.import_over(when, _later(when, 60))
        low, high = sorted((nominal, nominal + tier.extra * tier.share))
        if not low - 0.001 <= row.cost / row.grid_in <= high + 0.001:
            return None
    return tier


def price_history(
    rows: Iterable[HourRow], new: Collection[int], tariff: Tariff, clock: Clock
) -> None:
    """Give the hours in `new`, read from history, their money.

    The daily limits are counted over all the hours in time order, so that an
    hour measured by HECS itself leaves less of the limit for the others.
    """
    used = Used()
    for row in sorted(rows, key=lambda r: r.ts):
        when = clock(row.ts)
        tier = tariff.tier(when, _later(when, 60)) if tariff.limited else None
        extra = used.charge(tier, row.grid_in)
        if row.ts in new:
            buy, sell = hour_rates(tariff, when)
            row.cost = row.grid_in * buy + extra
            row.credit = row.grid_out * sell


def planned_rates(
    row: HourRow, tariff: Tariff, clock: Clock
) -> tuple[float, float, Tier | None]:
    """Buy and sell price of a saved hour, and its daily limit.

    With a limit the buy price is that of the first kWh, so the limit can be
    counted again for whatever is bought instead.
    """
    buy, sell = row_rates(row, tariff, clock)
    tier = hour_tier(row, tariff, clock)
    if tier is not None:
        buy = hour_rates(tariff, clock(row.ts))[0]
    return buy, sell, tier


def rates_in_force(
    rows: Sequence[HourRow], tariff: Tariff, clock: Clock
) -> list[tuple[float, float, bool]]:
    """(buy, sell, buy price edited since) of each hour, as it was at the time.

    An hour on a fixed plan does not keep its price, only what was paid. When that
    does not fit the plan as it reads now, the plan was edited since. The hour then
    keeps the price that was paid. An hour that bought or sold nothing takes it from
    the nearest hour that the plan of now prices the same.
    """
    now = [row_rates(row, tariff, clock) for row in rows]
    buys = [buy for buy, _ in now]
    sells = [sell for _, sell in now]
    bought = [(row.cost, row.grid_in) for row in rows]
    sold = [(row.credit, row.grid_out) for row in rows]
    limited = {i for i, row in enumerate(rows) if hour_tier(row, tariff, clock)}
    old_buys = _as_paid(rows, buys, bought, tariff.import_rate, clock, limited)
    for index in limited:  # what such an hour paid depends on the day before it
        row = rows[index]
        if row.grid_in >= MIN_PRICED_KWH and row.price_in is None:
            old_buys[index] = buys[index] = row.cost / row.grid_in
    old_sells = _as_paid(rows, sells, sold, tariff.export_price, clock)
    return [
        (old, sell, old != buy)
        for old, sell, buy in zip(old_buys, old_sells, buys, strict=True)
    ]


def _edited(
    money: float, kwh: float, rate_at: Callable[[datetime], float], when: datetime
) -> bool:
    """Whether the plan of now cannot have given this hour's bill."""
    rate = money / kwh
    slack = 1e-4 * (1 + abs(rate)) / kwh  # saved hours are rounded
    if abs(rate - rate_at(when)) <= slack:
        return False
    # With a price step inside the hour, any price between the two fits.
    inside = _inside(rate_at, when)
    return not min(inside) - slack <= rate <= max(inside) + slack


def _inside(rate_at: Callable[[datetime], float], when: datetime) -> list[float]:
    """The prices of the plan inside the hour from `when`."""
    return [rate_at(_later(when, m)) for m in (0, 15, 30, 45, 59)]


def _as_paid(
    rows: Sequence[HourRow],
    now: list[float],
    paid: list[tuple[float, float]],
    rate_at: Callable[[datetime], float],
    clock: Clock,
    skip: Collection[int] = (),
) -> list[float]:
    """One direction of `rates_in_force`, from the (money, kWh) of each hour."""
    found = list(now)
    seen: dict[float, list[tuple[int, float]]] = {}
    unseen = []
    for index, (row, (money, kwh)) in enumerate(zip(rows, paid, strict=True)):
        if index in skip or (row.price_in is not None and row.price_out is not None):
            continue  # the hour kept its own price
        if kwh < MIN_PRICED_KWH:
            unseen.append(index)
            continue
        if _edited(money, kwh, rate_at, clock(row.ts)):
            found[index] = money / kwh
        seen.setdefault(round(now[index], 6), []).append((row.ts, found[index]))
    if found == now:
        return now
    for known in seen.values():
        known.sort()
    for index in unseen:
        ts = rows[index].ts
        known = seen.get(round(now[index], 6), [])
        at = bisect_left(known, (ts,))
        near = known[max(at - 1, 0) : at + 1]
        if near:
            found[index] = min(near, key=lambda hour: abs(hour[0] - ts))[1]
    return found


def rows_since(
    rows: Sequence[HourRow], start: float, now: float, tariff: Tariff, clock: Clock
) -> list[HourRow]:
    """The hours from `start` on, such as a local midnight.

    Rows are UTC hours. In Adelaide or Mumbai midnight falls inside one. That row is
    cut: it counts for its time after midnight, as if its power had been even.

    A row does not say when its readings were. With some missing, only the time that
    must have been after midnight counts, and without such time the row is left out.
    """
    return [
        row if row.ts >= start else _cut(row, start, now, tariff, clock)
        for row in rows
        if row.ts >= start or _surely_after(row, start, now) > 0
    ]


def _surely_after(row: HourRow, start: float, now: float) -> float:
    """Seconds of this hour that were measured after `start`, at the least."""
    end = min(row.ts + 3600, now)
    return min(row.seconds, end - row.ts) - (start - row.ts)


def _cut(
    row: HourRow, start: float, now: float, tariff: Tariff, clock: Clock
) -> HourRow:
    """The part of an hour after `start`. The hour may still run."""
    end = min(row.ts + 3600, now)
    share = _surely_after(row, start, now) / row.seconds
    begin, stop = clock(int(start)), clock(int(end))
    limited = hour_tier(row, tariff, clock) is not None

    def money(
        paid: float, kwh: float, rate_at: Callable[[datetime], float], price: float
    ) -> float:
        # The price can change at midnight. The plan of now only knows the new one
        # when it could have given this hour's bill.
        if (
            row.price_in is None
            and not (limited and rate_at == tariff.import_rate)
            and kwh >= MIN_PRICED_KWH
            and not _edited(paid, kwh, rate_at, clock(row.ts))
        ):
            return kwh * share * price
        return paid * share

    bought = tariff.import_over(begin, stop)
    sold = tariff.export_over(begin, stop)
    return replace(
        row,
        ts=int(start),
        pv=row.pv * share,
        load=row.load * share,
        ev=row.ev * share,
        flex=row.flex * share,
        grid_in=row.grid_in * share,
        grid_out=row.grid_out * share,
        batt_in=row.batt_in * share,
        batt_out=row.batt_out * share,
        cost=money(row.cost, row.grid_in, tariff.import_rate, bought),
        credit=money(row.credit, row.grid_out, tariff.export_price, sold),
        seconds=row.seconds * share,
        throttled_s=row.throttled_s * share,
        unusual_s=row.unusual_s * share,
    )


@dataclass(frozen=True)
class Bill:
    """Cost of a period. Positive means you pay."""

    actual: float
    no_battery: float
    no_solar: float
    supply: float
    days: int  # with at least one measured hour
    missing_hours: float = 0.0  # not measured

    @property
    def saved_battery(self) -> float:
        """What the battery saved."""
        return self.no_battery - self.actual

    @property
    def saved_total(self) -> float:
        """What solar and battery saved together."""
        return self.no_solar - self.actual


def bill(
    rows: Sequence[HourRow],
    tariff: Tariff,
    clock: Clock,
    period: tuple[float, float] | None = None,
    known_from: float | None = None,
) -> Bill:
    """Compare the real cost with the same house without its battery or solar.

    `period` is the start and end of the time that the bill is about. Without it,
    the bill is about the first hour up to the last.

    `known_from` is the first hour that HECS ever measured. The days of the period
    from then on have their supply charge, also those without readings. The day that
    is still running has it from its first reading on.
    """
    actual = no_battery = no_solar = 0.0
    days = set()
    rates = rates_in_force(rows, tariff, clock)
    # Each house that did not happen uses its own daily limits.
    bare, plain = Used(), Used()
    moved: set[date] = set()  # days on which the battery has moved
    for row, (kept, sell, _) in zip(rows, rates, strict=True):
        buy = kept
        day = clock(row.ts).date()
        days.add(day)
        paid = row.cost - row.credit
        actual += paid
        if row.batt_in or row.batt_out:
            moved.add(day)
        if tier := hour_tier(row, tariff, clock):
            buy, _ = hour_rates(tariff, clock(row.ts))
            bought = row.grid_in
            if row.batt_in or row.batt_out:
                from_grid = min(row.batt_in, row.grid_in)
                to_grid = min(row.batt_out, row.grid_out)
                bought += row.batt_out - to_grid - from_grid
                sold = row.grid_out - to_grid + row.batt_in - from_grid
                instead = bought * buy - sold * sell + bare.charge(tier, bought)
            else:
                extra = bare.charge(tier, bought)
                # The same house until the battery moved, so the same bill.
                instead = bought * buy - row.grid_out * sell + extra
                if day not in moved:
                    instead = paid
            no_battery += instead
            no_solar += row.load * buy + plain.charge(tier, row.load)
            continue
        if row.batt_in or row.batt_out:
            paid = _without_battery(row, buy, sell, tariff, clock)
        no_battery += paid
        no_solar += _without_solar(row, buy, tariff, clock)
    # A day without readings still has its supply charge. Its energy is not known,
    # so the hours without readings are counted, not guessed.
    elapsed = 0
    if days:
        first, last = min(days), max(days)
        if period is not None and known_from is not None:
            first = min(first, clock(int(max(period[0], known_from))).date())
            last = max(last, clock(int(period[1])).date() - timedelta(days=1))
        elapsed = (last - first).days + 1
    supply = tariff.supply_per_day * elapsed
    return Bill(
        actual + supply,
        no_battery + supply,
        no_solar + supply,
        supply,
        len(days),
        _missing_hours(rows, period),
    )


def _without_battery(
    row: HourRow, buy: float, sell: float, tariff: Tariff, clock: Clock
) -> float:
    """What the hour would have cost with the same house, sun and no battery."""
    # Start from what the meter saw: an hour can both sell and buy. Charging
    # took from the grid first, else from sun that would have been sold.
    # Discharge was sold first, else it replaced buying.
    from_grid = min(row.batt_in, row.grid_in)
    to_grid = min(row.batt_out, row.grid_out)
    from_sun, to_house = row.batt_in - from_grid, row.batt_out - to_grid
    cost = (row.grid_in - from_grid + to_house) * buy
    cost -= (row.grid_out - to_grid + from_sun) * sell
    paid = row.cost - row.credit
    if abs(paid - (row.grid_in * buy - row.grid_out * sell)) < 2e-4:
        return cost  # one price all hour; saved hours are rounded
    # The price changed inside the hour, and the row does not say which kWh was at
    # which price. The battery changed the bill by its own energy at most.
    low, high = _price_range(row, buy, row.cost, row.grid_in, tariff.import_rate, clock)
    worst, best = _price_range(
        row, sell, row.credit, row.grid_out, tariff.export_price, clock
    )
    least = to_house * low - from_grid * high + to_grid * worst - from_sun * best
    most = to_house * high - from_grid * low + to_grid * best - from_sun * worst
    return clamp(cost, paid + least, paid + most)


def _without_solar(row: HourRow, buy: float, tariff: Tariff, clock: Clock) -> float:
    """What the hour would have cost with the same house, no sun and no battery."""
    cost = row.load * buy
    if abs(row.cost - row.grid_in * buy) < 2e-4:
        return cost  # one price all hour; saved hours are rounded
    # The price changed inside the hour. What came from the grid cost what was paid.
    # Only the energy that sun and battery gave the house would have come on top, and
    # what the grid put in the battery would not have been bought.
    from_grid = min(row.batt_in, row.grid_in)
    own = row.load - (row.grid_in - from_grid)
    low, high = _price_range(row, buy, row.cost, row.grid_in, tariff.import_rate, clock)
    least = min(own * low, own * high) - from_grid * high
    most = max(own * low, own * high) - from_grid * low
    return clamp(cost, row.cost + least, row.cost + most)


def _price_range(
    row: HourRow,
    price: float,
    money: float,
    kwh: float,
    rate_at: Callable[[datetime], float],
    clock: Clock,
) -> tuple[float, float]:
    """Lowest and highest price inside the hour, with `price` as its average.

    Of a live hour only the average is saved. The range is then a wide guess around
    it, wider when the meter paid something else than the average.
    """
    if row.price_in is not None and row.price_out is not None:
        paid = money / kwh if kwh >= MIN_PRICED_KWH else price
        reach = abs(price) + 2 * abs(paid - price)
        return price - reach, price + reach
    inside = _inside(rate_at, clock(row.ts))
    return min(price, *inside), max(price, *inside)


def _missing_hours(
    rows: Sequence[HourRow], period: tuple[float, float] | None
) -> float:
    """Hours without readings in the period, or else from the first row up to the last.

    That last row may be open.
    """
    if period is not None:
        measured = sum(min(row.seconds, 3600.0) for row in rows)
        return max(period[1] - period[0] - measured, 0.0) / 3600
    if not rows:
        return 0.0
    first, last = min(row.ts for row in rows), max(row.ts for row in rows)
    measured = sum(min(row.seconds, 3600.0) for row in rows if row.ts < last)
    return max(last - first - measured, 0.0) / 3600


def _cheapest_fill(
    tariff: Tariff, midnight: datetime, kwh: float, seen: Sequence[float]
) -> float:
    """The least that `kwh` could have cost on one day, keeping to its limits."""
    end = datetime.combine(
        midnight.date() + timedelta(days=1), datetime.min.time(), midnight.tzinfo
    )
    offers: dict[str, tuple[float, float]] = {}  # price, kWh a day
    open_rates = []  # prices without a limit
    for _, _, rate, window, key in tariff.segments(midnight, end):
        if key is None or window is None:
            open_rates.append(rate)
            continue
        offers[key] = (rate, window.limit or 0.0)
        open_rates.append(tariff.after_rate(window))
    floor = min([*open_rates, *seen])  # `seen`: prices that are gone by now
    money = 0.0
    for rate, limit in sorted(offers.values()):
        if rate >= floor:
            break
        take = min(limit, kwh)
        money += take * rate
        kwh -= take
    return money + kwh * floor


def cost_gap(rows: Sequence[HourRow], tariff: Tariff, clock: Clock) -> float:
    """What was paid above the cheapest price on offer that day.

    Zero means every bought kWh was bought at the day's lowest rate.
    """
    by_day: dict[date, list[HourRow]] = {}
    for row in rows:
        by_day.setdefault(clock(row.ts).date(), []).append(row)
    old: dict[date, list[float]] = {}
    edited = set()  # days whose prices the plan of now does not know
    if any(
        row.price_in is None
        and row.grid_in >= MIN_PRICED_KWH
        and not hour_tier(row, tariff, clock)
        and _edited(row.cost, row.grid_in, tariff.import_rate, clock(row.ts))
        for row in rows
    ):
        rates = rates_in_force(rows, tariff, clock)
        for row, (buy, _, changed) in zip(rows, rates, strict=True):
            day = clock(row.ts).date()
            old.setdefault(day, []).append(buy)
            if changed:
                edited.add(day)
    gap = 0.0
    for day, day_rows in by_day.items():
        midnight = clock(day_rows[0].ts).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        known = [r.price_in for r in day_rows if r.price_in is not None]
        if day in edited:
            known = old[day]
        elif not (tariff.live and known):  # live prices are only in the history
            # A day has 23 to 25 hours, and the clock can skip some of its times.
            times = (_later(midnight, 30 * i) for i in range(50))
            known += [tariff.import_rate(t) for t in times if t.date() == day]
        paid = sum(r.cost for r in day_rows)
        bought = sum(r.grid_in for r in day_rows)
        if tariff.limited and day not in edited:
            seen = [
                r.price_in
                for r in day_rows
                if r.price_in is not None and not hour_tier(r, tariff, clock)
            ]
            gap += paid - _cheapest_fill(tariff, midnight, bought, seen)
            continue
        gap += paid - min(known) * bought
    return max(gap, 0.0)


def supply_days(rows: Sequence[HourRow], clock: Clock) -> int:
    """How many daily supply charges these hours carry.

    The last 30 days touch 31 dates unless they start at midnight, but they still
    carry 30 charges. Days without any hours carry none.
    """
    if not rows:
        return 0
    stamps = [row.ts for row in rows]
    span = ceil((max(stamps) - min(stamps) + 3600) / 86400)
    days = {clock(ts).date() for ts in stamps}
    lost = (max(days) - min(days)).days + 1 - len(days)
    return min(span - lost, len(days))


def demand_charge(
    rows: Sequence[HourRow],
    spec: DemandSpec,
    peaks: Mapping[str, float | None],
    clock: Clock,
) -> float | None:
    """The demand charge of the days that carry a supply charge in these hours.

    `peaks` holds the highest half hour in kW of each month measured, by "2026-06".
    The answer is None when the peak of a month is not known: nobody measured that
    month, its window has not been on yet, or an hour in the window was higher than
    the peak, so the peak itself was missed.
    """
    highest: dict[str, float] = {}  # average kW of the highest hour in the window
    for row in rows[:-1]:  # the last hour may hold a half hour that still runs
        start = clock(row.ts)
        if spec.on(start) and spec.on(start + timedelta(minutes=59)):
            month = f"{start:%Y-%m}"
            highest[month] = max(highest.get(month, 0.0), row.grid_in)
    days = sorted({clock(row.ts).date() for row in rows}, reverse=True)
    total = 0.0
    for day in days[: supply_days(rows, clock)]:
        month = f"{day:%Y-%m}"
        peak, hour = peaks.get(month), highest.get(month)
        if peak is None or (hour is None and peak <= 0):
            return None
        if hour is not None and hour > PEAK_SLACK * peak + MIN_PRICED_KWH:
            return None
        total += spec.rate * peak
    return total


def _names(plans: Sequence[Tariff], own: Tariff | None) -> list[str]:
    """One name for each plan: "Name (2)" when another plan already has the name.

    Costs are told apart by name. The house's own plan always keeps its name.
    """
    taken = {plan.name for plan in plans}
    seen = {plan.name for plan in plans if plan is own}
    names = []
    for plan in plans:
        name = plan.name
        if plan is not own:
            number = 2
            while name in seen or (number > 2 and name in taken):
                name = f"{plan.name} ({number})"
                number += 1
            seen.add(name)
        names.append(name)
    return names


def compare_plans(
    rows: Sequence[HourRow],
    plans: Sequence[Tariff],
    clock: Clock,
    own: Tariff | None = None,
    special: Collection[int] = (),
    demand: float | None = 0.0,
) -> list[tuple[str, float | None]]:
    """Cost of the same measured grid use on each plan, cheapest first.

    Habits and battery timing are kept as they were, so this slightly undersells a
    plan the battery would be run differently for.

    A plan with live prices can only be priced when it is the house's `own` plan,
    from the prices that were recorded. For any other the cost is None.

    `special` holds the start of each hour with a special price on a fixed `own`
    plan, such as a free session. There the own plan costs what was paid.

    `demand` is the demand charge of the `own` plan for these hours. When it is
    None, the plan has one that is not known, and so its cost is None too.
    """
    results: list[tuple[str, float | None]] = []
    days = supply_days(rows, clock)
    for tariff, name in zip(plans, _names(plans, own), strict=True):
        extra = demand if tariff is own else 0.0
        if extra is None:
            results.append((name, None))
            continue
        if tariff.live and (
            tariff is not own or not rows or any(r.price_in is None for r in rows)
        ):
            results.append((name, None))
            continue
        total = 0.0
        used = Used()  # this plan's own daily limits, in time order
        for row in sorted(rows, key=lambda r: r.ts) if tariff.limited else rows:
            if tariff.live or (tariff is own and row.ts in special):
                total += row.cost - row.credit
                continue
            buy, sell = hour_rates(tariff, clock(row.ts))
            total += row.grid_in * buy - row.grid_out * sell
            if tariff.limited:
                when = clock(row.ts)
                tier = tariff.tier(when, _later(when, 60))
                total += used.charge(tier, row.grid_in)
        results.append((name, total + tariff.supply_per_day * days + extra))
    return sorted(results, key=lambda item: (item[1] is None, item[1] or 0.0))


def retimed_costs(
    rows: Sequence[HourRow],
    plans: Sequence[Tariff],
    spec: BatterySpec,
    limits: Limits,
    clock: Clock,
    own: Tariff | None = None,
    special: Collection[int] = (),
    *,
    demand: bool = False,
    sales_stop: bool = False,
    stopped: Callable[[], bool] = lambda: False,
) -> dict[str, float | None]:
    """Each plan's cost with the battery run for that plan, at best.

    The same sun and the same house use, with the battery planned in hindsight for
    the plan's own prices. A plan that times the battery differently gets its due
    here; a real year lands between this and the cost as the battery was run. As
    in `compare_plans`, a plan with live prices is only priced when it is `own`, and
    `own` keeps its price in the `special` hours.

    With a `demand` charge the best case of `own` is None. Other battery hours give
    another highest half hour, and hourly figures cannot tell how high.

    `sales_stop` is as in `what_if`.

    Once `stopped` says yes the work ends, and the answer holds no plan at all.
    """
    days = supply_days(rows, clock)
    found: dict[str, float | None] = {}
    for tariff, name in zip(plans, _names(plans, own), strict=True):
        if (
            not rows
            or (demand and tariff is own)
            or (
                tariff.live
                and (tariff is not own or any(r.price_in is None for r in rows))
            )
        ):
            found[name] = None
            continue
        kept = special if tariff is own else ()
        try:
            _, best = what_if(
                rows,
                tariff,
                spec,
                limits,
                clock,
                special=kept,
                sales_stop=sales_stop,
                stopped=stopped,
            )
        except StoppedError:
            return {}
        found[name] = best + tariff.supply_per_day * days
    return found


class StoppedError(Exception):
    """HECS is stopping, so nobody waits for this answer any more."""


def what_if(
    rows: Sequence[HourRow],
    tariff: Tariff,
    spec: BatterySpec,
    limits: Limits,
    clock: Clock,
    *,
    solar_scale: float = 1.0,
    special: Collection[int] = (),
    sales_stop: bool = False,
    stopped: Callable[[], bool] = lambda: False,
) -> tuple[float, float]:
    """Replay history with a different battery or more solar.

    Returns (cost of simple self-use, cost with perfect foresight). The real result
    lands between the two, which is why both are reported.

    Each run of unbroken hours starts with the battery as it really was, and the
    energy it ends with is valued against what the real battery ended with. So the
    cost as run and the best case are on the same footing, and a battery that
    started the day full is not made to buy that charge again.

    The hours in `special` had a special price on a fixed plan, and keep it.

    `sales_stop` says that HECS stops the selling while it costs money. A selling
    price below zero then counts as 0, as it does in the plan.

    `stopped` is asked before each day. A yes ends the work with StoppedError.
    """
    slots = []
    usual = []  # prices to buy at, without the special ones
    for row in rows:
        when = clock(row.ts)
        kept = row.ts in special
        rates = row_rates(row, tariff, clock) if tariff.live or kept else None
        buy, sell = rates or hour_rates(tariff, when)
        tier = None
        if not kept and tariff.limited:
            buy = hour_rates(tariff, when)[0]
            tier = tariff.tier(when, _later(when, 60))
        lossy = sales_stop and sell < 0
        sun = row.pv * solar_scale
        slots.append(
            Slot(when, 1.0, sun, row.load, buy, sell, stopped=lossy, tier=tier)
        )
        if not kept:
            usual.append(buy)
    if not slots:
        return 0.0, 0.0
    floor = spec.capacity * max(limits.reserve_soc, spec.min_soc) / 100
    # Energy in the battery is valued at the cheapest price, at the start and the end.
    # One free hour in a month does not make it worth nothing.
    refund = spec.one_way * min(usual or [s.buy for s in slots])
    simple = smart = 0.0
    plain, planned = Used(), Used()  # each way of running uses its own limits
    first = 0
    for run in _runs(rows):
        part = slots[first : first + len(run)]
        first += len(run)
        start = _energy_before(run[0], spec)
        start = floor if start is None else start
        # Where the real battery ended; unknown, where this run began.
        end = run[-1].soc
        mark = start if end is None else spec.capacity * clamp(end, 0.0, 100.0) / 100
        energy = start
        for slot in part:
            energy, grid_in, grid_out, _, _ = step(
                slot, 0.0, energy, SELF_USE, 0.0, spec, limits
            )
            simple += grid_in * slot.buy - grid_out * slot.earns
            simple += plain.charge(slot.tier, grid_in)
        simple -= (energy - mark) * refund
        if spec.capacity <= 0:
            continue
        soc = 100 * start / spec.capacity
        for index in range(0, len(part), 24):
            if stopped():
                raise StoppedError
            ahead = [
                replace(s, tier=planned.slot_left(s.tier)) if s.tier else s
                for s in part[index : index + 36]
            ]
            plan = plan_battery(ahead, soc, spec, limits)
            day = plan.slots[:24]
            for slot, made in zip(part[index : index + 24], day, strict=True):
                smart += made.grid_in * made.buy - made.grid_out * slot.earns
                planned.charge(slot.tier, made.grid_in)
            soc = day[-1].soc
        smart -= (soc / 100 * spec.capacity - mark) * refund
    if spec.capacity <= 0:
        return simple, simple
    return simple, min(smart, simple)


def _runs(rows: Sequence[HourRow]) -> list[list[HourRow]]:
    """The rows cut where an hour is missing, so no battery is carried over a gap."""
    runs: list[list[HourRow]] = []
    for row in rows:
        if runs and row.ts - runs[-1][-1].ts == 3600:
            runs[-1].append(row)
        else:
            runs.append([row])
    return runs


def _energy_before(row: HourRow, spec: BatterySpec) -> float | None:
    """KWh in the battery as this hour began, from the level at its end."""
    if row.soc is None or spec.capacity <= 0:
        return None
    eff = spec.one_way
    energy = spec.capacity * row.soc / 100 - row.batt_in * eff + row.batt_out / eff
    return clamp(energy, 0.0, spec.capacity * spec.max_soc / 100)
