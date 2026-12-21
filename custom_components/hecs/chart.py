# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Draws the plan as an SVG. No libraries, no scripts inside."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from html import escape

from .core.planner import CHARGE, EXPORT, HOLD, PlanSlot

WIDTH = 800.0
LEFT, RIGHT = 52.0, 16.0
# Extra viewBox space for signed prices and larger labels. The data
# coordinates remain independent of the font used by the viewer.
GUTTER = 72.0
PANEL = 96.0
GAP = 52.0
TOP = 40.0

_STYLE = """
text{font:24px system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;fill:#555}
.bg{fill:#fff}.title{font-weight:600;font-size:25px;fill:#191919}
@media (min-width:520px){
text{font-size:18px}.title{font-size:20px}}
@media (min-width:700px){
text{font-size:14px}.title{font-size:16px}}
.grid{stroke:#e6e6e6;stroke-width:1}.day{stroke:#b5b5b5;stroke-width:1}
.battery{stroke:#008a17}.batteryf{fill:#008a17}.solar{stroke:#f2a600}
.solarf{fill:#f2a600}.house{stroke:#257de0}.housef{fill:#257de0}.price{fill:#6a4ce2}
.charge{fill:#257de0}.hold{fill:#9a9a9a}.export{fill:#f47230}
.line{fill:none;stroke-width:2;stroke-linejoin:round}.soft{fill-opacity:.16}
@media (prefers-color-scheme:dark){
text{fill:#9c9c9c}.bg{fill:#191919}.title{fill:#efefef}
.grid{stroke:#333}.day{stroke:#5c5c5c}
.battery{stroke:#0aac23}.batteryf{fill:#0aac23}.solar{stroke:#d28e05}
.solarf{fill:#d28e05}.house{stroke:#338ced}.housef{fill:#338ced}.price{fill:#9887ef}
.charge{fill:#338ced}.hold{fill:#7d7d7d}.export{fill:#e76624}}
"""

_WORDS = {CHARGE: "Charging from the grid", HOLD: "Holding", EXPORT: "Selling"}

type Scale = Callable[[float], float]


def _scale(low: float, high: float, top: float) -> Scale:
    span = (high - low) or 1.0
    return lambda value: top + PANEL - (value - low) / span * PANEL


def _text(x: float, y: float, text: str, anchor: str = "start", kind: str = "") -> str:
    style = f' class="{kind}"' if kind else ""
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}"{style}>'
        f"{escape(text)}</text>"
    )


def _steps(values: Sequence[float], edges: Sequence[float], y: Scale) -> str:
    """A path that holds each value for its whole slot."""
    path = f"M{edges[0]:.1f},{y(values[0]):.1f}"
    for index, value in enumerate(values):
        path += f"V{y(value):.1f}H{edges[index + 1]:.1f}"
    return path


def _nice(value: float) -> float:
    """A round number at or above the value, for the top of an axis."""
    for step in (0.1, 0.2, 0.3, 0.4, 0.5, 0.8, 1, 2, 3, 4, 5, 6, 8, 10, 15, 20, 30, 50):
        if value <= step:
            return step
    return value


def _legend(entries: Sequence[tuple[str, str]], y: float) -> str:
    """Let the renderer measure the swatches and labels in the actual font."""
    if not entries:
        return ""
    labels = "&#8195;".join(
        f'<tspan class="{kind}">&#9632;</tspan> {escape(words)}'
        for kind, words in entries
    )
    return (
        f'<text x="{WIDTH - RIGHT:.1f}" y="{y:.1f}" text-anchor="end">{labels}</text>'
    )


def draw(
    slots: Sequence[PlanSlot],
    *,
    has_battery: bool,
    current_soc: float | None = None,
    currency: str = "",
) -> str:
    """Battery, price, and sun against house use, one under the other."""
    panels = 3 if has_battery else 2
    height = TOP + panels * PANEL + (panels - 1) * GAP + 52
    width = WIDTH + GUTTER
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-GUTTER:.0f} 0 {width:.0f} '
        f'{height:.0f}" role="img" aria-label="Energy plan">',
        f"<style>{_STYLE}</style>",
        f'<rect class="bg" x="{-GUTTER:.0f}" width="{width:.0f}" height="{height:.0f}" rx="12"/>',
    ]
    if len(slots) < 2:
        out.append(
            _text(
                (WIDTH - GUTTER) / 2, height / 2, "The plan is not ready yet", "middle"
            )
        )
        return "".join([*out, "</svg>"])

    begin = slots[0].start.timestamp()
    stop = slots[-1].start.timestamp() + slots[-1].hours * 3600
    span = stop - begin

    def x(ts: float) -> float:
        return LEFT + (ts - begin) / span * (WIDTH - LEFT - RIGHT)

    edges = [x(s.start.timestamp()) for s in slots] + [x(stop)]
    label_y = height - 14
    previous = LEFT + 58

    for slot, left in zip(slots, edges, strict=False):
        if slot.start.minute or slot.start.hour % 6:
            continue
        midnight = slot.start.hour == 0
        kind = "day" if midnight else "grid"
        # One piece for each panel, so that no line runs through the words between them.
        for panel in range(panels):
            above = TOP + panel * (PANEL + GAP)
            out.append(
                f'<line class="{kind}" x1="{left:.1f}" x2="{left:.1f}" '
                f'y1="{above:.0f}" y2="{above + PANEL:.0f}"/>'
            )
        # Keep all grid lines, even when the interval is too close to Now
        # or the preceding label for a readable tick on the narrow card.
        label = f"{slot.start:%a}" if midnight else f"{slot.start:%H:%M}"
        if left - 38 >= previous and left < WIDTH - 45:
            out.append(_text(left, label_y, label, "middle"))
            previous = left + 44
    out.append(_text(LEFT, label_y, "Now"))

    def frame(top: float, title: str, low: str, high: str) -> None:
        out.append(_text(LEFT, top - 10, title, kind="title"))
        for y_at, label in ((top, high), (top + PANEL, low)):
            out.append(
                f'<line class="grid" x1="{LEFT:.0f}" x2="{WIDTH - RIGHT:.0f}" '
                f'y1="{y_at:.0f}" y2="{y_at:.0f}"/>'
            )
            out.append(_text(LEFT - 8, y_at + 4, label, "end"))

    top = TOP
    if has_battery:
        frame(top, "Battery", "0%", "100%")
        y = _scale(0, 100, top)
        # Each planned SOC belongs at the end of its slot. If the meter is
        # missing, leave the first interval blank instead of inventing "Now".
        points = list(zip(edges[1:], (s.soc for s in slots), strict=True))
        if current_soc is not None:
            points.insert(0, (edges[0], current_soc))
        line = "M" + " L".join(f"{edge:.1f},{y(soc):.1f}" for edge, soc in points)
        base = top + PANEL
        out.append(
            f'<path class="batteryf soft" d="{line} V{base:.1f} H{points[0][0]:.1f}Z"/>'
        )
        out.append(f'<path class="battery line" d="{line}"/>')
        seen = []
        for index, slot in enumerate(slots):
            if slot.action not in _WORDS:
                continue
            if slot.action not in seen:
                seen.append(slot.action)
            out.append(
                f'<rect class="{slot.action}" x="{edges[index]:.1f}" '
                f'y="{base + 4:.1f}" height="6" '
                f'width="{max(edges[index + 1] - edges[index], 1):.1f}"/>'
            )
        out.append(_legend([(a, _WORDS[a]) for a in seen], top - 10))
        top += PANEL + GAP

    prices = [s.buy for s in slots]
    low, high = min(0.0, *prices), _nice(max(prices))
    frame(top, "Price per kWh", f"{low:.2f}", f"{high:.2f}")
    if currency:
        out.append(_text(WIDTH - RIGHT, top - 10, f"{currency}/kWh", "end"))
    y = _scale(low, high, top)
    for index, price in enumerate(prices):
        y0, y1 = sorted((y(price), y(0)))
        out.append(
            f'<rect class="price" x="{edges[index] + 0.5:.1f}" y="{y0:.1f}" '
            f'width="{max(edges[index + 1] - edges[index] - 1, 0.5):.1f}" '
            f'height="{max(y1 - y0, 1):.1f}"/>'
        )
    top += PANEL + GAP

    sun = [s.pv / s.hours for s in slots]
    house = [(s.load + s.flex) / s.hours for s in slots]
    high = _nice(max(*sun, *house, 0.1))
    frame(top, "Sun and house (kW)", "0", f"{high:g}")
    y = _scale(0, high, top)
    path = _steps(sun, edges, y)
    out.append(
        f'<path class="solarf soft" d="{path} V{top + PANEL:.1f} H{edges[0]:.1f}Z"/>'
    )
    out.append(f'<path class="solar line" d="{path}"/>')
    out.append(f'<path class="house line" d="{_steps(house, edges, y)}"/>')
    out.append(
        _legend([("solarf", "Sun"), ("housef", "House, cars and loads")], top - 10)
    )
    return "".join([*out, "</svg>"])
