# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Draws the logo, the icons and the diagrams.

    python scripts/make_images.py

The SVG files need nothing. The PNG icons need Chrome or Chromium; set CHROME when it
is not found by itself. Pass a folder to also get a PNG of every diagram there, in light
and dark, to look at.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from html import escape
from math import exp, sin
from pathlib import Path

ROOT = Path(__file__).parent.parent
IMAGES = ROOT / "docs" / "images"
BRAND = ROOT / "custom_components" / "hecs" / "brand"

FONT = "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
# The same colours as the plan picture in chart.py.
LIGHT = {
    "bg": "#ffffff",
    "line": "#d9d9d9",
    "soft": "#f5f5f5",
    "ink": "#191919",
    "dim": "#5f5f5f",
    "green": "#008a17",
    "sun": "#f2a600",
    "blue": "#257de0",
    "violet": "#6a4ce2",
    "orange": "#f47230",
}
DARK = {
    "bg": "#191919",
    "line": "#454545",
    "soft": "#262626",
    "ink": "#efefef",
    "dim": "#b0b0b0",
    "green": "#0aac23",
    "sun": "#d28e05",
    "blue": "#338ced",
    "violet": "#9887ef",
    "orange": "#e76624",
}


def style(scheme: str = "auto") -> str:
    """Colour classes. Every diagram brings its own background, so any page works."""

    def rules(colours: dict[str, str]) -> str:
        return "".join(
            f".{k}{{fill:{v}}}.s-{k}{{stroke:{v}}}" for k, v in colours.items()
        )

    css = (
        f"text{{font-family:{FONT};font-size:15px}}.h{{font-size:17px;font-weight:600}}"
        ".t{font-size:22px;font-weight:600}.small{font-size:13px}"
        ".n{fill:none}.s-line,.arrow{stroke-width:1.5}.mid{text-anchor:middle}"
        ".end{text-anchor:end}"
    )
    css += rules(DARK if scheme == "dark" else LIGHT)
    if scheme == "auto":
        css += f"@media(prefers-color-scheme:dark){{{rules(DARK)}}}"
    return f"<style>{css}</style>"


def page(width: int, height: int, title: str, body: str, scheme: str) -> str:
    """One complete diagram."""
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        f'width="{width}" height="{height}" role="img" aria-label="{escape(title)}">'
        f"<title>{escape(title)}</title>{style(scheme)}"
        '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" '
        'markerHeight="8" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" '
        'class="dim"/></marker></defs>'
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="14" '
        f'class="bg s-line"/>{body}</svg>\n'
    )


def text(x: float, y: float, words: str, cls: str = "ink") -> str:
    """One line of text."""
    return f'<text x="{x:g}" y="{y:g}" class="{cls}">{escape(words)}</text>'


def box(x: int, y: int, w: int, h: int, colour: str, lines: list[str]) -> str:
    """A card with a coloured edge, a heading and some lines."""
    out = (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" class="soft s-line"/>'
        f'<rect x="{x}" y="{y + 10}" width="5" height="{h - 20}" rx="2" '
        f'class="{colour}"/>'
    )
    out += text(x + 20, y + 28, lines[0], "ink h")
    for i, line in enumerate(lines[1:]):
        out += text(x + 20, y + 52 + i * 21, line, "dim")
    return out


def arrow(path: str) -> str:
    """A line with an arrow head."""
    return f'<path d="{path}" class="n s-dim arrow" marker-end="url(#a)"/>'


def how_it_works(scheme: str = "auto") -> str:
    """What goes in, what happens, what comes out."""
    body = text(32, 46, "How it works", "ink t")
    for x, head in ((32, "It reads"), (364, "It thinks"), (696, "It acts")):
        body += text(x, 84, head, "dim h")
    left = [
        ("blue", ["Your meters", "Grid, solar, battery, house"]),
        ("violet", ["Your power plan", "Price now and later"]),
        ("sun", ["Sun and weather", "Several forecasts, compared"]),
        ("green", ["Your things", "Cars, pool, hot water, air-con"]),
    ]
    middle = [
        ("green", ["1. Learn your house", "What it uses, how fast it warms"]),
        ("sun", ["2. Look ahead 36 hours", "Use, sun and price per half hour"]),
        ("violet", ["3. Find the cheapest plan", "With room for a bad day"]),
        ("orange", ["4. Check it is safe", "Limits, reserve, fresh readings"]),
    ]
    right = [
        ("green", ["Battery", "Use, charge, hold or sell"]),
        ("blue", ["Cars", "Spare sun, cheap hours or now"]),
        ("sun", ["Pool, hot water, air-con", "When power is free or cheap"]),
        ("violet", ["You", "Why it did that, what it saved"]),
    ]
    for x, column in ((32, left), (364, middle), (696, right)):
        for i, (colour, lines) in enumerate(column):
            body += box(x, 100 + i * 92, 272, 76, colour, lines)
    for i in range(4):
        y = 138 + i * 92
        body += arrow(f"M306 {y}H360") + arrow(f"M638 {y}H692")
    body += arrow("M832 456V500H500V458")
    body += text(666, 524, "It checks the result and learns from it", "dim mid")
    return page(1000, 550, "How EWMA + HECS works", body, scheme)


def spare_sun(scheme: str = "auto") -> str:
    """Who gets the sun first."""
    steps = [
        ("blue", "The house", "Whatever is switched on now"),
        ("green", "The battery", "Until it has enough for the evening and night"),
        ("sun", "The cars", "The emptiest one first, at the speed the sun allows"),
        ("violet", "Pool, hot water, air-con", "Only what you put on the list"),
        ("orange", "The grid", "What is left over is sold"),
    ]
    body = text(32, 46, "Who gets the sun first", "ink t")
    body += '<g class="s-sun" stroke-width="4" stroke-linecap="round">'
    body += "".join(
        f'<path d="M80 92V80" transform="rotate({a} 80 116)"/>'
        for a in range(0, 360, 45)
    )
    body += '</g><circle cx="80" cy="116" r="17" class="sun"/>'
    body += text(124, 122, "Your panels", "ink h")
    for i, (colour, name, detail) in enumerate(steps):
        x, y = 80 + i * 56, 160 + i * 72
        body += (
            f'<rect x="{x}" y="{y}" width="536" height="56" rx="8" '
            f'class="soft s-line"/><rect x="{x}" y="{y + 8}" width="5" height="40" '
            f'rx="2" class="{colour}"/>'
        )
        body += text(x + 20, y + 24, f"{i + 1}. {name}", "ink h")
        body += text(x + 20, y + 45, detail, "dim")
        if i:
            body += arrow(f"M{x - 28} {y - 16}V{y + 28}H{x - 4}")
    return page(872, 540, "Who gets the sun first", body, scheme)


def learning(scheme: str = "auto") -> str:
    """Daily readings and the average that is learned from them."""
    # The core needs no Home Assistant, so it is loaded on its own.
    sys.path.insert(0, str(ROOT / "custom_components" / "hecs"))
    from core.ewma import Ewma  # noqa: PLC0415

    # Made-up evenings in kWh: usual, two odd days, then a hot spell that stays.
    days = [8.1, 7.2, 8.8, 7.6, 9.0, 8.3, 7.4, 8.6, 15.5, 7.9, 8.4, 7.1, 8.9, 8.0]
    days += [2.1, 8.2, 8.7, 11.9, 13.2, 12.1, 13.6, 12.4, 13.0, 12.2, 13.8, 12.6]
    days += [13.1, 12.5]
    learner = Ewma(alpha=1 / 7, max_drop=0.2, max_rise=2.0)
    average = []
    for kwh in days:
        learner.update(kwh)
        average.append(learner.get(0))
    left, top, width, height = 84, 130, 760, 260

    def at(day: int, kwh: float) -> tuple[float, float]:
        return (
            left + 14 + day * (width - 28) / (len(days) - 1),
            top + height - kwh / 16 * height,
        )

    body = text(32, 46, "How it learns", "ink t")
    body += text(32, 72, "Evening use in kWh, day by day (made-up example)", "dim")
    body += '<circle cx="40" cy="98" r="5" class="blue"/>'
    body += text(52, 103, "One evening", "dim")
    body += '<path d="M160 98H188" class="n s-green" stroke-width="3"/>'
    body += text(196, 103, "What HECS expects", "dim")
    for kwh in (0, 4, 8, 12, 16):
        y = at(0, kwh)[1]
        body += f'<path d="M{left} {y:g}H{left + width}" class="n s-line"/>'
        body += text(left - 10, y + 5, str(kwh), "dim end")
    points = " ".join("{:.0f},{:.0f}".format(*at(i, v)) for i, v in enumerate(average))
    for i, kwh in enumerate(days):
        x, y = at(i, kwh)
        body += f'<circle cx="{x:.0f}" cy="{y:.0f}" r="5" class="blue s-bg"/>'
    body += (
        f'<polyline points="{points}" class="n s-green" stroke-width="3" '
        'stroke-linejoin="round"/>'
    )
    x, y = at(8, days[8])
    body += text(x + 14, y + 5, "One odd evening moves it only a little", "ink small")
    x, y = at(14, days[14])
    body += text(x + 14, y + 5, "An evening out does not fool it", "ink small")
    x, y = at(23, 13.8)
    body += text(x - 30, y - 22, "A real change is learned", "ink small mid")
    for day in (0, 7, 14, 21, 27):
        x, _ = at(day, 0)
        body += text(x, top + height + 24, f"Day {day + 1}", "dim mid")
    return page(880, 440, "How EWMA + HECS learns", body, scheme)


def mark(colours: dict[str, str]) -> str:
    """The icon: a house that is a battery, with the sun and a settling line."""
    house = (
        "M232 84a36 36 0 0 1 48 0L448 232a36 36 0 0 1 12 27V428a44 44 0 0 1-44 44"
        "H96a44 44 0 0 1-44-44V259a36 36 0 0 1 12-27Z"
    )
    wave = " ".join(
        f"{108 + i * 4},{330 - 108 * exp(-i / 26) * sin(i / 5.4):.0f}"
        for i in range(75)
    )
    return (
        f'<circle cx="392" cy="120" r="80" fill="{colours["sun"]}"/>'
        f'<path d="{house}" fill="{colours["green"]}"/>'
        f'<polyline points="{wave}" fill="none" stroke="#fff" stroke-width="34" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    )


def icon(colours: dict[str, str]) -> str:
    """The square icon."""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="20 20 472 472" '
        f'role="img" aria-label="HECS">{mark(colours)}</svg>\n'
    )


def logo(colours: dict[str, str], scheme: str = "") -> str:
    """The icon with the name."""
    font = FONT.removeprefix("system-ui,-apple-system,")
    css = f"text{{font-family:{font}}}.ink{{fill:{colours['ink']}}}"
    css += f".dim{{fill:{colours['dim']}}}"
    if scheme == "auto":
        css += (
            f"@media(prefers-color-scheme:dark){{.ink{{fill:{DARK['ink']}}}"
            f".dim{{fill:{DARK['dim']}}}}}"
        )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 680 200" width="680" '
        'height="200" role="img" aria-label="EWMA + HECS">'
        f"<style>{css}</style>"
        f'<g transform="translate(-8 -8) scale(.424)">{mark(colours)}</g>'
        '<text x="216" y="104" class="ink" font-size="66" font-weight="700" '
        'textLength="440" lengthAdjust="spacingAndGlyphs">EWMA + HECS</text>'
        '<text x="218" y="152" class="dim" font-size="27" textLength="436" '
        'lengthAdjust="spacingAndGlyphs">Home energy that learns your house</text>'
        "</svg>\n"
    )


def chrome() -> str:
    """Where Chrome is."""
    names = ("google-chrome", "chromium", "chromium-browser", "chrome")
    places = [os.environ.get("CHROME"), *map(shutil.which, names)]
    places.append("C:/Program Files/Google/Chrome/Application/chrome.exe")
    for place in places:
        if place and Path(place).exists():
            return place
    sys.exit("Chrome was not found. Set CHROME to its path.")


def run_chrome(args: list[str]) -> None:
    """Run Chrome, and try again when it hangs."""
    for attempt in range(4):
        try:
            subprocess.run(
                [chrome(), *args], check=True, capture_output=True, timeout=60
            )
        except subprocess.TimeoutExpired:
            if attempt == 3:
                raise
        else:
            return


def render(svg: str, target: Path, width: int, height: int) -> None:
    """Save an SVG as a PNG with a see-through background."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        source = Path(folder) / "i.html"
        source.write_text(
            "<!doctype html><meta charset=utf-8><style>*{margin:0}"
            f"svg{{display:block;width:{width}px;height:{height}px}}</style>{svg}",
            encoding="utf-8",
        )
        run_chrome(
            [
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",  # it only opens the file made above
                "--hide-scrollbars",
                "--force-device-scale-factor=1",
                "--default-background-color=00000000",
                f"--user-data-dir={folder}/profile",
                f"--window-size={max(width, 600)},{height + 200}",
                f"--screenshot={target}",
                source.as_uri(),
            ]
        )
    crop(target, width, height)


def crop(path: Path, width: int, height: int) -> None:
    """Cut to size. This also drops anything else stored in the file."""
    from PIL import Image  # noqa: PLC0415

    with Image.open(path) as image:
        result = image.convert("RGBA").crop((0, 0, width, height))
    result.save(path, optimize=True)


def main() -> None:
    """Write every file."""
    IMAGES.mkdir(parents=True, exist_ok=True)
    BRAND.mkdir(parents=True, exist_ok=True)
    diagrams = {
        "how-it-works": how_it_works,
        "spare-sun": spare_sun,
        "learning": learning,
    }

    def save(path: Path, svg: str) -> None:
        path.write_text(svg, encoding="utf-8", newline="\n")

    for name, draw in diagrams.items():
        save(IMAGES / f"{name}.svg", draw())
    save(IMAGES / "logo.svg", logo(LIGHT, "auto"))

    for prefix, colours in (("", LIGHT), ("dark_", DARK)):
        for suffix, size in (("", 1), ("@2x", 2)):
            side = 256 * size
            render(icon(colours), BRAND / f"{prefix}icon{suffix}.png", side, side)
            render(
                logo(colours),
                BRAND / f"{prefix}logo{suffix}.png",
                680 * size,
                200 * size,
            )

    if len(sys.argv) > 1:
        look = Path(sys.argv[1]).resolve()
        look.mkdir(parents=True, exist_ok=True)
        for name, draw in diagrams.items():
            for scheme in ("light", "dark"):
                svg = draw(scheme)
                width, height = (
                    int(svg.split(f' {key}="')[1].split('"')[0])
                    for key in ("width", "height")
                )
                render(svg, look / f"{name}-{scheme}.png", width, height)


if __name__ == "__main__":
    main()
