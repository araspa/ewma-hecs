# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The plan as an SVG. One shared time axis, no external fonts or scripts."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from decimal import Decimal
from html import escape
from math import ceil, isfinite

from .core.planner import CHARGE, EXPORT, HOLD, PlanSlot

WIDTH = 800.0
LEFT, RIGHT = 52.0, 16.0
GUTTER = 72.0
PANEL = 96.0
GAP = 116.0
TOP = 40.0
LANE = 50.0
END = WIDTH - RIGHT

_STYLE = """
text{font:36px system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;fill:#30455c;
font-variant-numeric:tabular-nums}
.bg{fill:#fff}.title{font-weight:650;font-size:40px;fill:#122942}
.grid{stroke:#d8e1e9;stroke-width:1.4}.day{stroke:#79899c;stroke-width:2;stroke-dasharray:6 4}
.zero{stroke:#52677d;stroke-width:2}.track{stroke:#e8edf2;stroke-width:9}
.battery{stroke:#6940bc}.batteryf{fill:#6940bc}.low{fill:#6940bc;stroke:#fff;stroke-width:3}
.solar{stroke:#a85100}.solarf{fill:#ea9100}.house{stroke:#104c77;stroke-dasharray:12 6}
.price{fill:#08746c}.charge{fill:#08746c}.hold{fill:#506780}.export{fill:#ac5100}
.line{fill:none;stroke-width:5;stroke-linejoin:round}.soft{fill-opacity:.17}
@media (max-width:339px){text.lane {font-size:31px}}
@media (max-width:499px){text.amount {font-size:24px}}
@media (min-width:340px){text{font-size:32px}.title{font-size:36px}}
@media (min-width:415px){text{font-size:28px}.title{font-size:32px}}
@media (min-width:500px){text{font-size:24px}.title{font-size:28px}}
@media (min-width:600px){text{font-size:20px}.title{font-size:24px}.line{stroke-width:3}}
@media (min-width:710px){text{font-size:17px}.title{font-size:20px}}
@media (prefers-color-scheme:dark){
text{fill:#cddcec}.bg{fill:#111e2f}.title{fill:#f1f6fc}
.grid{stroke:#354558}.day{stroke:#8ca0b4}.zero{stroke:#a1b4c6}.track{stroke:#29394c}
.battery{stroke:#bba1ff}.batteryf{fill:#bba1ff}.low{fill:#bba1ff;stroke:#111e2f}
.solar{stroke:#ffbe53}.solarf{fill:#ffbe53}.house{stroke:#84d4ff}
.price{fill:#49cfc3}.charge{fill:#49cfc3}.hold{fill:#a8bed4}.export{fill:#ffbe53}}
"""

_ACTIONS = {
    CHARGE: ("Charge", "Charging from the grid"),
    HOLD: ("Hold", "Holding"),
    EXPORT: ("Sell", "Selling"),
}

type Scale = Callable[[float], float]


def _scale(low: float, high: float, top: float) -> Scale:
    span = (high - low) or 1.0
    return lambda value: top + PANEL - (value - low) / span * PANEL


def _text(
    x: float,
    y: float,
    text: str,
    anchor: str = "start",
    kind: str = "",
    *,
    label: str = "",
    amount: bool = False,
) -> str:
    style = f' class="{kind}"' if kind else ""
    if label:
        style += f' aria-label="{escape(label)}"'
    # Keep unusual tariffs (e.g. a very large negative price) in the gutter.
    if amount and len(text) > 5:
        style += ' class="amount"'
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{style}>'
        f"{escape(text)}</text>"
    )


def _steps(values: Sequence[float], edges: Sequence[float], y: Scale) -> str:
    """A path that holds each value for its whole slot."""
    return f"M{edges[0]:.1f},{y(values[0]):.1f}" + "".join(
        f"V{y(value):.1f}H{edge:.1f}"
        for value, edge in zip(values, edges[1:], strict=True)
    )


def _nice(value: float) -> float:
    """A round number at or above the value, for the top of an axis."""
    for step in (0.1, 0.2, 0.3, 0.4, 0.5, 0.8, 1, 2, 3, 4, 5, 6, 8, 10, 15, 20, 30, 50):
        if value <= step:
            return step
    return value


def _end(slot: PlanSlot) -> float:
    """Elapsed time stays correct when the clock changes."""
    return slot.start.timestamp() + slot.hours * 3600


def _rate(price: float) -> str:
    """Keep fractional cents visible without appending spurious digits."""
    price = round(price, 6) or 0.0  # What is left of a sum is not a price.
    if round(price, 2) == price:
        return f"{price:.2f}"
    if abs(price) >= 1000:
        return f"{price:.0f}"
    return f"{Decimal(f'{price:.4g}'):f}"  # Never 1e-05.


def _frame(top: float, title: str, low: str, high: str) -> str:
    frame = [_text(-GUTTER + 20, top - 46, title, kind="title")]
    for y, label in ((top, high), (top + PANEL, low)):
        frame.append(
            f'<line class="grid" x1="{LEFT:.0f}" x2="{END:.0f}" y1="{y:.1f}" y2="{y:.1f}"/>'
        )
        frame.append(_text(LEFT - 12, y + 10, label, "end", amount=True))
    return "".join(frame)


def _time_axis(
    slots: Sequence[PlanSlot], x: Scale, panels: list[float], label_y: float
) -> str:
    """Share the clock across all rows and keep a grid line even if a label won't fit."""
    out = [_text(LEFT, label_y, "Now", "middle")]
    previous = LEFT
    zone = slots[0].start.tzinfo
    # Every clock is a whole number of quarter hours from UTC. The slots are cut
    # at the half hours of UTC, so none may start on the hour of the clock here.
    first = ceil(slots[0].start.timestamp() / 900) * 900
    for ts in range(first, ceil(_end(slots[-1])), 900):
        when = datetime.fromtimestamp(ts, zone)
        # A clock can jump over midnight, or read it twice.
        midnight = when.date() != datetime.fromtimestamp(ts - 900, zone).date()
        if not midnight and (when.minute or when.hour % 6 or not when.hour):
            continue
        left = x(ts)
        kind = "day" if midnight else "grid"
        out.extend(
            f'<line class="{kind}" x1="{left:.1f}" x2="{left:.1f}" '
            f'y1="{top:.0f}" y2="{top + PANEL:.0f}"/>'
            for top in panels
        )
        label = f"{when:%a}" if midnight else f"{when:%H:%M}"
        if left - previous >= 90 and left < WIDTH - 44:
            out.append(_text(left, label_y, label, "middle"))
            previous = left
    return "".join(out)


def _battery(
    slots: Sequence[PlanSlot], edges: list[float], now: float | None, lanes: list[str]
) -> str:
    """Only the first segment can start with a measured level."""
    y = _scale(0, 100, TOP)
    points = list(zip(edges[1:], (s.soc for s in slots), strict=True))
    if now is not None:
        points.insert(0, (edges[0], now))
    line = "M" + " L".join(f"{edge:.1f},{y(soc):.1f}" for edge, soc in points)
    base = TOP + PANEL
    out = [
        f'<path class="batteryf soft" d="{line} V{base:.1f} H{points[0][0]:.1f}Z"/>',
        f'<path class="battery line" d="{line}"/>',
    ]
    for i, slot in enumerate(slots):
        if slot.action in lanes:
            mid = base + LANE * (lanes.index(slot.action) + 1)
            out.append(
                f'<rect class="{slot.action}" x="{edges[i]:.1f}" y="{mid - 8:.1f}" '
                f'height="16" width="{edges[i + 1] - edges[i]:.1f}"/>'
            )
    return "".join(out)


def _power(
    slots: Sequence[PlanSlot], edges: list[float], top: float, high: float
) -> str:
    """Total demand includes flexible loads. Each series is an interval average."""
    y = _scale(0, high, top)
    sun = _steps([s.pv / s.hours for s in slots], edges, y)
    house = _steps([(s.load + s.flex) / s.hours for s in slots], edges, y)
    return (
        f'<path class="solarf soft" d="{sun} V{top + PANEL:.1f} H{edges[0]:.1f}Z"/>'
        f'<path class="solar line" d="{sun}"/>'
        f'<path class="house line" d="{house}"/>'
    )


def _price(slots: Sequence[PlanSlot], edges: list[float], y: Scale) -> str:
    """Use the zero line for a zero tariff. A free interval has no bar."""
    out = []
    for i, slot in enumerate(slots):
        if slot.buy == 0:
            continue
        y0, y1 = sorted((y(slot.buy), y(0)))
        width = edges[i + 1] - edges[i]
        gap = min(1, width / 6)
        out.append(
            f'<rect class="price" x="{edges[i] + gap / 2:.2f}" y="{y0:.3f}" '
            f'width="{width - gap:.2f}" height="{y1 - y0:.4f}"/>'
        )
    return "".join(out)


def _runs(slots: Sequence[PlanSlot]) -> list[Sequence[PlanSlot]]:
    """Break at missing intervals. Reject unreliable timing or malformed data."""
    result = []
    first = 0
    for i, slot in enumerate(slots):
        if (
            slot.hours <= 0
            or slot.hours > 48
            or not all(
                isfinite(n)
                for n in (slot.hours, slot.soc, slot.buy, slot.pv, slot.load, slot.flex)
            )
        ):
            return []
        if i:
            gap = slot.start.timestamp() - _end(slots[i - 1])
            if gap < -0.001:
                return []
            if gap > 0.001:
                result.append(slots[first:i])
                first = i
    result.append(slots[first:])
    return result


def draw(
    slots: Sequence[PlanSlot],
    *,
    has_battery: bool,
    current_soc: float | None = None,
    currency: str = "",
) -> str:
    """A plan with battery actions, grid import rates and forecast power."""
    runs = _runs(slots) if len(slots) >= 2 else []
    if not runs:
        message = "The plan is not ready yet"
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 160" role="img" '
            f'aria-label="{message}"><style>{_STYLE}</style>'
            f'<rect class="bg" width="800" height="160"/>{_text(400, 90, message, "middle")}</svg>'
        )
    lanes = [a for a in _ACTIONS if any(s.action == a for s in slots)]
    price_top = TOP + PANEL + GAP + LANE * len(lanes) if has_battery else TOP
    power_top = price_top + PANEL + GAP
    bottom = power_top + PANEL
    height = bottom + 148
    begin = slots[0].start.timestamp()
    stop = _end(slots[-1])

    def x(ts: float) -> float:
        return LEFT + (ts - begin) / (stop - begin) * (END - LEFT)

    panel_tops = [price_top, power_top]
    if has_battery:
        panel_tops.insert(0, TOP)
    prices = [s.buy for s in slots]
    low = min(0.0, *prices)
    high = max(0.0, *prices)
    if low == high:
        high = 0.1
    y = _scale(low, high, price_top)
    max_kw = _nice(max(max(s.pv, s.load + s.flex) / s.hours for s in slots))
    low_slot = min(slots, key=lambda s: s.soc)
    when = datetime.fromtimestamp(_end(low_slot), low_slot.start.tzinfo)
    lowest = f"{low_slot.soc:.0f}% at {when:%a %H:%M}"
    summary = [
        f"Forecast from {slots[0].start:%a %H:%M} to {datetime.fromtimestamp(stop, slots[-1].start.tzinfo):%a %H:%M}."
    ]
    if has_battery:
        summary.append(f"Lowest planned battery level {lowest}.")
    summary.extend(
        (
            f"Grid import {_rate(min(prices))} to {_rate(max(prices))} {currency} per kWh.",
            "Solid line for solar. Dashed line for house, cars and loads.",
        )
    )
    if len(runs) > 1:
        summary.append("Gaps are missing intervals.")
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-GUTTER:.0f} -58 {WIDTH + GUTTER:.0f} '
        f'{height:.0f}" role="img" aria-label="Energy plan">',
        f"<title>Energy plan</title><desc>{escape(' '.join(summary))}</desc>",
        f"<style>{_STYLE}</style>",
        f'<rect class="bg" x="{-GUTTER:.0f}" y="-58" width="{WIDTH + GUTTER:.0f}" height="{height:.0f}"/>',
        _time_axis(slots, x, panel_tops, bottom + 62),
    ]
    if has_battery:
        out.append(_frame(TOP, "Battery", "0%", "100%"))
        out.append(_text(END, TOP - 46, f"Low {lowest}", "end"))
        for i, lane in enumerate(lanes, start=1):
            mid = TOP + PANEL + LANE * i
            short, label = _ACTIONS[lane]
            out.append(_text(LEFT - 12, mid + 10, short, "end", "lane", label=label))
            out.append(
                f'<line class="track" x1="{LEFT}" x2="{END}" y1="{mid}" y2="{mid}"/>'
            )
    out.append(_frame(price_top, "Price per kWh", _rate(low), _rate(high)))
    if currency and len(currency) <= 8:
        out.append(_text(END, price_top - 46, f"{currency}/kWh", "end"))
    out.append(_frame(power_top, "Sun and house (kW)", "0", f"{max_kw:g}"))
    for kind, left, words, full in (
        ("solar", 470, "Sun", "Sun"),
        ("house", 638, "Use", "House, cars and loads"),
    ):
        mid = power_top - 56
        out.append(f'<path class="line {kind}" d="M{left},{mid}h50"/>')
        out.append(_text(left + 62, power_top - 46, words, label=full))
    for i, run in enumerate(runs):
        edges = [x(s.start.timestamp()) for s in run] + [x(_end(run[-1]))]
        if has_battery:
            measured = (
                current_soc
                if i == 0 and current_soc is not None and 0 <= current_soc <= 100
                else None
            )
            out.append(_battery(run, edges, measured, lanes))
        out.append(_price(run, edges, y))
        out.append(_power(run, edges, power_top, max_kw))
    out.append(
        f'<line class="zero" x1="{LEFT}" x2="{END}" y1="{y(0):.3f}" y2="{y(0):.3f}"/>'
    )
    if has_battery:
        out.append(
            f'<circle class="low" cx="{x(_end(low_slot)):.1f}" cy="{_scale(0, 100, TOP)(low_slot.soc):.1f}" r="8"/>'
        )
    return "".join([*out, "</svg>"])
