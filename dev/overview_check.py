# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Check the words and figures of the HECS tabs in an offline browser.

    python dev/overview_check.py
    python dev/overview_check.py --browser webkit

Mounts the real overview card with fake Home Assistant states. Every expected
text is worked out by hand from those states. One function per rule, one line
per check, and exit status 1 when any check fails.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from playwright.async_api import Page, Request, async_playwright
from power_flow_check import MODULE

States = dict[str, tuple[str, dict[str, Any]]]
FAILED: list[str] = []

BLOCKED = "Home charging blocked"
NO_CHARGER = {
    "type": "markdown",
    "content": "No charger control is configured for this car.",
}
MODE = {"type": "tile", "entity": "select.example_a_mode", "features": []}


def check(name: str, got: object, want: object) -> None:
    """Print one line, and remember a wrong answer."""
    good = got == want
    print("ok  " if good else "FAIL", name, "" if good else f"- {got!r}, not {want!r}")
    if not good:
        FAILED.append(name)


async def script(page: Page) -> None:
    """Load the shipped card into an empty page, with no server."""
    await page.set_content(
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        "<style>body{margin:0}</style><body></body></html>"
    )
    await page.evaluate("""() => {
        window.loadCardHelpers = async () => ({createCardElement: config => {
            const card = document.createElement("div");
            card.textContent = config.name || config.content || config.type;
            return card;
        }});
        window.mount = (config, states, minutes) => {
            const stamp = new Date(Date.now() - minutes * 60000).toISOString();
            const all = {};
            for (const [id, [state, attributes]] of Object.entries(states))
                all[id] = {entity_id:id, state, attributes,
                           last_updated:stamp, last_reported:stamp};
            const card = document.createElement("hecs-overview");
            card.setConfig(config);
            document.body.replaceChildren(card);
            card.hass = {
                states:all, connected:true, user:{id:"example"},
                locale:{language:"en"}, themes:{darkMode:false},
                config:{time_zone:"Australia/Perth", currency:"AUD"},
                formatEntityState: s => [s.state, s.attributes.unit_of_measurement]
                    .filter(Boolean).join(" "),
            };
        };
    }""")
    await page.add_script_tag(
        content=MODULE.with_name("overview.js").read_text(encoding="utf-8"),
        type="module",
    )
    await page.wait_for_function("!!customElements.get('hecs-overview')")


async def mount(
    page: Page, config: dict[str, Any], states: States, minutes: int = 0
) -> None:
    """Show one home whose readings are some minutes old."""
    await page.evaluate("args => mount(...args)", [config, states, minutes])
    # The nested cards settle before anything is read.
    await page.evaluate("() => new Promise(done => setTimeout(done))")


async def shown(page: Page, selector: str) -> list[str]:
    """The text a person can see in each matching element."""
    found = page.locator("hecs-overview").locator(selector)
    return [
        " ".join((await n.inner_text()).split())
        for n in await found.all()
        if await n.is_visible()
    ]


def car_page(
    *, controllable: bool = True, timer: bool = False, off: tuple[str, ...] = ()
) -> Any:
    """The Cars page. The builder adds a note to a car HECS cannot start."""
    ids = {
        "stage": "sensor.example_mode",
        "control": "switch.example_control",
        "a_car_status": "sensor.example_a_status",
    }
    if controllable or timer:
        ids["a_car_mode"] = "select.example_a_mode"
        ids["a_ready_by"] = "time.example_a_ready_by"
    items = [{"key": "a_car_status"}, MODE if controllable else NO_CHARGER]
    return {
        "type": "custom:hecs-overview",
        "page": "cars",
        "entities": {k: v for k, v in ids.items() if k not in off},
        "groups": [
            {"title": "Example car", "icon": "mdi:car-electric", "items": items},
            {"title": "Cars", "icon": "mdi:car-electric", "items": []},
        ],
        "cars": ["a"],
        "solar": True,
        "battery": True,
    }


def car_states(stage: str, control: str, mode: str = "smart", **status: Any) -> States:
    """A plugged-in car. An empty text leaves the entity out."""
    states: States = {
        "sensor.example_a_status": (
            "Example status",
            {
                "plugged": True,
                "readings_valid": True,
                "session": "unconfirmed",
                **status,
            },
        ),
        "select.example_a_mode": (mode, {}),
    }
    if stage:
        states["sensor.example_mode"] = (stage, {})
    if control:
        states["switch.example_control"] = (control, {})
    return states


async def cardsplan_02(page: Page) -> None:
    """Say that a charge is blocked only where HECS could have started it."""
    can, cannot = car_page(), car_page(controllable=False)
    timer = car_page(controllable=False, timer=True)
    no_stage, no_switch = car_page(off=("stage",)), car_page(off=("control",))
    blind = car_page(off=("stage", "control"))
    away, lost = "Away · plugged in", "Location unknown · plugged in"
    home = "At home · plugged in"
    for name, config, stage, control, mode, where, want in (
        ("in control", can, "control", "on", "smart", "away", f"{away} · {BLOCKED}"),
        ("lost", can, "control", "on", "smart", "unknown", f"{lost} · {BLOCKED}"),
        ("mode entity off", no_stage, "", "on", "smart", "away", f"{away} · {BLOCKED}"),
        (
            "switch off",
            no_switch,
            "control",
            "",
            "smart",
            "away",
            f"{away} · {BLOCKED}",
        ),
        ("Watch only", can, "watching", "", "smart", "away", away),
        ("Watch only, lost", can, "watching", "", "smart", "unknown", lost),
        ("Control off", can, "ready", "off", "smart", "away", away),
        ("learning", can, "learning", "off", "smart", "away", away),
        ("both entities off", blind, "", "", "smart", "away", away),
        ("car mode Off", can, "control", "on", "off", "away", away),
        ("no charger control", cannot, "control", "on", "smart", "unknown", lost),
        ("car's own timer", timer, "control", "on", "smart", "away", away),
        ("at home", can, "control", "on", "smart", "home", home),
    ):
        states = car_states(stage, control, mode, vehicle_location=where)
        await mount(page, config, states)
        hints = await shown(page, "small.hint")
        check(f"cardsplan-02 place, {name}", hints[:1], [want])

    # The line under it may not promise a start that HECS will not make.
    starts = "Ready by sets a deadline. Charging may start earlier."
    no_start = "No automatic start while Control is off. Ready by sets a deadline."
    watch = "Watch only. Saved targets guide the plan."
    for name, config, stage, control, lines in (
        ("in control", can, "control", "on", [starts]),
        ("car's own timer", timer, "control", "on", [starts]),
        ("no charger control", cannot, "control", "on", []),
        ("Control off", can, "ready", "off", [no_start]),
        ("ready, switch off", no_switch, "ready", "", [no_start]),
        ("both entities off", blind, "", "", ["Ready by sets a deadline."]),
        ("Watch only", can, "watching", "", [watch]),
    ):
        await mount(page, config, car_states(stage, control, vehicle_location="home"))
        hints = await shown(page, "small.hint")
        check(f"cardsplan-02 deadline, {name}", hints[1:], lines)


CHECKS = (cardsplan_02,)


async def run(name: str, engine: Any) -> None:
    """All checks in one browser."""
    browser = await engine.launch()
    try:
        print(name, browser.version)
        page = await browser.new_page(
            offline=True,
            service_workers="block",
            reduced_motion="reduce",
            viewport={"width": 1000, "height": 900},
        )
        page.set_default_timeout(5000)
        errors: list[str] = []
        page.on("pageerror", lambda err: errors.append(str(err)))

        def asked(request: Request) -> None:
            if not request.url.startswith("data:"):
                errors.append(f"Unexpected request {request.url}")

        page.on("request", asked)
        await script(page)
        for rule in CHECKS:
            await rule(page)
        check(f"{name}, no script errors or requests", errors, [])
    finally:
        await browser.close()


async def main() -> int:
    """Run the requested engines. A missing browser is an error."""
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "webkit")
    parser.add_argument("--browser", choices=(*engines, "both"), default="chromium")
    choice = parser.parse_args().browser
    async with async_playwright() as pw:
        for name in engines if choice == "both" else (choice,):
            await run(name, getattr(pw, name))
    print(f"{len(FAILED)} checks failed" if FAILED else "HECS tab checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
