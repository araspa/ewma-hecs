# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Smoke-test Power now and HECS on mobile using local modules and simulated HA.

    python -m playwright install --with-deps chromium webkit
    python dev/mobile_check.py --browser both

All URLs are intercepted. This checks real card registration and rendering in
mobile browser engines, not the native Companion app or a live HA frontend.
A hand-written stand-in puts each card on the page the way Home Assistant does,
with the error card a person would see. It is not Home Assistant's own code.

To try an open page across an update, give the card script of the last release:

    git show v2.1.10:custom_components/hecs/power-flow.js > old.js
    python dev/mobile_check.py --previous old.js
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from home_check import sample
from playwright.async_api import Browser, Page, Route, async_playwright, expect
from power_flow_check import MODULE, POWER, check_layout, node, require, watts

ROOT = "https://hecs.invalid"
VIEW = ROOT + "/lovelace/power-now"
VERSION = json.loads(MODULE.with_name("manifest.json").read_text(encoding="utf-8"))[
    "version"
]
ASSETS = {
    name: f"{ROOT}/hecs-assets/{name}.js?v={VERSION}"
    for name in ("overview", "home", "power-flow")
}
LABELS = {
    "solar": "Solar",
    "grid": "Grid",
    "home": "Home",
    "battery": "Battery",
    "car": "Electric car",
    "hvac": "Cooling",
}
ERROR = re.compile(
    r"configuration error|custom element (?:does not|doesn't) exist|HECS could not load",
    re.I,
)

# Home Assistant asks a card to take its layout, then gives it the readings. A
# card that refuses either becomes an error card. A card whose script is missing
# gets one that stays hidden for two seconds and goes when the script arrives.
HOST = """() => {
  const failed = message => {
    const card = document.createElement("hui-error-card");
    card.style.display = "block";
    card.textContent = "Configuration error: " + message;
    return card;
  };
  const freeze = value => {
    if (value && typeof value === "object") Object.values(Object.freeze(value)).forEach(freeze);
    return value;
  };
  window.host = (layout, ha) => {
    const config = freeze(structuredClone(layout));
    const slot = document.createElement("div");
    const create = () => {
      const tag = config.type.slice("custom:".length);
      if (customElements.get(tag)) {
        try {
          const card = document.createElement(tag);
          card.setConfig(config);
          return card;
        } catch (err) { return failed(err.message); }
      }
      const card = failed("Custom element doesn't exist: " + tag);
      card.style.display = "none";
      const timer = setTimeout(() => { card.style.display = "block"; }, 2000);
      customElements.whenDefined(tag).then(() => {
        clearTimeout(timer);
        if (slot.firstChild === card) load();
      });
      return card;
    };
    const load = () => { slot.replaceChildren(create()); slot.update(ha); };
    slot.update = next => {
      ha = next;
      try { slot.firstChild.hass = ha; }
      catch (err) { slot.replaceChildren(failed(err.message)); }
    };
    load();
    return slot;
  };
}"""

# At its start the frontend can put its own register of cards over the browser's.
# Cards from before that are then unknown to it, until a script registers again.
REGISTER = """() => {
  const native = window.customElements, cards = new Map(), waiting = new Map();
  Object.defineProperty(window, "customElements", {configurable: true, value: {
    get: tag => cards.get(tag),
    define: (tag, card) => {
      if (cards.has(tag)) throw Error(tag + " is already registered");
      cards.set(tag, card);
      if (!native.get(tag)) native.define(tag, card);
      waiting.get(tag)?.forEach(done => done(card));
    },
    whenDefined: tag => new Promise(done => cards.has(tag) ? done(cards.get(tag))
      : waiting.set(tag, [...waiting.get(tag) || [], done])),
  }});
}"""


@dataclass
class Phone:
    """One open page, with what it asked for and what went wrong in it."""

    page: Page
    scripts: dict[str, str]
    errors: list[str] = field(default_factory=list)
    fetched: list[str] = field(default_factory=list)


@asynccontextmanager
async def phone(browser: Browser, width: int) -> AsyncIterator[Phone]:
    """Open an empty Home Assistant page at phone size, with no network behind it."""
    context = await browser.new_context(
        viewport={"width": width, "height": 844},
        device_scale_factor=3,
        is_mobile=True,
        has_touch=True,
        reduced_motion="reduce",
        offline=True,
        service_workers="block",
    )
    scripts = {
        url: MODULE.with_name(name + ".js").read_text(encoding="utf-8")
        for name, url in ASSETS.items()
    }

    async def local(route: Route) -> None:
        url = route.request.url
        if url == VIEW:
            await route.fulfill(
                content_type="text/html",
                body='<!doctype html><html lang="en"><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                "<style>body{margin:0}home-assistant{display:block}</style>"
                "<body><h1>Power now</h1><home-assistant></home-assistant></body></html>",
            )
        elif url in scripts:
            seen.fetched.append(url)
            await route.fulfill(content_type="text/javascript", body=scripts[url])
        else:
            seen.errors.append(f"Unexpected URL {url}")
            await route.abort()

    try:
        await context.route("**/*", local)
        page = await context.new_page()
        seen = Phone(page, scripts)
        page.set_default_timeout(8000)
        page.on("pageerror", lambda exc: seen.errors.append(str(exc)))
        page.on(
            "console",
            lambda msg: seen.errors.append(msg.text) if msg.type == "error" else None,
        )
        await page.goto(VIEW)
        yield seen
        require(not seen.errors, f"Mobile browser errors: {seen.errors}")
    finally:
        await context.close()


async def modules(page: Page, *names: str) -> None:
    """Use browser module loading, including URL caching and registration timing."""
    await page.evaluate(
        "async urls => { await Promise.all(urls.map(url => import(url))); }",
        [ASSETS[name] for name in names],
    )


async def registered(page: Page, *names: str) -> None:
    """Fail on absent or partially registered cards rather than waiting forever."""
    await page.wait_for_function(
        "names => names.every(name => customElements.get('hecs-' + name)?.prototype.setConfig)",
        arg=list(names),
    )


async def connect(page: Page) -> None:
    """Supply synthetic state and a read-only layout response to the real cards."""
    await page.evaluate(HOST)
    await page.evaluate(
        """({ha, layout}) => {
          const shell = document.querySelector("home-assistant");
          window.loadCardHelpers = async () => ({});
          window.requests = [];
          window.layout = layout;
          window.starting = false;
          shell.hass = {
            ...ha, formatEntityState: state => state.state,
            callWS: async message => {
              requests.push(message.type);
              if (message.type !== 'hecs/home') throw Error('Unexpected request');
              if (starting) throw {code:'unknown_command', message:'Unknown command.'};
              return structuredClone(layout);
            },
            callService: () => { throw Error('Unexpected service call'); }
          };
          window.mount = home => {
            const cfg = home ? {type:'custom:hecs-home'} : layout.power;
            shell.replaceChildren(host(cfg, shell.hass));
          };
          // Home Assistant hands every change to each card on the page.
          window.renew = patch => {
            shell.hass = {...shell.hass, ...patch};
            shell.firstElementChild?.update(shell.hass);
          };
        }""",
        sample(),
    )


async def inspect(page: Page, width: int, *, home: bool) -> None:
    """Check visible data, deep error cards and horizontal overflow at phone width."""
    await expect(page.locator("hui-error-card")).to_have_count(0)
    await expect(page.get_by_text(ERROR)).to_have_count(0)
    flow = page.locator("hecs-power-flow")
    await expect(flow).to_be_visible()
    await expect(flow.locator(".alert")).to_be_hidden()
    await check_layout(flow, width, LABELS)
    await watts(flow, "home", 2850)
    await watts(flow, "solar", 4900)
    if home:
        await expect(page.locator("hecs-overview main.compact")).to_be_visible()
        await expect(page.get_by_role("tab", name="Overview")).to_have_attribute(
            "aria-selected", "true"
        )
    require(
        await page.evaluate(
            """width => innerWidth === width &&
            document.documentElement.scrollWidth <= width &&
            [...document.querySelector('home-assistant').children].every(
                c => c.scrollWidth <= c.clientWidth + 1)""",
            width,
        ),
        f"Mobile viewport or card overflow at {width}px",
    )
    await expect(page.locator("hui-error-card")).to_have_count(0)
    await expect(page.get_by_text(ERROR)).to_have_count(0)


async def enlarged(page: Page, width: int) -> None:
    """Text at 200% may add lines, but the heading may not leave the card or page."""
    flow = page.locator("hecs-power-flow")
    for size in ("100%", "200%"):
        seen = await flow.evaluate(
            """async (card, [size, width]) => {
                document.documentElement.style.fontSize = size;
                await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
                const edge = card.shadowRoot.querySelector("article").getBoundingClientRect();
                const [title, stamp] = ["h2", ".stamp"].map(name => {
                    const part = card.shadowRoot.querySelector(name);
                    const box = part.getBoundingClientRect();
                    return {text: part.textContent, top: box.top, bottom: box.bottom,
                        spill: Math.round(Math.max(box.right - edge.right, edge.left - box.left))};
                });
                return {title, stamp, page: document.documentElement.scrollWidth - width};
            }""",
            [size, width],
        )
        title, stamp = seen["title"], seen["stamp"]
        require(
            title["text"]
            and stamp["text"].startswith("HECS ")
            and max(title["spill"], stamp["spill"], seen["page"]) <= 0,
            f"Heading past the edge at {width}px with {size} text: {seen}",
        )
        require(
            size != "100%" or stamp["top"] < title["bottom"],
            f"Normal text puts the time below the title at {width}px: {seen}",
        )
    await page.evaluate("document.documentElement.style.fontSize = ''")


async def ai_comparison(page: Page) -> None:
    """Exercise the real comparison with simulated fees, stale data and no controls."""
    await page.evaluate("""() => {
      const shell = document.querySelector("home-assistant");
      const card = document.createElement("hecs-overview");
      const key = "sensor.example_ai";
      card.setConfig({
        type:"custom:hecs-overview", page:"energy", cars:[],
        entities:{second_opinion:key,why:"sensor.example_why",stage:"sensor.example_stage"},
        groups:[{title:"Learning",icon:"mdi:school",items:[{key:"second_opinion"}]}],
        solar:true,battery:true,
      });
      const a = {
        usage:{calls:10,call_limit:31,estimated_cost:0.20,cost_limit:1},
        comparison_mode:"Compare only", days_scored:10,comparison_days:10,cost_days:9,
        local_solar_mae_kwh:1.6,ai_solar_mae_kwh:1.1,
        local_load_mae_kwh:2.4,ai_load_mae_kwh:1.3,
        solar_error_change_pct:31.25,load_error_change_pct:45.833,
        gross_modelled_saving:1.25,estimated_net_saving:1.05,
        comparison_advice:"Check the tariff.",say_in_the_forecast:0
      };
      window.score = (patch={},status="Forecast ready") => {
        const entity={entity_id:key,state:status,attributes:{...a,...patch}};
        card.hass = {...shell.hass,config:{...shell.hass.config,currency:"AUD"},
                      states:{...shell.hass.states,[key]:entity}};
      };
      shell.replaceChildren(card);
      score();
    }""")
    card = page.locator("hecs-overview")
    await card.get_by_role("button", name="Control", exact=True).click()
    box = card.locator(".forecast-test")
    await expect(box).to_contain_text("Compare only")
    await expect(box).to_contain_text("1.05 AUD less")
    await expect(box).to_contain_text("10 paired days")
    await expect(box).to_contain_text("AI solar error 31.3% lower than local")
    await expect(box).to_contain_text("AI demand error 45.8% lower than local")
    await expect(box.locator(".bar")).to_have_count(4)
    require(
        await box.evaluate("e=>e.scrollWidth<=e.clientWidth+1"),
        "AI forecast errors overflow",
    )
    await box.locator("summary").first.click()
    await expect(box).to_contain_text("10 of 31")
    await page.evaluate(
        'score({estimated_net_saving:-0.4,comparison_advice:"<img src=bad>"})'
    )
    await expect(box).to_contain_text("0.4 AUD more")
    await expect(box.locator("img")).to_have_count(0)
    await page.evaluate("score({estimated_net_saving:null})")
    await expect(box).to_contain_text("before fees")
    await page.evaluate("""score({comparison_days:1,cost_days:1,
        ai_solar_mae_kwh:1.8,solar_error_change_pct:-12.5,
        ai_load_mae_kwh:2.4,load_error_change_pct:0})""")
    await expect(box).to_contain_text("1 paired day · 1 cost day")
    await expect(box).to_contain_text("Inconclusive until 10 paired days")
    await expect(box.locator("progress")).to_have_js_property("value", 1)
    await expect(box).to_contain_text("AI solar error 12.5% higher than local")
    await expect(box).to_contain_text("AI demand error matches local to 0.1%")
    await page.evaluate("score({local_solar_mae_kwh:0,solar_error_change_pct:null})")
    await expect(box).to_contain_text("AI solar error · percentage unavailable")
    await page.evaluate(
        "score({comparison_days:0,cost_days:0,days_scored:0,estimated_net_saving:null,gross_modelled_saving:null})"
    )
    await expect(box).to_contain_text("No complete cost comparison yet")
    await expect(box.locator(".forecast-errors")).to_be_hidden()
    await expect(box.locator("progress")).to_be_visible()
    require(
        await box.evaluate("e=>e.scrollWidth<=e.clientWidth+1"),
        "AI comparison overflow",
    )
    await page.evaluate("score({}, 'unavailable')")
    await expect(box).to_contain_text("Waiting for comparison data")
    await expect(box.locator(".forecast-errors")).to_be_hidden()
    await expect(box.locator("details")).to_be_hidden()


async def peak_advice(page: Page) -> None:
    """Check optional forecast evidence with synthetic data, including updates."""
    await page.get_by_role("tab", name="Energy").click()
    card = page.locator("hecs-overview")
    summary = card.locator("summary").filter(has_text="Peak protection")
    await expect(summary).to_be_hidden()
    await page.evaluate("""() => {
        const shell = document.querySelector("home-assistant");
        const app = shell.querySelector("hecs-home");
        const id = "sensor.example_why";
        window.advice = peak_protection => {
            const {states} = shell.hass;
            const why = {...states[id], attributes:{peak_protection}};
            app.hass = shell.hass = {...shell.hass, states:{...states, [id]:why}};
        };
        window.examplePeak = {
            target_soc:85, projected_soc:77.5, sample_days:12,
            by:"2031-06-04T15:00:00Z", overnight_until:"2031-06-05T09:00:00Z",
            extra_overnight_kwh:2.75, overnight_test_days:9, overnight_test_value:1234
        };
        advice(examplePeak);
    }""")
    await expect(summary).to_contain_text("below target")
    await summary.click()
    detail = card.locator("details").filter(
        has=page.locator("summary", has_text="Peak protection")
    )
    for text in (
        "Target 85% by",
        "Expected charge 77.5%",
        "7.5 percentage points",
        "12 previous days",
        "2.75 kWh extra",
        "9 previous nights",
    ):
        await expect(detail).to_contain_text(text)
    await expect(detail).not_to_contain_text("1234")
    require(
        await detail.evaluate("e => e.scrollWidth <= e.clientWidth + 1"),
        "Peak protection advice overflows",
    )
    await page.evaluate("""advice({...examplePeak, projected_soc:87,
                          extra_overnight_kwh:0, overnight_test_days:1})""")
    await expect(summary).to_have_text("Peak protection")
    await expect(detail).to_contain_text("No extra overnight charge planned.")
    await expect(detail).to_contain_text("1 previous night.")
    await expect(detail).not_to_contain_text("Shortfall")
    await page.evaluate("advice({...examplePeak, projected_soc:null})")
    await expect(summary).to_be_hidden()
    await page.evaluate("advice(null)")
    await expect(summary).to_be_hidden()


async def exercise(browser: Browser, *, late: bool) -> None:
    """Isolate a cold start from an open client with only Lovelace resources."""
    width = 390 if late else 320
    async with phone(browser, width) as seen:
        page = seen.page
        if late:
            # The open client never received the frontend's startup module list.
            await connect(page)
            await modules(page, "overview", "home")
            await registered(page, "overview", "home")
            await page.evaluate("mount(true)")
            await page.wait_for_function("requests.length === 1")
            require(
                ASSETS["power-flow"] not in seen.fetched
                and await page.evaluate("!customElements.get('hecs-power-flow')"),
                "Power flow was already registered before the late resource",
            )
            await modules(page, "power-flow")
            await registered(page, *ASSETS)
            await inspect(page, width, home=True)
            print("Late versioned Lovelace resource passed")
        else:
            # The scripts arrive before HA exposes its helpers or hass object.
            await modules(page, *ASSETS)
            await connect(page)
            await registered(page, *ASSETS)
            await page.evaluate("mount(true)")
            await inspect(page, width, home=True)
            print("Cold startup passed")
        await page.evaluate("mount(false)")
        await inspect(page, width, home=False)
        # Reopen the same view in the same document and browser module registry.
        await modules(page, *ASSETS)
        await page.evaluate("mount(false)")
        await inspect(page, width, home=False)
        await page.evaluate("mount(true)")
        await inspect(page, width, home=True)
        await enlarged(page, width)
        await peak_advice(page)
        await ai_comparison(page)
        require(
            await page.evaluate("requests.join() === 'hecs/home,hecs/home'"),
            "Unexpected layout requests",
        )
        require(
            sorted(seen.fetched) == sorted(ASSETS.values()),
            f"Asset requests: {seen.fetched}",
        )
        print("Power now and warm HECS reopen passed")


async def no_error(page: Page, reason: str = "") -> None:
    """The page may give a reason in the card, but never an error card."""
    await expect(page.locator("hui-error-card")).to_have_count(0)
    alert = page.locator("hecs-power-flow .alert")
    if not reason:
        await expect(alert).to_be_hidden()
        return
    await expect(alert).to_contain_text(reason)
    for key in ("home", "solar", "grid", "battery"):
        text = await node(page.locator("hecs-power-flow"), key).inner_text()
        require(
            "Unavailable" in text and not POWER.search(text),
            f"{key} with {reason!r}: {text!r}",
        )


async def stylesheet_fallbacks(browser: Browser) -> None:
    """A partial CSSStyleSheet implementation must not break any of the three cards."""
    for failure in ("absent", "constructor", "adoption", "setter"):
        async with phone(browser, 390) as seen:
            page = seen.page
            await page.evaluate(
                """failure => {
                CSS.supports = (key, value) => !/container|color-mix/.test(key + value);
                if (failure === "absent") delete window.CSSStyleSheet;
                if (failure === "constructor")
                    window.CSSStyleSheet = function () {throw new TypeError("Illegal constructor")};
                if (failure === "adoption") delete ShadowRoot.prototype.adoptedStyleSheets;
                if (failure === "setter")
                    Object.defineProperty(ShadowRoot.prototype, "adoptedStyleSheets", {
                        configurable: true, set() {throw new TypeError("Unsupported setter")}
                    });
            }""",
                failure,
            )
            await modules(page, *ASSETS)
            await connect(page)
            await registered(page, *ASSETS)
            await page.evaluate("mount(true)")
            await inspect(page, 390, home=True)
            for tag in ("hecs-home", "hecs-power-flow", "hecs-overview"):
                # Playwright's locator traverses all nested shadow roots.
                # Each element must carry its own fallback style.
                text = await page.locator(tag).first.evaluate(
                    """e => {
                      const sheets = e.shadowRoot.querySelectorAll("style");
                      return sheets.length === 1 ? sheets[0].textContent : "";
                    }"""
                )
                require(
                    bool(text) and not re.search(r"cq[iw]|@container|color-mix", text),
                    f"Missing fallback styles in {tag} after {failure}",
                )
            await page.get_by_role("tab", name="Energy").click()
            await expect(page.locator("hecs-overview main").first).to_be_visible()
            await page.get_by_role("tab", name="Overview").click()
            await inspect(page, 390, home=True)
            print(f"Stylesheet fallback passed with {failure}")


async def slow_start(browser: Browser) -> None:
    """The card appears however long Home Assistant takes to start on a phone."""
    for seconds in (5, 30, 40, 120):
        async with phone(browser, 390) as seen:
            page = seen.page
            await page.clock.install()
            await modules(page, "power-flow")
            await page.clock.run_for(seconds * 1000)
            await page.evaluate(REGISTER)
            await connect(page)
            await page.evaluate("mount(false)")
            await page.clock.run_for(3000)
            error = page.locator("hui-error-card")
            if await error.count():
                raise RuntimeError(
                    f"Start after {seconds} s: {await error.inner_text()}"
                )
            await inspect(page, 390, home=False)
    print("Slow start of Home Assistant passed")


async def late_script(browser: Browser) -> None:
    """The error of a card whose script is late goes when the script arrives."""
    async with phone(browser, 390) as seen:
        page = seen.page
        await connect(page)
        await page.evaluate("mount(false)")
        error = page.locator("hui-error-card")
        await expect(error).to_be_hidden()
        # After two seconds a person sees it. This also proves the page can show one.
        await expect(error).to_be_visible()
        await expect(error).to_have_text(ERROR)
        await expect(error).to_contain_text("hecs-power-flow")
        await modules(page, "power-flow")
        await inspect(page, 390, home=False)
        # A layout with nothing in it is still refused.
        await page.evaluate("layout.power = {type:'custom:hecs-power-flow'}")
        await page.evaluate("mount(false)")
        await expect(error).to_be_visible()
        await expect(error).to_contain_text("Get power flow card")
    print("Late power flow script passed")


async def turned_off(browser: Browser) -> None:
    """A layout without House usage now, in the card's own view and in the tab."""
    async with phone(browser, 390) as seen:
        page = seen.page
        await modules(page, *ASSETS)
        await connect(page)
        await registered(page, *ASSETS)
        await page.evaluate("delete layout.power.entities.house_power")
        for home in ("false", "true"):
            await page.evaluate(f"mount({home})")
            await no_error(page, "House usage now is turned off")
            await watts(page.locator("hecs-power-flow"), "car", 1420)
        await expect(page.get_by_text(ERROR)).to_have_count(0)
    print("Turned off House usage now passed")


async def return_later(browser: Browser) -> None:
    """Leave the view, sleep, lose the connection and restart HECS, in that order."""
    flow = "hecs-power-flow"
    async with phone(browser, 390) as seen:
        page = seen.page
        await page.clock.install()
        await modules(page, *ASSETS)
        await connect(page)
        await registered(page, *ASSETS)
        await page.evaluate("""() => {
            const shell = document.querySelector("home-assistant");
            window.all = shell.hass.states;
            window.home = layout.power.entities.house_power;
            window.soc = layout.power.devices[0].soc;
            // The same readings as before, measured now.
            window.fresh = () => ({...all, [home]: {...all[home], attributes: {
                ...all[home].attributes, flow_sample_time: new Date().toISOString()}}});
            mount(false);
        }""")
        await inspect(page, 390, home=False)

        # Home Assistant keeps the card of a view and puts the same one back.
        await page.evaluate("""() => {
            const shell = document.querySelector("home-assistant");
            window.kept = shell.firstElementChild;
            kept.remove();
            renew({states: {...all, [soc]: {...all[soc], state: "72"}}});
            shell.append(kept);
            kept.update(shell.hass);
        }""")
        await inspect(page, 390, home=False)
        await expect(node(page.locator(flow), "car")).to_contain_text("72%")

        # The phone sleeps for six minutes and wakes with old readings.
        await page.clock.fast_forward(360_000)
        await no_error(page, "at least five minutes old")
        await page.evaluate("renew({states: fresh()})")
        await inspect(page, 390, home=False)

        for home in ("false", "true"):
            await page.evaluate(f"mount({home})")
            await inspect(page, 390, home=home == "true")
            await page.evaluate("renew({connected: false})")
            await no_error(page, "Disconnected. Waiting for Home Assistant.")
            # Home Assistant answers before HECS has any entity or command.
            await page.evaluate("starting = true")
            await page.evaluate("renew({connected: true, states: {}})")
            if home == "true":
                await expect(
                    page.get_by_role("button", name="Try again")
                ).to_be_visible()
                await expect(page.locator("hui-error-card")).to_have_count(0)
            else:
                await no_error(page, "Waiting for valid site readings.")
            await page.evaluate("starting = false")
            await page.evaluate("renew({states: fresh()})")
            # The tab asks again by itself after five seconds.
            await page.clock.run_for(6000)
            await inspect(page, 390, home=home == "true")
    print("Kept view, sleep, lost connection and restart passed")


async def updated(browser: Browser, previous: str) -> None:
    """Keep a page open across an update, then load it again from an old shell."""
    old = f"{ROOT}/hecs-assets/power-flow.js?v=previous"
    async with phone(browser, 390) as seen:
        page = seen.page
        seen.scripts[old] = previous
        await connect(page)
        await page.evaluate("url => import(url)", old)
        await registered(page, "power-flow")
        # A new layout may name entities that the open script has never heard of.
        await page.evaluate("""() => {
            const car = layout.power.devices[0];
            car.home_power = "sensor.example_home_charge_power";
            car.plugged = "input_boolean.example_plug";
            const {states} = document.querySelector("home-assistant").hass;
            renew({states: {...states,
                [car.home_power]: {state: "1.42", attributes: {unit_of_measurement: "kW"}},
                [car.plugged]: {state: "on", attributes: {}}}});
        }""")
        await modules(page, *ASSETS)
        await registered(page, *ASSETS)
        for home in ("false", "true"):
            await page.evaluate(f"mount({home})")
            await inspect(page, 390, home=home == "true")
            await watts(page.locator("hecs-power-flow"), "car", 1420)
        await page.evaluate("delete layout.power.entities.house_power")
        await page.evaluate("mount(false)")
        shown = await page.locator("home-assistant").inner_text()
        print("Previous script without House usage now:", " ".join(shown.split())[:90])

        # The server now has only the new file, whatever version the address names.
        seen.scripts[old] = seen.scripts[ASSETS["power-flow"]]
        await page.reload()
        await page.evaluate("url => import(url)", old)
        await modules(page, *ASSETS)
        await connect(page)
        await registered(page, *ASSETS)
        await page.evaluate("mount(false)")
        await inspect(page, 390, home=False)
        await page.evaluate("delete layout.power.entities.house_power")
        await page.evaluate("mount(false)")
        await no_error(page, "House usage now is turned off")
    print("Open page across an update passed")


async def main() -> None:
    """Run the requested engines. A missing browser is an error."""
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "webkit")
    parser.add_argument("--browser", choices=(*engines, "both"), default="both")
    parser.add_argument(
        "--previous",
        type=Path,
        metavar="FILE",
        help="power-flow.js of an older release, for a page that stays open",
    )
    args = parser.parse_args()
    choice = args.browser
    previous = args.previous and args.previous.read_text(encoding="utf-8")
    async with async_playwright() as pw:
        for name in engines if choice == "both" else (choice,):
            browser = await getattr(pw, name).launch()
            try:
                print(name, browser.version)
                await exercise(browser, late=False)
                await exercise(browser, late=True)
                await stylesheet_fallbacks(browser)
                await slow_start(browser)
                await late_script(browser)
                await turned_off(browser)
                await return_later(browser)
                if previous:
                    await updated(browser, previous)
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
