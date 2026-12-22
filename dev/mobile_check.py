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
