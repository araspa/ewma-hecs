# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Smoke-test Power now and HECS on mobile using local modules and simulated HA.

    python -m playwright install --with-deps chromium webkit
    python dev/mobile_check.py --browser both

All URLs are intercepted. This checks real card registration and rendering in
mobile browser engines, not the native Companion app or a live HA frontend.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re

from home_check import sample
from playwright.async_api import Browser, Page, Route, async_playwright, expect
from power_flow_check import MODULE, check_layout, require, watts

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
    await page.evaluate(
        """({ha, layout}) => {
          const shell = document.querySelector("home-assistant");
          window.loadCardHelpers = async () => ({});
          window.requests = [];
          shell.hass = {
            ...ha, formatEntityState: state => state.state,
            callWS: async message => {
              requests.push(message.type);
              if (message.type !== 'hecs/home') throw Error('Unexpected request');
              return structuredClone(layout);
            },
            callService: () => { throw Error('Unexpected service call'); }
          };
          window.mount = home => {
            const cfg = home ? {type:'custom:hecs-home'} : layout.power;
            const card = document.createElement(cfg.type.slice('custom:'.length));
            card.setConfig(cfg);
            shell.replaceChildren(card);
            card.hass = shell.hass;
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
    context = await browser.new_context(
        viewport={"width": width, "height": 844},
        device_scale_factor=3,
        is_mobile=True,
        has_touch=True,
        reduced_motion="reduce",
        offline=True,
        service_workers="block",
    )
    errors: list[str] = []
    fetched: list[str] = []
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
            fetched.append(url)
            await route.fulfill(content_type="text/javascript", body=scripts[url])
        else:
            errors.append(f"Unexpected URL {url}")
            await route.abort()

    try:
        await context.route("**/*", local)
        page = await context.new_page()
        page.set_default_timeout(8000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on(
            "console",
            lambda msg: errors.append(msg.text) if msg.type == "error" else None,
        )
        await page.goto(VIEW)
        if late:
            # The open client never received the frontend's startup module list.
            await connect(page)
            await modules(page, "overview", "home")
            await registered(page, "overview", "home")
            await page.evaluate("mount(true)")
            await page.wait_for_function("requests.length === 1")
            require(
                ASSETS["power-flow"] not in fetched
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
            sorted(fetched) == sorted(ASSETS.values()), f"Asset requests: {fetched}"
        )
        require(not errors, f"Mobile browser errors: {errors}")
        print("Power now and warm HECS reopen passed")
    finally:
        await context.close()


async def main() -> None:
    """Run the requested engines. A missing browser is an error."""
    parser = argparse.ArgumentParser(description=__doc__)
    engines = ("chromium", "webkit")
    parser.add_argument("--browser", choices=(*engines, "both"), default="both")
    choice = parser.parse_args().browser
    async with async_playwright() as pw:
        for name in engines if choice == "both" else (choice,):
            browser = await getattr(pw, name).launch()
            try:
                print(name, browser.version)
                await exercise(browser, late=False)
                await exercise(browser, late=True)
            finally:
                await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
