# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Check the words and figures of the HECS tabs in an offline browser.

    python dev/overview_check.py
    python dev/overview_check.py --browser webkit
    python dev/overview_check.py --phase-image docs/images/phase-monitor.png

Mounts the real overview card with fake Home Assistant states. Every expected
text is worked out by hand from those states. One function per rule, one line
per check, and exit status 1 when any check fails.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
from pathlib import Path
from typing import Any

from playwright.async_api import Error, Page, Request, async_playwright
from power_flow_check import MODULE

States = dict[str, tuple[str, dict[str, Any]]]
FAILED: list[str] = []

BLOCKED = "Home charging blocked"
SILENT = "HECS is not reporting. Check the integration."
NO_CHARGER = {
    "type": "markdown",
    "content": "No charger control is configured for this car.",
}
MODE = {"type": "tile", "entity": "select.example_a_mode", "features": []}
PICTURE = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='8' height='4'/%3E"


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
        window.mount = (config, states, minutes, locale) => {
            const ago = n => new Date(Date.now() - n * 60000).toISOString();
            const all = {};
            for (const [id, [state, attributes]] of Object.entries(states)) {
                all[id] = {entity_id:id, state, attributes, last_updated:ago(minutes)};
                // The state of a picture is the time it was drawn. Home Assistant gives
                // it a new token every 5 minutes, which moves last_updated alone.
                if (id.startsWith("image.") && Date.parse(state))
                    Object.assign(all[id], {
                        state: ago(minutes).replace("Z", "123+00:00"),
                        last_updated: ago(Math.min(minutes, 3)),
                    });
            }
            const card = document.createElement("hecs-overview");
            card.setConfig(config);
            document.body.replaceChildren(card);
            card.hass = {
                states:all, connected:true, user:{id:"example"},
                locale, themes:{darkMode:false},
                config:{time_zone:"Australia/Perth", currency:"AUD"},
                formatEntityState: s => [s.state, s.attributes.unit_of_measurement]
                    .filter(Boolean).join(" "),
            };
        };
        // The same home and readings, after a change in the user's profile.
        window.restyle = locale => {
            const card = document.querySelector("hecs-overview");
            card.hass = {...card.ha, locale};
        };
    }""")
    await page.add_script_tag(
        content=MODULE.with_name("overview.js").read_text(encoding="utf-8"),
        type="module",
    )
    await page.wait_for_function("!!customElements.get('hecs-overview')")


async def mount(
    page: Page,
    config: dict[str, Any],
    states: States,
    minutes: int = 0,
    /,
    **profile: str,
) -> None:
    """Show one home whose readings are some minutes old."""
    locale = {"language": "en", **profile}
    await page.evaluate("args => mount(...args)", [config, states, minutes, locale])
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


def energy(states: States, *, off: tuple[str, ...] = (), battery: bool = True) -> Any:
    """The Energy page of a home. A key in off was turned off before it was built."""
    ids = {
        "stage": "sensor.example_mode",
        "why": "sensor.example_why",
        "health": "sensor.example_health",
        "plan": "image.example_plan",
        "plan_cost": "sensor.example_plan_cost",
        "price": "sensor.example_price",
        "battery_action": "sensor.example_battery_action",
    }
    for key in off:
        states.pop(ids[key], None)
    return {
        "type": "custom:hecs-overview",
        "page": "energy",
        "entities": {k: v for k, v in ids.items() if k not in off},
        "groups": [
            {"title": "Now", "icon": "mdi:home-lightning-bolt", "items": []},
            {"title": "Choices", "icon": "mdi:tune", "items": []},
        ],
        "cars": [],
        "solar": True,
        "battery": battery,
    }


def running(stage: str = "watching", **why: Any) -> States:
    """A home in which HECS works."""
    return {
        "sensor.example_mode": (stage, {}),
        "sensor.example_why": ("Battery runs the house", why),
        "sensor.example_health": ("All good", {"problems": []}),
        "image.example_plan": (
            "2031-06-04T02:06:00+00:00",
            {"entity_picture": PICTURE},
        ),
        "sensor.example_plan_cost": ("0.11", {"unit_of_measurement": "AUD"}),
        "sensor.example_price": ("0.3", {"unit_of_measurement": "AUD/kWh"}),
        "sensor.example_battery_action": ("hold", {}),
    }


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


async def cardshome_03(page: Page) -> None:
    """An entity the owner turned off is no fault while HECS runs."""
    reason = "Battery runs the house"
    states = running()
    await mount(page, energy(states), states)
    check("cardshome-03 all on, fault", await shown(page, ".warn"), [])
    check("cardshome-03 all on, mode", await shown(page, ".stage"), ["Watch only"])
    check("cardshome-03 all on, reason", await shown(page, ".lead button"), [reason])

    # Off before the card was made leaves no id. Off later leaves an id with no state.
    for name, off, mode in (
        ("no mode", ("stage",), []),
        ("mode off later", (), ["Mode unavailable"]),
    ):
        gone = running()
        config = energy(gone, off=off)
        gone.pop("sensor.example_mode", None)
        await mount(page, config, gone)
        check(f"cardshome-03 {name}, fault", await shown(page, ".warn"), [])
        check(f"cardshome-03 {name}, mode", await shown(page, ".stage"), mode)
        lead = await shown(page, ".lead button")
        check(f"cardshome-03 {name}, reason", lead, [reason])

    later = "Plan and reason unavailable. It may be turned off in Home Assistant."
    for name, off, text in (
        ("no reason", ("why",), []),
        ("reason off later", (), [later]),
    ):
        gone = running()
        config = energy(gone, off=off)
        gone.pop("sensor.example_why", None)
        await mount(page, config, gone)
        check(f"cardshome-03 {name}, fault", await shown(page, ".warn"), [])
        lead = await shown(page, ".lead button")
        check(f"cardshome-03 {name}, reason", lead, text)
        check(f"cardshome-03 {name}, picture", len(await shown(page, ".picture")), 1)
        folds = await shown(page, "summary")
        check(
            f"cardshome-03 {name}, intervals",
            "Inspect forecast intervals" in folds,
            False,
        )
        await mount(page, config, gone, 20)
        warn = " ".join(await shown(page, ".warn"))
        check(
            f"cardshome-03 {name}, old plan",
            "Plan data looks over 15 minutes old." in warn,
            True,
        )

    # The battery command does not need the mode entity.
    for name, off, stage, count in (
        ("no mode", ("stage",), "control", 1),
        ("in control", (), "control", 1),
        ("Watch only", (), "watching", 0),
    ):
        states = running(stage)
        await mount(page, energy(states, off=off), states)
        tabs = page.locator("hecs-overview nav button")
        await tabs.get_by_text("Control", exact=True).click()
        rows = await shown(page, ".metric")
        check(
            f"cardshome-03 command, {name}", rows.count("Battery command hold"), count
        )
        await tabs.get_by_text("Now", exact=True).click()

    # A real fault still shows, also when one of those entities is off.
    for disabled in ((), ("stage",), ("stage", "health"), ("why",)):
        down: States = {k: ("unavailable", {}) for k in running()}
        await mount(page, energy(down, off=disabled), down)
        name = " and ".join(disabled) or "nothing"
        warnings = await shown(page, ".warn p")
        check(f"cardshome-03 HECS down, {name} off", warnings, [SILENT])
    down = {k: ("unavailable", {}) for k in running()}
    await mount(page, energy(down), down)
    check("cardshome-03 down, mode", await shown(page, ".stage"), ["Mode unavailable"])
    await mount(page, energy({}), {})
    check("cardshome-03 HECS removed", await shown(page, ".warn p"), [SILENT])
    states = {**running(), "sensor.example_why": ("unknown", {})}
    await mount(page, energy(states), states)
    lead = await shown(page, ".lead button")
    check("cardshome-03 no plan yet", lead, ["Waiting for a plan"])


async def lead_162(page: Page) -> None:
    """Without the reason, the plan has the time of its picture, or no time.

    It is 10:30 in Perth. A picture drawn 20 minutes ago is of 10:10. Its new
    token, 3 minutes ago, is no new plan.
    """
    browser = page.context.browser
    assert browser is not None
    still = await browser.new_page(offline=True, service_workers="block")
    still.set_default_timeout(5000)
    await still.clock.set_fixed_time("2031-06-04T02:30:00Z")
    await script(still)
    old = [
        "Plan data looks over 15 minutes old."
        " Check HECS and the clock on this device before acting."
    ]
    lost: States = {"image.example_plan": ("unavailable", {})}
    none_yet: States = {"image.example_plan": ("unknown", {})}
    for name, off, change, minutes, times, warn in (
        ("all on", (), {}, 4, ["10:26 AM"], []),
        ("all on, old", (), {}, 20, ["10:10 AM"], old),
        ("no reason", ("why",), {}, 4, ["10:26 AM"], []),
        ("no reason, old", ("why",), {}, 20, ["10:10 AM"], old),
        ("no reason, picture lost", ("why",), lost, 4, [], []),
        ("no reason, no picture yet", ("why",), none_yet, 4, [], []),
        ("no reason, no picture", ("why", "plan"), {}, 20, [], []),
    ):
        states: States = {**running(), **change}
        config = energy(states, off=off)
        await mount(still, config, states, minutes)
        lead = " ".join(await shown(still, ".lead"))
        got = re.findall(r"Plan updated .*?(\d\d:\d\d [AP]M)", lead)
        check(f"lead-162 {name}, time", got, times)
        check(f"lead-162 {name}, warning", await shown(still, ".warn p"), warn)
    # The hint on the picture speaks of the same time.
    states = running()
    await mount(still, energy(states), states, 20)
    title = await still.locator("hecs-overview .picture").get_attribute("title")
    got = re.findall(r"Updated .*?(\d\d:\d\d [AP]M)", title or "")
    check("lead-162 picture, time", got, ["10:10 AM"])
    await still.close()


async def lead_181(page: Page) -> None:
    """The time at which the reason was lost is not the time of the plan.

    It is 10:30 in Perth. What was lost was lost 10 minutes ago, at 10:20. A picture
    drawn 30 minutes ago is of 10:00, and one drawn 4 minutes ago is of 10:26.
    """
    browser = page.context.browser
    assert browser is not None
    still = await browser.new_page(offline=True, service_workers="block")
    still.set_default_timeout(5000)
    await still.clock.set_fixed_time("2031-06-04T02:30:00Z")
    await script(still)
    old = (
        "Plan data looks over 15 minutes old."
        " Check HECS and the clock on this device before acting."
    )
    why = ["sensor.example_why"]
    for name, ids, state, drawn, times, warn in (
        # The control: a new reason at 10:20 is a plan of 10:20.
        ("a new reason", why, "Charge from the sun", 30, ["10:20 AM"], []),
        ("reason lost", why, "unavailable", 30, ["10:00 AM"], [old]),
        ("reason not known", why, "unknown", 30, ["10:00 AM"], [old]),
        ("reason lost, new picture", why, "unavailable", 4, ["10:26 AM"], []),
        ("HECS lost", [*running()], "unavailable", 30, [], [SILENT]),
    ):
        states = running()
        await mount(still, energy(states), states, drawn)
        await still.evaluate(
            """([ids, state]) => {
                const card = document.querySelector("hecs-overview");
                const last_updated = new Date(Date.now() - 10 * 60000).toISOString();
                const states = {...card.ha.states};
                for (const id of ids)
                    states[id] = {entity_id:id, state, attributes:{}, last_updated};
                card.hass = {...card.ha, states};
            }""",
            [ids, state],
        )
        lead = " ".join(await shown(still, ".lead"))
        got = re.findall(r"Plan updated .*?(\d\d:\d\d [AP]M)", lead)
        check(f"lead-181 {name}, time", got, times)
        check(f"lead-181 {name}, warning", await shown(still, ".warn p"), warn)
    await still.close()


async def cost_row(page: Page, config: Any, states: States) -> list[str]:
    """The name and the amount of the plan's cost."""
    await mount(page, config, states)
    return [row for row in await shown(page, ".metric") if "plan cost" in row]


async def cardsplan_03(page: Page) -> None:
    """A cost that holds a wear allowance says so.

    A credit of 0.09 for the energy and 4 kWh at 0.05 of wear: -0.09 + 0.20 = 0.11.
    """
    plain = ["Estimated plan cost 0.11 AUD"]
    states = running(energy_cost=-0.09, wear_cost=0.2)
    got = await cost_row(page, energy(states), states)
    check("cardsplan-03 wear", got, ["Estimated plan cost, with battery wear 0.11 AUD"])
    await page.set_viewport_size({"width": 320, "height": 900})
    fits = await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    check("cardsplan-03 fits a phone", fits, True)
    await page.set_viewport_size({"width": 1000, "height": 900})
    states = running(energy_cost=0.11, wear_cost=0.0)
    got = await cost_row(page, energy(states), states)
    check("cardsplan-03 no wear", got, plain)
    # The wear is an attribute of the reason. With that turned off it is not known.
    states = running()
    got = await cost_row(page, energy(states, off=("why",)), states)
    want = ["Estimated plan cost, with any battery wear 0.11 AUD"]
    check("cardsplan-03 wear not known", got, want)
    states = running()
    got = await cost_row(page, energy(states, off=("why",), battery=False), states)
    check("cardsplan-03 no battery", got, plain)


async def cardsplan_05(page: Page) -> None:
    """The heading names the length of the plan under it, or no length."""

    async def heading(name: str, plan: object, want: str) -> None:
        states = running(plan=plan)
        await mount(page, energy(states), states)
        heads = await shown(page, "h2")
        check(f"cardsplan-05 {name}", heads, ["Power now", want])

    def ends(first: str, last: str) -> list[dict[str, str]]:
        """Only the ends of the plan matter: the first start and the last end."""
        return [
            {"start": first, "end": "2031-06-04T10:30+08:00"},
            {"start": "2031-06-04T10:30+08:00", "end": last},
        ]

    # 10:06 to 22:30 the next day is 36 hours and 24 minutes.
    plan = ends("2031-06-04T10:06+08:00", "2031-06-05T22:30+08:00")
    await heading("36 hours", plan, "The next 36 hours")
    # 10:06 to 10:30 two days later is 48 hours and 24 minutes.
    plan = ends("2031-06-04T10:06+08:00", "2031-06-06T10:30+08:00")
    await heading("48 hours", plan, "The next 48 hours")
    # The clock goes back one hour in this night: noon to 23:00 is 36 hours.
    plan = [{"start": "2031-10-25T12:00+02:00", "end": "2031-10-26T23:00+01:00"}]
    await heading("clock change", plan, "The next 36 hours")
    await heading("no slots", [], "The plan ahead")
    await heading("no plan", None, "The plan ahead")
    await heading("no times", [{"start": "soon"}], "The plan ahead")


FLOWS = {
    "flow_solar_house": "0.40",
    "flow_solar_battery": "0.71",
    "flow_solar_grid": "1.02",
    "flow_battery_house": "0.0",
    "flow_battery_grid": "0.0",
    "flow_grid_house": "0.0",
    "flow_grid_battery": "0.0",
}


def flowing(
    *, solar: bool = True, battery: bool = True, off: tuple[str, ...] = (), **kw: str
) -> tuple[Any, States]:
    """A home and its flows in kW. It has the flows of what it owns, less those off."""
    absent = [name for name, has in (("solar", solar), ("battery", battery)) if not has]
    states = running()
    config = energy(states, battery=battery)
    config["solar"] = solar
    for key, power in {**FLOWS, **kw}.items():
        if key in off or any(name in key for name in absent):
            continue
        config["entities"][key] = f"sensor.example_{key}"
        states[f"sensor.example_{key}"] = (power, {"unit_of_measurement": "kW"})
    return config, states


async def cardsplan_06(page: Page) -> None:
    """A total that misses a flow says so, and names the flow.

    The sun gives 0.40 + 0.71 + 1.02 = 2.13 kW. Without the 0.71 it reads 1.42 kW.
    """
    whole = "Flows above 50 W. Select a destination for its history."
    left_out = "Partial data. Not counted, perhaps turned off: "
    sun = "flow_solar_battery"
    grid = "flow_grid_battery"
    for name, home, total, hint in (
        ("all flows", {}, ["Solar 2.13 kW"], whole),
        (
            "one turned off",
            {"off": (sun,)},
            ["Solar 1.42 kW"],
            left_out + "Solar to battery.",
        ),
        (
            "two turned off",
            {"off": (sun, grid)},
            ["Solar 1.42 kW"],
            left_out + "Solar to battery, Grid to battery.",
        ),
        (
            "one off, one with no reading",
            {"off": (grid,), sun: "unavailable"},
            ["Solar 1.42 kW"],
            "Partial data. Check all flow readings. "
            "Not counted, perhaps turned off: Grid to battery.",
        ),
        (
            "one with no reading",
            {sun: "unavailable"},
            ["Solar 1.42 kW"],
            "Partial data. Check all flow readings.",
        ),
        (
            "quiet home, one off",
            {
                "off": (sun,),
                "flow_solar_house": "0.0",
                "flow_solar_grid": "0.0",
            },
            [],
            left_out + "Solar to battery.",
        ),
        # A home is never told about flows it cannot have.
        ("no battery", {"battery": False}, ["Solar 1.42 kW"], whole),
        (
            "no panels",
            {"solar": False, "flow_battery_house": "0.30"},
            ["Battery 0.3 kW"],
            whole,
        ),
        (
            "only the grid",
            {"solar": False, "battery": False, "flow_grid_house": "0.60"},
            ["Grid 0.6 kW"],
            whole,
        ),
    ):
        config, states = flowing(**home)
        await mount(page, config, states)
        check(f"cardsplan-06 {name}, total", await shown(page, ".origin"), total)
        check(f"cardsplan-06 {name}, hint", await shown(page, "small.hint"), [hint])


async def cardshome_05(page: Page) -> None:
    """Speak of a deadline and an early start only for a car that gets them.

    Only the mode Ready by a set time uses the deadline. A car away from home, a
    car set to Off and a car with no Ready by row get no such promise.
    """
    can, no_row = car_page(), car_page(off=("a_ready_by",))
    no_mode = car_page(off=("a_car_mode",))
    cannot = car_page(controllable=False)
    starts = ["Ready by sets a deadline. Charging may start earlier."]
    waits = ["No automatic start while Control is off."]
    for name, config, stage, control, mode, where, want in (
        ("ready by a set time", can, "control", "on", "smart", "home", starts),
        ("mode entity gone", can, "unavailable", "on", "smart", "home", starts),
        ("switch gone", can, "control", "unavailable", "smart", "home", starts),
        ("away", can, "control", "on", "smart", "away", []),
        ("location unknown", can, "control", "on", "smart", "unknown", []),
        ("car set to Off", can, "control", "on", "off", "home", []),
        ("sun only", can, "control", "on", "solar", "home", []),
        ("sun and cheap", can, "control", "on", "cheap", "home", []),
        ("charge now", can, "control", "on", "now", "home", []),
        ("no Ready by row", no_row, "control", "on", "smart", "home", []),
        ("car mode turned off", no_mode, "control", "on", "smart", "home", []),
        ("no charger control", cannot, "control", "on", "smart", "home", []),
        ("Control off, sun only", can, "ready", "off", "solar", "home", waits),
        ("Control off, no row", no_row, "ready", "off", "smart", "home", waits),
        (
            "both gone",
            can,
            "unavailable",
            "unavailable",
            "smart",
            "home",
            ["Ready by sets a deadline."],
        ),
    ):
        states = car_states(stage, control, mode, vehicle_location=where)
        await mount(page, config, states)
        hints = await shown(page, "small.hint")
        check(f"cardshome-05 {name}", hints[1:], want)


def money(
    *, solar: bool = True, battery: bool = True, off: tuple[str, ...] = (), **trial: Any
) -> tuple[Any, States]:
    """The Costs tab of a home, with what HECS makes for such a home."""
    states = running()
    config = energy(states, battery=battery)
    config["solar"] = solar
    rows = {"cost_today": True, "cost_month": True}
    rows |= {"saved_today": solar or battery, "saved_month": solar or battery}
    rows["field_comparison"] = battery
    keys = [key for key, has in rows.items() if has and key not in off]
    for key in keys:
        config["entities"][key] = f"sensor.example_{key}"
        states[f"sensor.example_{key}"] = ("1.5", {"unit_of_measurement": "AUD"})
    config["groups"].append(
        {
            "title": "Money",
            "icon": "mdi:piggy-bank",
            "items": [{"key": key} for key in keys if key != "field_comparison"],
        }
    )
    if "field_comparison" in keys:
        config["groups"].append(
            {"title": "Trial", "icon": "mdi:scale-balance", "items": []}
        )
        states["sensor.example_field_comparison"] = (
            "0.5",
            {
                "unit_of_measurement": "AUD",
                "matched_intervals": 24,
                "rejected_intervals": 2,
                "hours": 2.0,
                "measured_cost": 1234.5,
                "modelled_cost": 1234.0,
                **trial,
            },
        )
    return config, states


async def costs(page: Page, home: tuple[Any, States], **profile: str) -> None:
    """Open the Costs tab of one home."""
    await mount(page, *home, **profile)
    tabs = page.locator("hecs-overview nav button")
    await tabs.get_by_text("Costs", exact=True).click()


async def cardsplan_10(page: Page) -> None:
    """The note on the Costs tab speaks only of what the home has."""
    saves = "savings compare with buying all home use from the grid."
    trial = "The metered comparison tests HECS decisions separately."
    for name, home, want in (
        ("panels and battery", {}, [f"Solar and battery {saves} {trial}"]),
        ("only the grid", {"solar": False, "battery": False}, []),
        ("no battery", {"battery": False}, [f"Solar {saves}"]),
        ("no panels", {"solar": False}, [f"Battery {saves} {trial}"]),
        (
            "comparison off",
            {"off": ("field_comparison",)},
            [f"Solar and battery {saves}"],
        ),
        ("savings off", {"off": ("saved_today", "saved_month")}, [trial]),
        (
            "one saving off",
            {"off": ("saved_today",)},
            [f"Solar and battery {saves} {trial}"],
        ),
    ):
        await costs(page, money(**home))
        heads = await shown(page, "h2")
        check(f"cardsplan-10 {name}, tab", heads[:1], ["Energy costs"])
        check(f"cardsplan-10 {name}", await shown(page, "small.hint"), want)


async def cardshome_02(page: Page) -> None:
    """The costs say for how many hours HECS had no readings.

    The hours of today are also hours of this month.
    """
    rest = "Energy used or sold in that time is not counted here."
    for name, today, month, want in (
        (
            "both",
            2.5,
            36.0,
            [f"No readings for 2.5 hours today and 36 hours this month. {rest}"],
        ),
        ("an earlier day", 0.0, 1.0, [f"No readings for 1 hour this month. {rest}"]),
        ("none", 0.0, 0.0, []),
        ("not told", None, None, []),
    ):
        config, states = money()
        for key, hours in (("cost_today", today), ("cost_month", month)):
            if hours is not None:
                states[f"sensor.example_{key}"][1]["hours_missing"] = hours
        await costs(page, (config, states))
        # The note about savings is always there, and comes after this one.
        got = (await shown(page, "small.hint"))[:-1]
        check(f"cardshome-02 {name}", got, want)
    # With the cost of today turned off, only the month is spoken of.
    config, states = money(off=("cost_today",))
    states["sensor.example_cost_month"][1]["hours_missing"] = 3.2
    await costs(page, (config, states))
    got = (await shown(page, "small.hint"))[:-1]
    want = [f"No readings for 3.2 hours this month. {rest}"]
    check("cardshome-02 today turned off", got, want)


def compared(state: str, **figures: Any) -> tuple[Any, States]:
    """The Costs tab of a home whose use was priced on other plans too."""
    config, states = money()
    entity = "sensor.example_cheapest_plan"
    config["entities"]["cheapest_plan"] = entity
    known = {"condition": "state", "entity": entity}
    known["state_not"] = ["unknown", "unavailable", ""]  # type: ignore[assignment]
    config["groups"][-2]["items"].append({"key": "cheapest_plan", "when": [known]})
    states[entity] = (state, {"friendly_name": "HECS Cheapest power plan", **figures})
    return config, states


async def plan_notes(page: Page) -> list[str]:
    """The notes of the Energy costs panel after the one about savings."""
    return (await shown(page, "small.hint"))[1:]


async def lead_125(page: Page) -> None:
    """The Costs tab says what the plan costs rest on, or why there are none yet."""
    waiting = "HECS needs one full day of recorded use before it can compare plans"
    estimate = "Plan costs are an estimate from your use over the last"
    promise = "not a promise of your next bill."
    less = "The cheapest other plan would have cost"
    small = "That is too little to switch for, so HECS still names your own plan."
    ask = "Ask the power company whether your home can have this plan"
    # The figures in the shape the sensor gives them.
    none = {"days_compared": 0, "waiting_note": waiting, "switch_would_save": None}
    for name, home, rows, want in (
        ("no full day", compared("unknown", **none), [], [f"{waiting}."]),
        (
            "one day",
            compared("Example plan", days_compared=1, switch_would_save=0.0),
            ["Cheapest power plan Example plan"],
            [f"{estimate} 1 full day, {promise}"],
        ),
        (
            "another plan costs less",
            compared("Example plan", days_compared=12, switch_would_save=0.35),
            ["Cheapest power plan Example plan"],
            [f"{estimate} 12 full days, {promise} {less} 0.35 AUD less. {small}"],
        ),
        (
            "own cost not known",
            compared("unknown", days_compared=12, switch_would_save=None),
            [],
            [f"{estimate} 12 full days, {promise}"],
        ),
        ("sensor lost", compared("unavailable"), [], []),
        ("no other plans", money(), [], []),
    ):
        await costs(page, home)
        got = [r for r in await shown(page, ".metric") if r.startswith("Cheapest")]
        check(f"lead-125 {name}, row", got, rows)
        check(f"lead-125 {name}, note", await plan_notes(page), want)
    figures = {"days_compared": 12, "switch_would_save": 1234.5, "switch_note": ask}
    home = compared("Synergy EV Add-On", **figures)
    await costs(page, home, number_format="decimal_comma")
    want = [f"{estimate} 12 full days, {promise} {less} 1.234,5 AUD less. {ask}."]
    check("lead-125 number style", await plan_notes(page), want)


async def lead_170(page: Page) -> None:
    """Where another plan is named, the tab says to ask the company first."""
    ask = "Ask the power company whether your home can have this plan"
    figures: dict[str, Any] = {"days_compared": 12, "switch_would_save": 4.2}
    rest = (
        "Plan costs are an estimate from your use over the last 12 full days, not a"
        " promise of your next bill. The cheapest other plan would have cost 4.2 AUD"
        " less."
    )
    small = "That is too little to switch for, so HECS still names your own plan."
    for name, plan, note, want in (
        ("another plan", "Synergy EV Add-On", ask, [f"{rest} {ask}."]),
        ("own plan", "Example plan", None, [f"{rest} {small}"]),
    ):
        await costs(page, compared(plan, **figures, switch_note=note))
        check(f"lead-170 {name}", await plan_notes(page), want)


async def lead_182(page: Page) -> None:
    """Where the home's own plan has no cost, the tab gives the sensor's reason."""
    own = "The demand charge of your own plan is not known for all of these days"
    waiting = "HECS needs one full day of recorded use before it can compare plans"
    rest = (
        "Plan costs are an estimate from your use over the last 12 full days, not a"
        " promise of your next bill."
    )
    for name, days, wait, note, want in (
        ("a reason", 12, None, own, [f"{rest} {own}."]),
        ("no reason given", 12, None, None, [rest]),
        # Without a full day no plan has a cost, so that is the reason to give.
        ("no full day", 0, waiting, own, [f"{waiting}."]),
    ):
        figures = {"days_compared": days, "waiting_note": wait, "own_plan_note": note}
        await costs(page, compared("unknown", **figures, switch_would_save=None))
        check(f"lead-182 {name}", await plan_notes(page), want)


async def lead_220(page: Page) -> None:
    """Where a plan costs less but is not named the cheapest, the tab says why.

    The own plan cost 300 and the other 295. The sensor names another plan only for
    more than 2 %, here 6, so the row names the own plan beside a note of "5 less".
    """
    less = "The cheapest other plan would have cost 5 AUD less."
    why = "That is too little to switch for, so HECS still names your own plan."
    ask = "Ask the power company whether your home can have this plan"
    for name, plan, saves, note, want in (
        ("own plan", "Example plan", 5.0, None, f"{less} {why}"),
        ("another plan", "Synergy EV Add-On", 5.0, ask, f"{less} {ask}."),
        ("own plan is cheapest", "Example plan", 0.0, None, ""),
    ):
        figures = {"days_compared": 12, "switch_would_save": saves}
        await costs(page, compared(plan, **figures, switch_note=note))
        got = [r for r in await shown(page, ".metric") if r.startswith("Cheapest")]
        check(f"lead-220 {name}, row", got, [f"Cheapest power plan {plan}"])
        notes = [n.partition("next bill.")[2].strip() for n in await plan_notes(page)]
        check(f"lead-220 {name}, note", notes, [want])


async def cardsplan_09(page: Page) -> None:
    """One interval and one hour are not in the plural.

    An interval is five minutes: 12 are 1 hour, 1 is 0.08 hours, 13 are 1.08.
    """
    for count, hours, first, second in (
        (1, 0.08, "1 matched interval", "0.08 matched hours."),
        (12, 1.0, "12 matched intervals", "1 matched hour."),
        (13, 1.08, "13 matched intervals", "1.08 matched hours."),
        (24, 2.0, "24 matched intervals", "2 matched hours."),
    ):
        await costs(page, money(matched_intervals=count, hours=hours))
        rows = [r for r in await shown(page, "small") if "matched interval" in r]
        want = [f"{first} · 2 rejected. Fixed charges excluded."]
        check(f"cardsplan-09 {count} intervals", rows, want)
        note = " ".join(await shown(page, ".comparison-note"))
        check(f"cardsplan-09 {count} intervals, hours", second in note, True)
    await costs(page, money(matched_intervals=None, hours=None))
    rows = [r for r in await shown(page, "small") if "matched interval" in r]
    want = ["No matched intervals · 2 rejected. Fixed charges excluded."]
    check("cardsplan-09 no intervals", rows, want)


async def cardsplan_08(page: Page) -> None:
    """Times and numbers follow the clock and number style of the user's profile.

    10:07 in UTC is 18:07 in Perth, and 16:07 is seven minutes past midnight.
    """

    def home(utc: str) -> tuple[Any, States]:
        config, states = flowing(flow_solar_house="1234.5")
        config["entities"]["next_price_change"] = "sensor.example_next"
        states["sensor.example_next"] = (
            f"2031-06-04T{utc}:00+00:00",
            {"device_class": "timestamp"},
        )
        return config, states

    async def clock() -> str:
        """The time alone. The words for the day belong to the language."""
        text = " ".join(await shown(page, ".total.time b"))
        return " ".join(text.replace(",", " ").split()[3:]).removeprefix("at ")

    for name, utc, profile, want in (
        ("en", "10:07", {}, "06:07 PM"),
        ("en by language", "10:07", {"time_format": "language"}, "06:07 PM"),
        ("en, 24 hours", "10:07", {"time_format": "24"}, "18:07"),
        ("en, 24 hours, midnight", "16:07", {"time_format": "24"}, "00:07"),
        ("en-GB", "10:07", {"language": "en-GB"}, "18:07"),
        (
            "en-GB, 12 hours",
            "10:07",
            {"language": "en-GB", "time_format": "12"},
            "06:07 pm",
        ),
        (
            "en-GB, 12 hours, midnight",
            "16:07",
            {"language": "en-GB", "time_format": "12"},
            "12:07 am",
        ),
        # The browser of this check is American.
        (
            "en-GB, as the browser",
            "10:07",
            {"language": "en-GB", "time_format": "system"},
            "06:07 pm",
        ),
    ):
        await mount(page, *home(utc), **profile)
        check(f"cardsplan-08 clock, {name}", await clock(), want)

    for style, want in (
        ("", "1,234.5"),
        ("language", "1,234.5"),
        ("comma_decimal", "1,234.5"),
        ("decimal_comma", "1.234,5"),
        ("space_comma", "1 234,5"),
        ("quote_decimal", "1'234.5"),
        ("none", "1234.5"),
    ):
        profile = {"number_format": style} if style else {}
        await costs(page, money(), **profile)
        # Browsers write the Swiss separator as a straight or a curly apostrophe.
        bars = [b.replace("\u2019", "'") for b in await shown(page, ".barlabel")]
        name = style or "not set"
        check(f"cardsplan-08 number, {name}", bars[:1], [f"Metered {want} AUD"])
    for style, want in (("language", "1.234,5"), ("system", "1,234.5")):
        await costs(page, money(), language="de", number_format=style)
        bars = await shown(page, ".barlabel")
        check(f"cardsplan-08 number, de, {style}", bars[:1], [f"Metered {want} AUD"])

    # A change of one setting shows at once, also while every reading stays the same.
    await mount(page, *home("10:07"))
    before = {"language": "en", "time_format": "language", "number_format": "language"}
    await page.evaluate("restyle", before)
    await page.evaluate("restyle", {**before, "time_format": "24"})
    check("cardsplan-08 clock changed", await clock(), "18:07")
    # 1234.5 kW to the home, 0.71 to the battery and 1.02 to the grid: 1236.23.
    check("cardsplan-08 power", await shown(page, ".origin"), ["Solar 1,236.23 kW"])
    after = {**before, "time_format": "24", "number_format": "decimal_comma"}
    await page.evaluate("restyle", after)
    check(
        "cardsplan-08 number changed",
        await shown(page, ".origin"),
        ["Solar 1.236,23 kW"],
    )


def level_lost(level: float | None, *, battery: bool = True) -> tuple[Any, States]:
    """A plan of two slots. Without a level, no figure that rests on it is given."""
    lost = level is None
    slot = {
        "action": "self_use",
        "battery": level,
        "solar": 1.5,
        "house": 0.62,
        "cars_and_loads": 0.0,
        "grid_in": 0.0,
        "grid_out": 0.88,
        "price": 0.3125,
    }
    plan = [
        {
            **slot,
            "start": "2031-06-04T10:00+08:00",
            "end": "2031-06-04T10:30+08:00",
        },
        {
            **slot,
            "start": "2031-06-04T10:30+08:00",
            "end": "2031-06-04T11:00+08:00",
            "price": 0.28,
        },
    ]
    states = running(
        plan=plan,
        energy_cost=None if lost else 0.11,
        wear_cost=None if lost else 0.0,
        discharged_kwh=None if lost else 0.0,
        target_soc=None,
        peak_protection={
            "target_soc": 62.0,
            "projected_soc": level,
            "by": "2031-06-04T18:00+08:00",
        }
        if battery
        else None,
    )
    config = energy(states, battery=battery)
    if battery:
        config["entities"] |= {
            "level": "sensor.example_level",
            "stored_value": "sensor.example_stored",
        }
        config["groups"][0]["items"] = [{"key": "stored_value"}]
        text = "unavailable" if lost else str(level)
        states["sensor.example_level"] = (text, {"unit_of_measurement": "%"})
        text = "unknown" if lost else "1.2"
        money = {"unit_of_measurement": "AUD", "friendly_name": "HECS Stored value"}
        states["sensor.example_stored"] = (text, money)
    if lost and battery:
        states["sensor.example_plan_cost"] = ("unknown", {"unit_of_measurement": "AUD"})
    return config, states


async def cardsplan_01(page: Page) -> None:
    """While the battery level is not known, no figure that rests on it is shown.

    A level of 0 % is a reading. A home with no battery is told nothing about one.
    """
    guess = (
        "Battery level not known. The battery part of this plan is only a guess"
        " until HECS can read the level."
    )
    for name, home, level, hints, table, cost, stored, peak in (
        (
            "level lost",
            level_lost(None),
            ["Unavailable"],
            [guess],
            ["Battery at end Unavailable"],
            "Estimated plan cost, with any battery wear Unavailable",
            ["Stored value Unavailable"],
            0,
        ),
        (
            "empty battery",
            level_lost(0),
            ["0 %"],
            [],
            ["Battery at end 0 %"],
            "Estimated plan cost 0.11 AUD",
            ["Stored value 1.2 AUD"],
            1,
        ),
        (
            "no battery",
            level_lost(None, battery=False),
            [],
            [],
            [],
            "Estimated plan cost 0.11 AUD",
            [],
            0,
        ),
    ):
        await mount(page, *home)
        # The level is the only reading of this home under Power now.
        check(f"cardsplan-01 {name}, level", await shown(page, ".readings b"), level)
        check(f"cardsplan-01 {name}, hint", await shown(page, "small.hint"), hints)
        got = [t for t in await shown(page, "summary") if t.startswith("Peak")]
        check(f"cardsplan-01 {name}, peak", len(got), peak)
        for fold in await page.locator("hecs-overview summary").all():
            if await fold.is_visible():
                await fold.click()
        rows = await shown(page, ".metric")
        check(f"cardsplan-01 {name}, cost", [r for r in rows if "cost" in r], [cost])
        got = [r for r in rows if r.startswith("Stored")]
        check(f"cardsplan-01 {name}, stored value", got, stored)
        for price in ("0.3125", "0.28"):
            want = [
                f"Buy price {price} AUD/kWh",
                *table,
                "Solar 1.5 kW",
                "Home 0.62 kW",
                "Cars and flexible loads 0 kW",
                "Grid import 0 kW",
                "Grid export 0.88 kW",
            ]
            got = await shown(page, "tr")
            check(f"cardsplan-01 {name}, slot at {price}", got, want)
            await page.locator("hecs-overview [aria-label='Next interval']").click(
                force=True
            )
        # Also not in a hidden part, a label or a title.
        page_text = await page.evaluate(
            "document.querySelector('hecs-overview').shadowRoot.innerHTML"
        )
        bad = [w for w in ("NaN", "null", "undefined") if w in page_text]
        check(f"cardsplan-01 {name}, no code words", bad, [])


def one_slot(price: float) -> tuple[Any, States]:
    """A plan of one slot at this price."""
    config, states = level_lost(50)
    why = states["sensor.example_why"][1]
    why["plan"] = [{**why["plan"][0], "price": price}]
    return config, states


async def lead_80(page: Page) -> None:
    """A figure that rounds to zero has no minus sign, and a real credit keeps it.

    A price has four decimals: -0.00004 rounds to 0, and -0.00006 to -0.0001.
    """
    for name, price, profile, want in (
        ("minus zero", -0.0, {}, "0"),
        ("a sliver below zero", -0.00004, {}, "0"),
        ("a sliver above zero", 0.00004, {}, "0"),
        ("the smallest credit", -0.00006, {}, "-0.0001"),
        ("a credit", -0.05, {}, "-0.05"),
        ("a large credit", -1234.5, {}, "-1,234.5"),
        ("a price", 0.05, {}, "0.05"),
        ("a sliver, comma", -0.00004, {"number_format": "decimal_comma"}, "0"),
        ("a credit, comma", -0.05, {"number_format": "decimal_comma"}, "-0,05"),
        # Swedish writes the minus with a character of its own.
        ("a sliver, Swedish", -0.00004, {"language": "sv"}, "0"),
        ("a credit, Swedish", -0.05, {"language": "sv"}, "\u22120,05"),
    ):
        await mount(page, *one_slot(price), **profile)
        summary = page.locator("hecs-overview summary")
        await summary.get_by_text("Inspect forecast intervals").click()
        # The table is filled just after it opens.
        await page.locator("hecs-overview tr").first.wait_for()
        got = [r for r in await shown(page, "tr") if r.startswith("Buy")]
        check(f"lead-80 price, {name}", got, [f"Buy price {want} AUD/kWh"])

    # The same rule for the money of the AI comparison, which can be a loss.
    for name, gross, want in (
        ("minus zero", -0.0, "0"),
        ("a loss", -0.12, "-0.12"),
        ("a saving", 0.12, "0.12"),
    ):
        usage = {"calls": 1, "call_limit": 10}
        lines = await ai_lines(page, usage=usage, gross_modelled_saving=gross)
        got = [t for t in lines if "Modelled difference" in t]
        weight = "Current forecast weight 0%."
        full = f"{weight} Modelled difference before fees {want} AUD."
        check(f"lead-80 AI comparison, {name}", got, [full])


async def ai_lines(page: Page, **figures: Any) -> list[str]:
    """The small print of the AI comparison on the Control tab."""
    states = running()
    config = energy(states)
    config["entities"]["second_opinion"] = "sensor.example_opinion"
    config["groups"].append({"title": "Learning", "icon": "mdi:school", "items": []})
    states["sensor.example_opinion"] = (
        "Compare only",
        {"comparison_mode": "Compare only", "say_in_the_forecast": 0, **figures},
    )
    await mount(page, config, states)
    tabs = page.locator("hecs-overview nav button")
    await tabs.get_by_text("Control", exact=True).click()
    summary = page.locator("hecs-overview summary")
    await summary.get_by_text("Cost model and requests").click()
    lines = await shown(page, "small, p")
    await tabs.get_by_text("Now", exact=True).click()
    return lines


async def lead_185(page: Page) -> None:
    """A count of AI requests that is not known is not shown as a number."""
    unknown = "The number of requests this month is not known."
    limit = "Estimated limit 1 AUD."
    for name, calls, cost, want in (
        # What the sensor gives while the saved count is damaged.
        ("damaged count", None, None, f"{unknown} Provider fees unknown. {limit}"),
        (
            "none yet",
            0,
            0.0,
            f"0 of 31 scheduled requests this month. Estimated cost 0 AUD. {limit}",
        ),
        (
            "some",
            10,
            0.2,
            f"10 of 31 scheduled requests this month. Estimated cost 0.2 AUD. {limit}",
        ),
    ):
        usage: dict[str, float | None] = {"calls": calls, "call_limit": 31}
        usage |= {"estimated_cost": cost, "cost_limit": 1}
        got = [t for t in await ai_lines(page, usage=usage) if "this month" in t]
        check(f"lead-185 {name}", got, [want])


async def cards_03(page: Page) -> None:
    """An old plan may also mean that the clock of this device is wrong.

    The age is the time of this device less the time of the plan in Home Assistant.
    """
    looks = "Plan data looks over 15 minutes old."
    act = "Check HECS and the clock on this device before acting."
    for minutes, want in ((0, []), (14, []), (16, [f"{looks} {act}"])):
        states = running()
        await mount(page, energy(states), states, minutes)
        check(f"cards-03 {minutes} minutes", await shown(page, ".warn p"), want)


# What Home Assistant does at its start: the page gets another list of cards.
REPLACE = """() => {
    const native = window.customElements, cards = new Map();
    window.defined = [];
    Object.defineProperty(window, "customElements", {configurable:true, value:{
        get: tag => cards.get(tag),
        define: (tag, card) => {
            if (cards.has(tag)) throw Error(tag + " is already registered");
            cards.set(tag, card);
            defined.push(tag);
            if (!native.get(tag)) native.define(tag, card);
        },
    }});
}"""


async def cards_09(page: Page) -> None:
    """The card is there however long Home Assistant takes to start.

    The first 80 looks take 5.25 s and then 30 s, so 35.25 s in all.
    """
    browser = page.context.browser
    assert browser is not None
    helpers = "() => { window.loadCardHelpers = async () => ({}); }"
    shell = """() => {
        const app = document.createElement("home-assistant");
        app.hass = {};
        document.body.append(app);
    }"""
    for name, seconds, start in (
        ("5 s", 5, helpers),
        ("34 s", 34, helpers),
        ("40 s", 40, helpers),
        ("40 s, by its state", 40, shell),
        ("10 minutes", 600, helpers),
    ):
        slow = await browser.new_page(offline=True, service_workers="block")
        errors: list[str] = []

        def record_error(err: Error, *, seen: list[str] = errors) -> None:
            seen.append(str(err))

        slow.on("pageerror", record_error)
        await slow.clock.install()
        await slow.set_content('<!doctype html><html lang="en"><body></body></html>')
        await slow.add_script_tag(
            content=MODULE.with_name("overview.js").read_text(encoding="utf-8"),
            type="module",
        )
        await slow.clock.run_for(seconds * 1000)
        await slow.evaluate(REPLACE)
        await slow.evaluate(start)
        # Once is enough, also when much more time goes by.
        for wait in (1000, 60000):
            await slow.clock.run_for(wait)
            got = await slow.evaluate("defined")
            check(f"cards-09 {name}, {wait} ms later", got, ["hecs-overview"])
        check(f"cards-09 {name}, script errors", errors, [])
        await slow.close()

    # Where the page never says that it started, the card still comes.
    slow = await browser.new_page(offline=True, service_workers="block")
    await slow.clock.install()
    await slow.set_content('<!doctype html><html lang="en"><body></body></html>')
    await slow.evaluate(REPLACE)
    await slow.add_script_tag(
        content=MODULE.with_name("overview.js").read_text(encoding="utf-8"),
        type="module",
    )
    for seconds, want in ((30, []), (10, ["hecs-overview"]), (60, ["hecs-overview"])):
        await slow.clock.run_for(seconds * 1000)
        got = await slow.evaluate("defined")
        check(f"cards-09 no sign of a start, {seconds} s more", got, want)
    await slow.close()


PHASE_ID = "sensor.example_phases"


def phase_sample() -> tuple[Any, States]:
    """A synthetic meter and two single-phase cars, independent of live HA."""
    cfg = car_page()
    cfg["entities"]["phase_monitor"] = PHASE_ID
    states = car_states("control", "on")
    states[PHASE_ID] = (
        "L2 busiest",
        {
            "limit_a": 32,
            "busiest": 2,
            "observation_only": True,
            "phases": [
                {
                    "phase": n,
                    "amps": amps,
                    "volts": volts,
                    "power_kw": kw,
                    "status": "ok",
                    "age_s": 8,
                }
                for n, (amps, volts, kw) in enumerate(
                    [(9, 232, 2.04), (24, 230, 5.43), (6, 231, -1.34)], 1
                )
            ],
            "cars": [
                {
                    "name": "Hatchback",
                    "phases": 1,
                    "phase": 2,
                    "requested_a": 16,
                    "home_kw": 3.68,
                    "typical_kw": 3.62,
                    "minimum_kw": 1.38,
                    "reason": "Charging at home",
                    "plugged": True,
                    "charging": True,
                },
                {
                    "name": "Wagon",
                    "phases": 1,
                    "suggested_phase": 1,
                    "samples": 4,
                    "home_kw": 0,
                    "requested_a": None,
                    "minimum_kw": 1.38,
                    "reason": "Waiting for solar",
                    "wait_s": 90,
                    "charging": False,
                    "plugged": True,
                },
            ],
        },
    )
    return cfg, states


async def phase_monitor(page: Page) -> None:
    """Phase readings in Cars and Devices, including older or unavailable sites."""
    cfg, states = phase_sample()
    sensor, attrs = states[PHASE_ID]
    await mount(page, cfg, states)
    panel = page.locator("hecs-overview .phases")

    async def widths() -> list[float]:
        values: list[float] = await panel.locator(".fill").evaluate_all(
            "nodes => nodes.map(n => parseFloat(n.style.width))"
        )
        return values

    check("phase bars use one limit", await widths(), [28.125, 75, 18.75])
    check(
        "phase source sign",
        await shown(page, ".phase-row small"),
        ["232 V · +2.04 kW", "230 V · +5.43 kW", "231 V · -1.34 kW"],
    )
    check(
        "busiest phase",
        await shown(page, ".phase-row strong"),
        ["L1", "L2 · Busiest", "L3"],
    )
    check(
        "confirmed and inferred",
        await shown(page, ".phase-car .mapping"),
        ["L2 confirmed", "L1 suggested"],
    )
    check(
        "home power and requests",
        await shown(page, ".phase-car p"),
        ["16 A requested · 3.68 kW at home", "No amp request · 0 kW at home"],
    )
    check(
        "wait advisory",
        await shown(page, ".phase-car small"),
        ["Charging at home", "Waiting for solar · Suggested pause 90 s"],
    )
    await page.evaluate("""() => {
        document.addEventListener("hass-more-info", e => window.opened = e.detail.entityId,
                                  {once: true});
    }""")
    await panel.locator("button").press("Enter")
    check("meter keyboard drill-down", await page.evaluate("window.opened"), PHASE_ID)
    await panel.locator("summary").press("Enter")
    check(
        "inference sample count", "4 charging starts" in await panel.inner_text(), True
    )
    await page.set_viewport_size({"width": 320, "height": 780})
    await page.evaluate("""() => {
        const card = document.querySelector("hecs-overview");
        card.hass = {...card.ha, themes:{darkMode:true}};
    }""")
    check(
        "dark monitor at phone width",
        await panel.evaluate(
            "p => p.getRootNode().host.hasAttribute('dark') && p.scrollWidth <= p.clientWidth"
        ),
        True,
    )
    await page.evaluate("""() => {
        const card = document.querySelector("hecs-overview");
        card.hass = {...card.ha, connected:false};
    }""")
    check("disconnect clears old phase bars", await widths(), [])
    check(
        "disconnect clears car evidence",
        "charging starts" in await panel.inner_text(),
        False,
    )
    check(
        "disclosure stays open",
        await panel.locator("details").get_attribute("open"),
        "",
    )
    attrs["phases"][1].update(status="stale", amps=None, power_kw=None)
    attrs["phases"][2]["amps"] = None
    attrs["limit_a"] = None
    await mount(page, cfg, states)
    check("no limit uses fresh maximum", await widths(), [100, 0, 0])
    check(
        "unknown is not zero",
        await shown(page, ".phase-value"),
        ["9 A", "Current stale", "Current unknown"],
    )
    check(
        "fresh volts remain visible when current is stale and watts are missing",
        await shown(page, ".phase-row small"),
        ["232 V · +2.04 kW", "230 V", "231 V · -1.34 kW"],
    )
    attrs["sample_time"] = "2000-01-01T00:00:00+00:00"
    await mount(page, cfg, states)
    check("frozen monitor clears current", await widths(), [])
    check("frozen monitor clears suggestions", await shown(page, ".mapping"), [])
    await page.clock.install()
    attrs["sample_time"] = await page.evaluate("new Date().toISOString()")
    await mount(page, cfg, states)
    check("fresh snapshot visible", await widths(), [100, 0, 0])
    await page.clock.fast_forward(121_000)
    check("no sensor updates for two minutes", await widths(), [])
    del attrs["sample_time"]
    attrs["limit_a"] = 8
    attrs["cars"] = []
    states = running() | {PHASE_ID: (sensor, attrs)}
    cfg = energy(states)
    cfg["entities"]["phase_monitor"] = PHASE_ID
    await mount(page, cfg, states)
    await page.get_by_role("button", name="Devices").click()
    check(
        "Devices with only phases", await shown(page, ".phases h2"), ["Phase monitor"]
    )
    check(
        "over limit labelled",
        await shown(page, ".phase-value"),
        ["9 A · Above limit", "Current stale", "Current unknown"],
    )
    check("limit bars bounded", await widths(), [100, 0, 0])
    for value in ["unavailable", "Not configured", None]:
        if value:
            states[PHASE_ID] = (value, attrs)
        else:
            states.pop(PHASE_ID)
        await mount(page, cfg, states)
        devices = page.get_by_role("button", name="Devices")
        check(
            f"Devices for {value}", await devices.count(), int(value == "unavailable")
        )
        if value == "unavailable":
            await devices.click()
            check("unavailable clears old watts", await widths(), [])


CHECKS = (
    lead_80,
    lead_185,
    cards_03,
    cards_09,
    cardsplan_01,
    cardsplan_02,
    cardshome_03,
    lead_162,
    lead_181,
    cardsplan_03,
    cardsplan_05,
    cardsplan_06,
    cardshome_05,
    cardsplan_10,
    cardshome_02,
    lead_125,
    lead_170,
    lead_182,
    lead_220,
    cardsplan_09,
    cardsplan_08,
    phase_monitor,
)


async def run(name: str, engine: Any, phase_image: Path | None = None) -> None:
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
        if phase_image and not FAILED:
            preview = await browser.new_page(
                offline=True,
                service_workers="block",
                reduced_motion="reduce",
                viewport={"width": 1060, "height": 880},
                device_scale_factor=2,
            )
            preview.on("pageerror", lambda err: errors.append(str(err)))
            preview.on("request", asked)
            await script(preview)
            await mount(preview, *phase_sample())
            await preview.add_style_tag(
                content="body{--primary-text-color:#172334;--primary-font-family:Roboto,Arial,sans-serif;background:#f9fafb;}"
            )
            await preview.locator("hecs-overview .phases").screenshot(path=phase_image)
        check(f"{name}, no script errors or requests", errors, [])
    finally:
        await browser.close()


async def main() -> int:
    """Run the requested engines. A missing browser is an error."""
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "webkit")
    parser.add_argument("--browser", choices=(*engines, "both"), default="chromium")
    parser.add_argument(
        "--phase-image", type=Path, help="Capture the synthetic phase monitor"
    )
    args = parser.parse_args()
    choice = args.browser
    async with async_playwright() as pw:
        for name in engines if choice == "both" else (choice,):
            await run(
                name,
                getattr(pw, name),
                args.phase_image if name == "chromium" or choice == "webkit" else None,
            )
    print(f"{len(FAILED)} checks failed" if FAILED else "HECS tab checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
