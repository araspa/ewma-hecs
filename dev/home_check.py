# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise the bundled HECS app and both child cards in offline Chromium.

    python dev/home_check.py

Uses Playwright, fake Home Assistant state and a local, deferred WebSocket stub.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from playwright.async_api import Browser, Locator, Page, async_playwright, expect
from power_flow_check import MODULE, ROOT, fixture, require


def sample() -> dict[str, Any]:
    """An existing thermostat, a private extra room and one car."""
    data = fixture("car", "hvac")
    power, ha = data["config"], data["hass"]
    car, climate = power["devices"]
    climate["climate"] = "climate.example_main"
    ha["config"]["unit_system"] = {"temperature": "°C"}
    ha["user"] = {"id": "example"}
    ids = {
        **power["entities"],
        "stage": "sensor.example_stage",
        "why": "sensor.example_why",
        "car_soc": car["soc"],
        "car_power": car["power"],
        "car_car_status": car["status"],
    }
    room = {
        "key": "room",
        "name": "Reading room",
        "kind": "hvac",
        "climate": "climate.example_room",
    }
    for entity, state, attrs in [
        (climate["climate"], "cool", {"current_temperature": 23}),
        (
            room["climate"],
            "heat",
            {"current_temperature": 19, "hvac_action": "heating"},
        ),
        (ids["stage"], "watching", {}),
        (ids["why"], "Checking the afternoon plan", {}),
    ]:
        ha["states"][entity] = {
            "entity_id": entity,
            "state": state,
            "attributes": attrs,
        }
    group = {"title": "Example car", "icon": "mdi:car-electric", "items": []}
    base = {
        "type": "custom:hecs-overview",
        "groups": [group],
        "entities": ids,
        "cars": ["car"],
        "solar": True,
        "battery": True,
    }
    return {
        "ha": ha,
        "layout": {
            "power": power,
            "energy": {**base, "page": "energy"},
            "compact": {**base, "page": "control"},
            "cars": {
                **base,
                "page": "cars",
                "groups": [group, {"title": "Charging", "items": []}],
            },
        },
        "extras": [
            room,
            {**room, "key": "same_room"},
            {**room, "climate": climate["climate"], "key": "existing_room"},
            {**room, "key": "same_meter", "power": car["power"], "climate": None},
            {**room, "climate": "climate.example_other"},
        ],
    }


CARDS = ("power-flow.js", "overview.js")
BLANK = (
    '<!doctype html><html lang="en"><meta charset="utf-8">'
    "<style>body{margin:0}</style><body></body></html>"
)
PAGES = ROOT / "dev/home_layouts.json"
# The readings of fixture() in power_flow_check.py, on the pages that HECS made.
SHOWN = {
    "everything": (
        "Solar 4.9 kW",
        "Grid Export 820 W",
        "Home 2.85 kW",
        "Battery 67% \u2193 1.23 kW",
        "Test car 53% 1.42 kW",
        "Second car Location unknown",
        "Cooling 23°C 610 W",
        "Tank No meter",
        "Dryer 100 W",
    ),
    "meter_only": ("Grid Import 2.85 kW", "Home 2.85 kW"),
    "watch_only": ("Solar 4.9 kW", "Home 2.85 kW", "Test car 53% 1.42 kW"),
}
ZERO = re.compile(r"(?<![\d.,])0(?:\.0+)? ?(?:k?Wh?|%)|[$]0(?:\.0+)?(?![\d.])")


async def prepare(page: Page, cards: tuple[str, ...] = CARDS) -> None:
    """Start the app before the nested card modules have registered."""
    await page.set_content(BLANK)
    await page.evaluate(
        """({ha, layout, extras}) => {
          window.loadCardHelpers = async () => ({});
          window.calls = [];
          window.operations = [];
          window.responses = [];
          window.layout = layout;
          window.extras = extras;
          window.config = {type:"custom:hecs-home"};
          window.ha = {...ha, connected:false,
            formatEntityState: s => s.state,
            callService: (...args) => operations.push(args),
            callWS: msg => {
              calls.push(msg);
              return new Promise((resolve,reject) => responses.push({resolve,reject}));
            }};
          window.update = (patch={}) => { app.hass = window.ha = {...ha, ...window.ha, ...patch}; };
        }""",
        sample(),
    )
    await script(page, "home.js")
    await page.evaluate("""() => {
        window.app = document.createElement("hecs-home");
        app.setConfig(config);
        // Lovelace sets this even outside the editor. It must remain a boolean.
        app.preview = false;
        document.body.append(app);
        update();
    }""")
    require(
        await page.evaluate("calls.length === 0"), "Requested a layout while offline"
    )
    await page.evaluate("""() => {
        update({connected:true});
        update();
        responses.shift().resolve(layout);
    }""")
    for name in cards:
        await script(page, name)


async def script(page: Page, name: str) -> None:
    """Inject one shipped module directly, with no server or external requests."""
    await page.add_script_tag(
        content=MODULE.with_name(name).read_text(encoding="utf-8"), type="module"
    )


async def exercise(page: Page, narrow: int = 860) -> None:
    """Check responsive layout, keyboard navigation, state updates and private extras."""
    app = page.locator("hecs-home")
    flow = app.locator("hecs-power-flow")
    overview = app.locator("hecs-overview")
    tabs = app.get_by_role("tab")
    await expect(tabs).to_have_text(["Overview", "Energy", "Cars"])
    await expect(overview.locator("main.compact")).to_be_visible()
    await expect(flow).to_be_visible()
    await expect(flow.locator("button[data-key]")).to_have_count(6)
    await page.evaluate("""() => {
        app.setConfig({...config,extras});
        app.setConfig({...config,extras});
        window.original = app.shadowRoot.querySelector('hecs-power-flow');
    }""")
    await expect(flow.locator("button[data-key]")).to_have_count(7)
    room = flow.locator('[data-key="room"]')
    await expect(room).to_contain_text("Heating")
    await expect(room).to_contain_text("19°C")
    require(
        await page.evaluate("layout.power.devices.length === 2"),
        "App changed the server layout",
    )
    for width in (280, 320, 390, 760, 900, 1280):
        await page.set_viewport_size({"width": width, "height": 1000})
        a, b = await flow.bounding_box(), await overview.bounding_box()
        if not a or not b:
            raise RuntimeError(f"Missing card at {width}px")
        wide = width > narrow
        require(
            (a["x"] + a["width"] <= b["x"] and abs(a["y"] - b["y"]) < 1)
            if wide
            else (a["y"] + a["height"] <= b["y"] and abs(a["x"] - b["x"]) < 1),
            f"Wrong reading order at {width}px",
        )
        require(
            await page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
            f"Horizontal overflow at {width}px",
        )
        print(width, "px", "side by side" if wide else "stacked", "without overflow")
    await page.set_viewport_size({"width": 320, "height": 900})
    await overview.get_by_role("button", name="Devices", exact=True).click()
    await page.evaluate("""() => {
        const id = layout.power.devices[0].soc;
        update({states:{...ha.states, [id]:{...ha.states[id],state:'72'}}});
        update({themes:{darkMode:true}});
    }""")
    await expect(flow.locator('[data-key="car"]')).to_contain_text("72%")
    await expect(app).to_have_attribute("dark", "")
    await expect(overview.get_by_role("region", name="Devices")).to_be_visible()
    require(
        await page.evaluate("original.isConnected && calls.length === 1"),
        "Routine update reloaded the dashboard",
    )
    await page.evaluate("""() => {
        update({connected:false});
        update({connected:true});
        responses.shift().resolve(structuredClone(layout));
    }""")
    await expect(overview.get_by_role("region", name="Devices")).to_be_visible()
    require(
        await page.evaluate("original.isConnected"), "Reconnection rebuilt the cards"
    )
    await tabs.first.press("ArrowRight")
    await expect(tabs.nth(1)).to_be_focused()
    await expect(
        overview.get_by_role("heading", name="Energy", exact=True)
    ).to_be_visible()
    await expect(flow).to_have_count(0)
    await tabs.nth(1).press("End")
    await expect(tabs.last).to_have_attribute("aria-selected", "true")
    await expect(overview.get_by_role("heading", name="Car charging")).to_be_visible()
    await expect(overview).to_have_count(1)
    await tabs.last.press("Home")
    await expect(flow).to_be_visible()
    await tabs.first.press("ArrowLeft")
    await expect(tabs.last).to_be_focused()
    print("Keyboard, lazy pages, duplicate rooms, live readings and reconnect passed")


async def recovery(page: Page) -> None:
    """Reject stale responses, suppress private errors and handle missing Cars."""
    await page.evaluate("""() => {
        update({user:{id:"next"}});
        update({user:{id:"current"}});
        responses.pop().resolve({...layout, cars:null});
        responses.shift().reject(new Error("private details"));
    }""")
    app = page.locator("hecs-home")
    tabs = app.get_by_role("tab")
    await expect(tabs).to_have_text(["Overview", "Energy"])
    await tabs.first.press("ArrowLeft")
    await expect(tabs.last).to_be_focused()
    await page.evaluate("""() => {
        update({connected:false});
        update({connected:true});
        responses.shift().reject(new Error("private details"));
    }""")
    retry = app.get_by_role("button", name="Try again")
    await expect(retry).to_be_visible()
    await expect(app).not_to_contain_text("private details")
    await page.evaluate("update()")
    require(await page.evaluate("responses.length === 0"), "Retried on state change")
    await retry.press("Enter")
    await page.evaluate("responses.shift().resolve({})")
    await expect(retry).to_be_visible()
    await retry.click()
    await page.evaluate("responses.shift().resolve(layout)")
    await expect(tabs).to_have_count(3)
    await expect(retry).to_be_hidden()
    await page.evaluate("""() => {
        update({connected:false});
        update({connected:true});
        app.remove();
        document.body.append(app);
        responses.pop().resolve({...layout,cars:null});
        responses.shift().resolve(layout);
    }""")
    await expect(tabs).to_have_count(2)
    require(
        await page.evaluate("""operations.length === 0 && responses.length === 0 &&
            calls.every(msg => JSON.stringify(msg) === '{"type":"hecs/home"}')"""),
        "Unexpected service call or request",
    )
    print("User changes, delayed responses, retries and no-car configuration passed")


async def turned_off(page: Page) -> None:
    """One turned off sensor may not take the other cards and pages with it."""
    app = page.locator("hecs-home")
    tabs = app.get_by_role("tab")
    flow = app.locator("hecs-power-flow")
    await tabs.first.click()
    # The first round is the control. It turns off a sensor the card can miss.
    for key, reason in (
        ("flow_solar_house", "Some flow readings are unavailable."),
        ("house_power", "House usage now"),
    ):
        await page.evaluate(
            """key => {
                const part = structuredClone(layout);
                for (const card of Object.values(part)) delete card.entities[key];
                update({connected:false});
                update({connected:true});
                responses.shift().resolve(part);
            }""",
            key,
        )
        await expect(flow.locator(".alert")).to_contain_text(reason)
        await expect(tabs).to_have_count(3)
        await expect(flow.locator('[data-key="car"]')).to_contain_text("1.42 kW")
        await expect(app.locator("hecs-overview main.compact")).to_be_visible()
        await tabs.nth(1).click()
        await expect(
            app.get_by_role("heading", name="Energy", exact=True)
        ).to_be_visible()
        await tabs.last.click()
        await expect(app.get_by_role("heading", name="Car charging")).to_be_visible()
        await tabs.first.click()
        await expect(flow).to_be_visible()
    print("A turned off Home sensor leaves the other cards working")


async def restart(page: Page) -> None:
    """An open tab must come back by itself after Home Assistant restarts."""
    app = page.locator("hecs-home")
    retry = app.get_by_role("button", name="Try again")
    await page.clock.install()
    await page.clock.pause_at(
        await page.evaluate("new Date(Date.now() + 1000).toISOString()")
    )

    async def waits(ms: int, requests: int, why: str) -> None:
        await page.clock.run_for(ms)
        found = await page.evaluate("responses.length")
        require(found == requests, f"{why}: {found} requests, not {requests}")

    # The connection returns before HECS has registered its command, then before
    # HECS has finished its own start.
    await page.evaluate("""() => {
        update({connected:false});
        update({connected:true});
        responses.shift().reject({code:"unknown_command"});
    }""")
    await expect(retry).to_be_visible()
    message = await app.get_by_role("status").text_content()
    await waits(4000, 0, "Asked again too soon")
    await waits(1500, 1, "Did not ask again after a restart")
    await expect(retry).to_be_visible()
    await expect(app.get_by_role("status")).to_have_text(message or "missing")
    await page.evaluate("responses.shift().reject({code:'not_running'})")
    await waits(9000, 0, "Did not slow down")
    await waits(1500, 1, "Gave up after one retry")
    await page.evaluate("responses.shift().resolve(layout)")
    await expect(app.get_by_role("tab")).to_have_count(3)
    await expect(retry).to_be_hidden()
    await expect(app.locator("hecs-power-flow")).to_be_visible()
    await waits(120_000, 0, "Kept asking after it loaded")

    # The button still asks at once, and leaves no second request behind it.
    # Nothing may ask while the connection is down or the tab is closed.
    for leave, back in (
        ("", "app.shadowRoot.querySelector('.notice button').click()"),
        ("update({connected:false})", "update({connected:true})"),
        ("app.remove()", "document.body.append(app)"),
    ):
        await page.evaluate("""() => {
            update({connected:false});
            update({connected:true});
            responses.shift().reject({code:"not_running"});
        }""")
        await expect(retry).to_be_visible()
        if leave:
            await page.evaluate(leave)
            await waits(120_000, 0, "Asked while away")
        await page.evaluate(back)
        await waits(0, 1, "Did not load on return")
        await page.evaluate("responses.shift().resolve(layout)")
        await expect(app.get_by_role("tab")).to_have_count(3)
        await waits(120_000, 0, "Kept asking after it returned")
    print("An open tab returns by itself after a restart")


async def options(page: Page) -> None:
    """An open tab must follow a change of the HECS options, and ask only then."""
    app = page.locator("hecs-home")
    tabs = app.get_by_role("tab")
    # Home Assistant marks the entities of an integration that stopped "restored".
    await page.evaluate("""() => {
        const all = {...ha.states};
        window.ids = [...new Set(Object.values(layout.compact.entities))];
        window.set = (gone, patch={state:"unavailable", attributes:{restored:true}}) =>
            update({states:{...all, ...Object.fromEntries(
                gone.map(id => [id, {...all[id], ...patch}]))}});
        window.original = app.shadowRoot.querySelector("hecs-power-flow");
        set([]);
    }""")

    async def waits(ms: int, requests: int, why: str) -> None:
        await page.clock.run_for(ms)
        found = await page.evaluate("responses.length")
        require(found == requests, f"{why}: {found} requests, not {requests}")

    # Readings that come and go are no reason to ask, and neither is a HECS that
    # is still away.
    await page.evaluate("set(ids, {state:'unavailable'})")
    await page.evaluate("set([])")
    await waits(120_000, 0, "Asked after a normal change of state")
    await page.evaluate("set(ids)")
    await waits(120_000, 0, "Asked while HECS was away")
    # The entities return one group at a time. HECS answers after the last one.
    for left in (3, 1):
        await page.evaluate("left => set(ids.slice(0, left))", left)
        await waits(1500, 0, "Asked before HECS had started")
    # The last one is a control that Watch only took away. It never returns.
    await waits(1500, 1, "Did not ask again after HECS had stopped and started")
    require(await page.evaluate("original.isConnected"), "The page went away meanwhile")
    await page.evaluate("responses.shift().resolve({...layout, cars:null})")
    await expect(tabs).to_have_count(2)
    await waits(120_000, 0, "Kept asking after the new page")

    # The same page again is not rebuilt.
    await page.evaluate("""() => {
        original = app.shadowRoot.querySelector("hecs-power-flow");
        set(ids);
        set([]);
    }""")
    await waits(3000, 1, "Did not ask after a second stop")
    await page.evaluate("responses.shift().resolve({...layout, cars:null})")
    await waits(120_000, 0, "Kept asking after the same page")
    require(await page.evaluate("original.isConnected"), "Rebuilt the same page")
    print("An open tab follows a change of the HECS options")


async def half_loaded(browser: Browser) -> None:
    """A missing HECS file needs a refresh. Asking the integration cannot help."""
    for cards in (CARDS, ("power-flow.js",), ("overview.js",)):
        page = await browser.new_page(offline=True, service_workers="block")
        page.set_default_timeout(5000)
        await page.clock.install()
        await prepare(page, cards)
        app = page.locator("hecs-home")
        words = app.get_by_role("status")
        whole = cards == CARDS
        if whole:
            # The control: every file is there, and HECS itself does not answer.
            await page.evaluate("""() => {
                update({connected:false});
                update({user:{id:"next"}, connected:true});
            }""")
        await page.clock.run_for(15_100)
        await expect(words).to_have_text(
            "HECS could not load. Check the integration and try again."
            if whole
            else "HECS could not load all its parts. Refresh this page. "
            "In the phone app, close the app and open it again."
        )
        await expect(app.get_by_role("button")).to_have_text(
            "Try again" if whole else "Refresh"
        )
        if cards == ("overview.js",):
            # A file that was only slow still completes the tab by itself.
            await script(page, "power-flow.js")
            await page.clock.run_for(5100)
            await page.evaluate("responses.shift().resolve(layout)")
            await expect(app.get_by_role("tab")).to_have_count(3)
            await expect(words).to_be_hidden()
        elif not whole:
            await page.evaluate("window.before = true")
            await app.get_by_role("button", name="Refresh").click()
            await page.wait_for_function("() => !window.before")
        await page.close()
    print("A missing HECS file asks for a refresh")


async def slow_start(browser: Browser) -> None:
    """The HECS tab opens however long Home Assistant takes to start."""
    for seconds in (5, 40, 120):
        page = await browser.new_page(offline=True, service_workers="block")
        page.set_default_timeout(5000)
        errors: list[str] = []
        page.on("pageerror", lambda err, found=errors: found.append(str(err)))
        await page.clock.install()
        await page.set_content(BLANK)
        await script(page, "home.js")
        await page.clock.run_for(seconds * 1000)
        require(
            await page.evaluate("!!customElements.get('hecs-home')") == (seconds > 35),
            f"Wrong card list {seconds} s after a load without Home Assistant",
        )
        # At its start the frontend can put its own register of cards over the
        # browser's. Cards from before that are then unknown to it.
        await page.evaluate(
            """({ha, layout}) => {
            const native = customElements, cards = new Map();
            Object.defineProperty(window, "customElements", {configurable:true, value:{
                get: tag => cards.get(tag),
                define: (tag, card) => {
                    if (cards.has(tag)) throw Error(tag + " is already registered");
                    cards.set(tag, card);
                    if (!native.get(tag)) native.define(tag, card);
                },
                whenDefined: tag => native.whenDefined(tag)}});
            const shell = document.createElement("home-assistant");
            shell.hass = {...ha, connected:true, formatEntityState: s => s.state,
                callWS: async () => layout};
            document.body.append(shell);
        }""",
            sample(),
        )
        # Long enough for the longest wait, and to see a second registration.
        await page.clock.run_for(3000)
        require(
            await page.evaluate("!!customElements.get('hecs-home')"),
            f"No HECS tab when Home Assistant starts after {seconds} s",
        )
        for name in CARDS:
            await script(page, name)
        await page.evaluate("""() => {
            const app = document.createElement("hecs-home");
            app.setConfig({type:"custom:hecs-home"});
            document.body.append(app);
            app.hass = document.querySelector("home-assistant").hass;
        }""")
        await expect(page.locator("hecs-home").get_by_role("tab")).to_have_count(3)
        require(not errors, f"Browser errors: {errors}")
        await page.close()
    print("The HECS tab opens after a slow start of Home Assistant")


def example(name: str, page: dict[str, Any]) -> dict[str, Any]:
    """Give the entities of a page that HECS made the readings of the fixture."""
    power = page["power"]
    kinds = [device["kind"] for device in power["devices"]]
    data = fixture(*kinds, solar=power["solar"], battery=power["battery"])
    known, ha = data["hass"]["states"], data["hass"]
    states: dict[str, Any] = {}

    def read(target: str, source: str) -> None:
        states[target] = {**known[source], "entity_id": target}

    for key, source in data["config"]["entities"].items():
        if target := power["entities"].get(key):
            read(target, source)
    for device, old in zip(power["devices"], data["config"]["devices"], strict=True):
        for field in ("power", "soc", "plugged", "status", "tracker", "temperature"):
            if field in device and field in old:
                read(device[field], old[field])
        if "home_power" in device:
            # The car charges at home, so HECS reports what the meter says.
            read(device["home_power"], old["power"])
    ha["states"] = states
    ha["user"] = {"id": name}
    return ha


async def visible_words(app: Locator) -> str:
    """Every visible word, also inside the cards."""
    return await app.evaluate("""app => {
        const read = node => node.nodeType === Node.TEXT_NODE ? node.data.trim()
            : node.nodeName === "STYLE" ||
                (node instanceof Element && !node.checkVisibility()) ? ""
            : [...(node.shadowRoot || node).childNodes].map(read)
                .filter(Boolean).join(" ");
        return read(app);
    }""")


async def made_by_hecs(browser: Browser) -> None:
    """Open the pages that dashboard.py made, without and then with readings.

    tests/ha/test_dashboard_tab_follows_home.py fails when the saved pages are not what HECS
    makes today, and says how to save them again.
    """
    pages = json.loads(PAGES.read_text(encoding="utf-8"))
    for name, parts in SHOWN.items():
        saved = pages[name]
        page = await browser.new_page(offline=True, service_workers="block")
        page.set_default_timeout(5000)
        errors: list[str] = []
        page.on("pageerror", lambda err, found=errors: found.append(str(err)))
        await page.set_content(BLANK)
        # Home Assistant's own cards are empty boxes here.
        await page.evaluate("""() => {
            const createCardElement = () => document.createElement("div");
            window.loadCardHelpers = async () => ({createCardElement});
        }""")
        for module in ("home.js", *CARDS):
            await script(page, module)
        await page.evaluate(
            """({ha, layout}) => {
                window.missing = new Set();
                const watch = card => ({...card, entities: new Proxy(card.entities, {
                    get: (all, key) => {
                        if (typeof key === "string" && !(key in all) && key !== "toJSON")
                            missing.add(key);
                        return all[key];
                    }})});
                const made = {power: watch(layout.power),
                    compact: watch(layout.compact),
                    energy: watch({...layout.compact, page:"energy"}),
                    cars: layout.cars && watch(layout.cars)};
                window.readings = ha.states;
                const ids = JSON.stringify(layout).match(/"[a-z_]+\\.[a-z0-9_]+"/g);
                const unknown = Object.fromEntries(ids.map(JSON.parse).map(id =>
                    [id, {entity_id:id, state:"unknown", attributes:{}}]));
                window.ha = {...ha, states:unknown, formatEntityState: s => s.state,
                    callWS: async () => made};
                window.app = document.createElement("hecs-home");
                app.setConfig({type:"custom:hecs-home"});
                document.body.append(app);
                app.hass = window.ha;
            }""",
            {"ha": example(name, saved), "layout": saved},
        )
        app = page.locator("hecs-home")
        flow = app.locator("hecs-power-flow")
        tabs = app.get_by_role("tab")
        await expect(tabs).to_have_text(
            ["Overview", "Energy", *(["Cars"] if saved["cars"] else [])]
        )
        for known in (False, True):
            if known:
                await page.evaluate("""() => {
                    ha = {...ha, states:{...ha.states, ...readings}};
                    app.hass = ha;
                }""")
            for tab in await tabs.all():
                await tab.click()
                views = app.locator("hecs-overview nav button")
                for number in range(await views.count()):
                    await views.nth(number).click()
                    text = await visible_words(app)
                    where = f"{name}, {await tab.text_content()}, view {number}"
                    require("could not load" not in text, f"Did not load: {where}")
                    if not known and (zero := ZERO.search(text)):
                        raise RuntimeError(f"Unknown shown as {zero[0]!r}: {where}")
            await tabs.first.click()
        shown = await visible_words(flow)
        for part in parts:
            require(part in shown, f"{part!r} is not on the diagram of {name}: {shown}")
        if name == "everything":
            # Every name that a card asks for is one that HECS gives. The second car
            # has no readings. This example has no AI task or phase current sensors.
            absent = {
                key
                for key in await page.evaluate("[...missing]")
                if key not in ("second_opinion", "phase_monitor")
                and not key.startswith("other_")
            }
            # The overview finds the groups of a page by their icons.
            source = MODULE.with_name("overview.js").read_text(encoding="utf-8")
            absent |= set(re.findall(r'(?:mdi:|group\(")([a-z][a-z-]+)', source)) - {
                group["icon"].removeprefix("mdi:")
                for group in saved["compact"]["groups"]
            }
            require(not absent, f"HECS does not make what the cards read: {absent}")
        require(not errors, f"Browser errors: {errors}")
        await page.close()
    print("The cards open the pages that HECS makes")


async def older_safari(browser: Browser) -> None:
    """An iPad on iPadOS 15 or 16.3 cannot make a style sheet in a script."""
    page = await browser.new_page(
        offline=True,
        service_workers="block",
        reduced_motion="reduce",
        viewport={"width": 390, "height": 844},
    )
    page.set_default_timeout(5000)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    await page.goto("about:blank")
    await page.evaluate("""() => {
        CSS.supports = (name, value) => !/container|color-mix/.test(name + value);
        window.CSSStyleSheet = function () { throw new TypeError("Illegal constructor"); };
        delete Document.prototype.adoptedStyleSheets;
        delete ShadowRoot.prototype.adoptedStyleSheets;
    }""")
    await prepare(page)
    # The screen's width stands in for the card's, so the limit leaves room for a sidebar.
    await exercise(page, narrow=1200)
    styled: dict[str, str] = {}
    for tab in await page.locator("hecs-home").get_by_role("tab").all():
        await tab.click()
        styled |= await page.evaluate("""() => {
          const all = root => [...root.querySelectorAll("*")].flatMap(
            e => e.shadowRoot ? [e, ...all(e.shadowRoot)] : [e]);
          const parts = {"hecs-home": "nav", "hecs-power-flow": ".map",
            "hecs-overview": ".track"};
          return Object.fromEntries(all(document).filter(e => parts[e.localName]).map(e => {
            const one = e.shadowRoot.querySelector(parts[e.localName]);
            const text = e.shadowRoot.querySelector("style")?.textContent;
            const old = text && !/cq[iw]|@container|color-mix/.test(text);
            if (one?.matches(".track")) window.track = getComputedStyle(one).backgroundColor;
            return [e.localName, old && one && getComputedStyle(one).display];
          }));
        }""")
    wanted = {"hecs-home": "flex", "hecs-power-flow": "grid", "hecs-overview": "block"}
    require(styled == wanted, f"Cards without a style on an older Safari: {styled}")
    await page.locator("hecs-home").get_by_role("tab").first.click()
    phone = await page.evaluate("""() => {
      const home = document.querySelector("hecs-home").shadowRoot;
      const flow = [...home.querySelectorAll("*")].find(
        e => e.localName === "hecs-power-flow").shadowRoot;
      const style = (root, part) => getComputedStyle(root.querySelector(part));
      return [style(home, ".overview").gridTemplateColumns.split(" ").length,
        style(flow, ".node[data-key=home] .ring").backgroundColor, window.track];
    }""")
    require(phone[0] == 1, f"{phone[0]} columns on a phone with an older Safari")
    require(phone[1] != "rgba(0, 0, 0, 0)", "Lines show through the home circle")
    require(phone[2] == "rgba(136, 136, 136, 0.4)", f"The track of a bar is {phone[2]}")
    require(not errors, f"Browser errors: {errors}")
    await page.close()
    print("Every HECS card works on an older Safari")


async def support_download(browser: Browser) -> None:
    """Exercise report download and discard stale results without any live APIs."""
    page = await browser.new_page(
        viewport={"width": 320, "height": 850}, offline=True, service_workers="block"
    )
    page.set_default_timeout(6000)
    try:
        await prepare(page)
        card = page.locator("hecs-home")
        summary = card.locator(".support summary")
        await expect(summary).to_be_hidden()
        await page.evaluate("app.preview = true")
        await page.evaluate("update({user:{...ha.user,is_admin:true}})")
        await summary.click()
        button = card.get_by_role("button", name="Prepare support report")
        await expect(button).to_be_visible()
        await page.evaluate("""() => {
          window.reportData={schema:"hecs-support/1",log:{warnings:[]},note:"<img src=bad>"};
          window.sent=[];
          update({callWS:m=>{sent.push(m);return Promise.resolve(reportData);}});
        }""")
        await button.focus()
        await page.keyboard.press("Enter")
        link = card.get_by_role("link", name="Download JSON")
        await expect(link).to_be_visible()
        await expect(card.locator(".support img")).to_have_count(0)
        preview = card.locator(".support textarea")
        require(
            json.loads(await preview.input_value())["schema"] == "hecs-support/1",
            "Missing preview",
        )
        require(
            await page.evaluate(
                "sent.length===1 && sent[0].type==='hecs/support' && !operations.length"
            ),
            "Unexpected service calls",
        )
        require(
            await card.evaluate(
                "el=>el.shadowRoot.querySelector('.support').scrollWidth<=el.clientWidth+1"
            ),
            "Narrow support report overflow",
        )
        async with page.expect_download() as download:
            await link.click()
        file = await download.value
        require(file.suggested_filename == "hecs-support.json", "Unexpected filename")
        path = await file.path()
        require(
            path
            and json.loads(path.read_text(encoding="utf-8"))
            == await page.evaluate("reportData"),
            "Download differs",
        )
        await file.delete()
        await summary.click()
        await expect(preview).to_have_value("")
        await summary.click()
        await page.evaluate(
            "update({callWS:()=>Promise.reject(new Error('private detail'))})"
        )
        await button.click()
        await expect(card.locator(".support [role=status]")).to_contain_text(
            "try again"
        )
        await expect(link).to_be_hidden()
        await page.evaluate("update({callWS:()=>new Promise(done=>window.reply=done)})")
        await button.click()
        await page.evaluate(
            "() => {update({user:{...ha.user,is_admin:false}});reply(reportData);}"
        )
        await expect(summary).to_be_hidden()
        await expect(preview).to_have_value("")
        require(
            not await card.locator(".support a").get_attribute("href"),
            "Stale download retained",
        )
        print(
            "Admin JSON, preview, mobile layout, retry and discarded late response passed"
        )
    finally:
        await page.close()


async def main() -> None:
    """Run without HA or network access."""
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(
                offline=True, service_workers="block", reduced_motion="reduce"
            )
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda _: errors.append("Unexpected network request"))
            await prepare(page)
            await exercise(page)
            await recovery(page)
            await turned_off(page)
            await restart(page)
            await options(page)
            require(not errors, f"Browser errors: {errors}")
            await support_download(browser)
            await older_safari(browser)
            await half_loaded(browser)
            await slow_start(browser)
            await made_by_hecs(browser)
        finally:
            await browser.close()
    print("HECS home passed in offline Chromium")


if __name__ == "__main__":
    asyncio.run(main())
