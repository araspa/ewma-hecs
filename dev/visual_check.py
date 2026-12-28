# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise the real cards in a disposable dev/demo.py --ready instance."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path
from typing import Any

import aiohttp
import yaml
from demo import ROOT, Api
from playwright.async_api import Browser, Page, async_playwright, expect
from screenshots import ask, open_page

MODULE = ROOT / "custom_components/hecs/overview.js"
PAGES = ("energy-plan", "energy-cars", "controls")
TABS = ("Now", "Costs", "Devices", "Control")


def require(value: object, message: str) -> None:
    """Stop before recording incomplete evidence."""
    if not value:
        raise RuntimeError(message)


async def generate(api: Api) -> None:
    """Use only the demo, even if another installation happens to occupy its port."""
    cfg = await api.call("GET", "/api/config")
    entries = await api.entries()
    require(
        cfg["location_name"] == "Simulated house"
        and {"hecs", "sim_house"}.issubset(entries),
        "Expected the isolated HECS demo",
    )
    views = []
    for name in ("energy", "cars", "control"):
        control = name == "control"
        action = "get_control_card" if control else "get_dashboard"
        result = await api.call(
            "POST",
            f"/api/services/hecs/{action}?return_response",
            {} if control else {"view": name},
        )
        view = yaml.safe_load(result["service_response"]["yaml"])
        if control:
            view = {
                "type": "panel",
                "title": "Control",
                "path": "controls",
                "cards": [view],
            }
        require(view["cards"][0]["page"] == name, "Expected visual HECS layout")
        views.append(view)
    path = {"url_path": "hecs-review"}
    (listing,) = await ask(api, {"type": "lovelace/dashboards/list"})
    require(listing["success"], "Dashboard list failed")
    if not any(d["url_path"] == path["url_path"] for d in listing["result"]):
        (created,) = await ask(
            api,
            {
                "type": "lovelace/dashboards/create",
                "title": "HECS review",
                "mode": "storage",
                "show_in_sidebar": False,
                **path,
            },
        )
        require(created["success"], "Dashboard creation failed")
    saved, loaded = await ask(
        api,
        {"type": "lovelace/config/save", "config": {"views": views}, **path},
        {"type": "lovelace/config", **path},
    )
    require(
        saved["success"] and loaded["result"]["views"] == views,
        "Dashboard did not persist",
    )


async def check_sources(page: Page) -> None:
    """Follow the actual Home Assistant source and inspect the last interval."""
    card = page.locator("hecs-overview")
    demand = card.get_by_role("button", name="Home demand")
    await demand.focus()
    await page.keyboard.press("Enter")
    await expect(page.get_by_role("dialog")).to_be_visible()
    require(
        "House usage now" in await page.get_by_role("dialog").aria_snapshot(),
        "Wrong source entity",
    )
    await page.keyboard.press("Escape")
    await expect(page.get_by_role("dialog")).to_be_hidden()
    await expect(demand).to_be_focused()
    summary = card.get_by_text("Inspect forecast intervals", exact=True)
    await summary.click()
    slider = card.get_by_role("slider")
    await expect(slider).to_be_visible()
    await page.wait_for_timeout(200)
    await slider.focus()
    await page.keyboard.press("End")
    data = await card.evaluate("""e=>{
      const rows=e.ha.states[e.ids.why].attributes.plan;
      const r=e.shadowRoot, range=r.querySelector('input');
      return [rows.length, +range.max+1, +range.value,
              r.querySelector('tbody td').textContent,
              e.fmt(rows.at(-1).price,4),r.querySelector('tbody').innerText.length];
    }""")
    require(
        data[0] == data[1]
        and data[0] > 1
        and data[2] == data[0] - 1
        and data[3].startswith(data[4] + " ")
        and data[5] > 20,
        "Interval detail disagrees with plan",
    )
    await expect(card.locator("caption")).to_contain_text("Battery:")
    await page.keyboard.press("ArrowLeft")
    await expect(slider).to_have_value(str(data[2] - 1))
    await summary.click()


async def degraded(page: Page) -> None:
    """Isolate display tests from the running simulation and from actual controls."""
    results = await page.locator("hecs-overview").evaluate("""e=>{
      const host=e.ha;
      const r=e.shadowRoot;
      const mutate=(h,changes)=>{
        const states={...host.states};
        for(const [k,v] of Object.entries(changes)){
          const id=e.ids[k];states[id]={...states[id],...v};
        }
        e.hass={...host,...h,states};
      };
      const checks=[];
      try {
        mutate({connected:false},{stage:{state:"unavailable"},why:{state:"unavailable"}, house_power:{state:"unknown"}});
        checks.push(!r.querySelector(".warn").hidden, r.textContent.includes("Disconnected"),
          r.querySelector(".total").textContent.includes("Unavailable"),r.querySelector(".picture").hidden);
        mutate({connected:true},{house_power:{state:"0"},problem:{state:"on"},control_test:{state:"running",attributes:{pending_trial:true}}});
        checks.push(!r.querySelector(".warn").hidden,r.textContent.includes("24-hour trial"),!r.querySelector(".total").textContent.includes("Unavailable"));
        mutate({connected:true},{control_test:{state:"running"},stop_test:{state:"unavailable"}});
        checks.push(!r.querySelector(".lead .link"));
        mutate({connected:true},{control_test:{state:"running"},stop_test:{state:"unknown"}});
        checks.push(r.querySelector(".lead .link")?.textContent==="Review stop test");
        mutate({connected:true},{stage:{state:"watching"},why:{state:"<b>Read only</b>"}});
        checks.push(r.textContent.includes("Watch only"),r.querySelector(".lead").textContent.includes("<b>Read only</b>"),!r.querySelector(".lead b"));
        mutate({connected:true},{why:{last_reported:"2020-01-01T00:00:00Z"}});
        checks.push(!r.querySelector(".warn").hidden && r.textContent.includes("15 minutes"));
        mutate({connected:false},{why:{last_reported:null,last_updated:"2020-01-01T00:00:00Z"}});
        checks.push(r.textContent.includes("Disconnected") && r.textContent.includes("15 minutes"));
      } finally {e.hass=host;}
      return checks;
    }""")
    require(results and all(results), f"Data states failed {results}")


async def compare(page: Page) -> None:
    """Check the cost direction and missing data against known values."""
    checks = await page.locator("hecs-overview").evaluate("""e=>{
      const old=e.ha,key=e.ids.field_comparison,r=e.shadowRoot;
      const show=(state,count,measured,modelled,extras={})=>{
        e.hass={...old,states:{...old.states,[key]:{...old.states[key],state,attributes:{
        unit_of_measurement:"AUD",matched_intervals:count,measured_cost:measured,modelled_cost:modelled,...extras}}}};
        return r.querySelector(".outcome").textContent+" "+r.querySelector(".comparison-note").textContent;
      };
      try {
        return [show("2",6,10,8).includes("less"),show("-2",6,8,10).includes("more"),
        show("0",6,0,0).includes("match"),show("0",0,0,0).includes("Waiting"),
        show("unknown",6,10,8).includes("Waiting"),
        show("unknown",0,null,null,{status:"Demand charge"}).includes("Demand charge"),
        show("-0.15",6,3,3.15,{raw_modelled_cost:2.70}).includes("change which"),
        show("2",6,10,8,{hours:0.5}).includes("0.5 matched hours")];
      }finally{e.hass=old;}
    }""")
    require(checks and all(checks), f"Costs failed {checks}")


async def inspect_view(page: Page, name: str, axe: bool) -> dict[str, Any]:
    """Check rendered controls, reflow and accessible labels."""
    card = page.locator("hecs-overview")
    await expect(card.locator("main")).to_be_visible()
    await expect(card.locator("hui-error-card")).to_have_count(0)
    metrics = await card.evaluate("""e=>{
      const r=e.shadowRoot, b=e.getBoundingClientRect();
      const visible=n=>n.getClientRects().length>0;
      const buttons=[...r.querySelectorAll('button,summary')].filter(visible);
      return {height:Math.ceil(b.height),width:Math.round(b.width),actions:buttons.length,
        clipped:[...r.querySelectorAll('button,summary,section,nav,table')].filter(visible)
          .filter(n=>n.scrollWidth>n.clientWidth+2 || n.getBoundingClientRect().right>b.right+2).map(n=>n.className||n.tagName),
        undersized:buttons.filter(n=>n.offsetWidth<24||n.offsetHeight<24).map(n=>n.className),
        unnamed:buttons.filter(n=>!n.textContent.trim()&&!n.getAttribute('aria-label')&&!n.querySelector('img[alt]')).length};
    }""")
    print(name, metrics, flush=True)
    require(
        metrics["actions"] > 1
        and not any(metrics[k] for k in ("clipped", "undersized", "unnamed")),
        f"Invalid layout in {name}",
    )
    if axe:
        audit = await card.evaluate("""async e=>{
          const a=await axe.run(e,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}});
          return [a.passes.length,a.violations.map(v=>[v.id,v.nodes.slice(0,2).map(n=>n.target)])];
        }""")
        print("axe", name, audit, flush=True)
        require(audit[0] and not audit[1], f"Accessibility failure in {name}")
    return metrics


async def watch_transition(page: Page, cars: bool) -> None:
    """A saved card must react to mode changes and leave planning links available."""
    card = page.locator("hecs-overview")
    if cars:
        target = card.get_by_role("button", name="Set charge target").first
        await target.focus()
        await page.keyboard.press("Enter")
        await expect(page.get_by_role("dialog")).to_be_visible()
        require(
            "Charge up to" in await page.get_by_role("dialog").aria_snapshot(),
            "Wrong car target",
        )
        await page.keyboard.press("Escape")
        await expect(page.get_by_role("dialog")).to_be_hidden()
        await expect(target).to_be_focused()
    checks = await card.evaluate("""async e=>{
      const old=e.ha, id=e.ids.stage, r=e.shadowRoot;
      // Queue incoming HA updates during the two frames of this synthetic
      // transition. Exercise the real setter and restore the newest state.
      const apply=Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),"hass").set;
      let latest=old;
      Object.defineProperty(e,"hass",{configurable:true,set(v){latest=v;}});
      try {
        apply.call(e,{...old,states:{...old.states,[id]:{...old.states[id],state:"watching"}}});
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        return [r.querySelector(".stage").title.startsWith(id),
          r.querySelector(".stage").textContent==="Watch only",
          ![...r.querySelectorAll(".metric,.native hui-conditional-card")].some(n=>
            n.getClientRects().length && (n.textContent.includes("Battery command")
             || n.textContent.includes("Automatic control")
             || n.querySelector("hui-select-options-card-feature")))];
      } finally {delete e.hass; e.hass=latest;}
    }""")
    require(all(checks), f"Saved dashboard mode switch failed {checks}")


async def audit(
    browser: Browser, api: Api, axe: Path, images: Path | None
) -> dict[str, Any]:
    """Reconcile a clean browser session with the working tree."""
    page = await open_page(browser, api, {"width": 1366, "height": 1400})
    # A cached 304 has no response body, so require the browser to fetch the module.
    await page.route("**/hecs-assets/**", lambda route: route.continue_())
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.emulate_media(reduced_motion="reduce")
    await page.add_init_script(path=axe)
    page.on(
        "framenavigated",
        lambda f: print("Open", f.url.split("?")[0].split("/")[-1], flush=True),
    )
    # HA can reload the first document when its service worker takes control.
    # Let that happen on a warm-up navigation, before loading axe or measuring.
    await page.goto(f"{api.base}/hecs-review/energy-plan")
    await expect(page.locator("hecs-overview main")).to_be_visible(timeout=60000)
    await page.wait_for_timeout(4500)
    results = {}
    expected = MODULE.read_text(encoding="utf8")
    fingerprint = hashlib.sha256(expected.encode()).hexdigest()
    for path in PAGES:
        start = time.perf_counter()
        async with page.expect_response(
            lambda r: "/hecs-assets/overview.js?" in r.url
        ) as loaded:
            await page.goto(f"{api.base}/hecs-review/{path}")
        require(
            (await (await loaded.value).text()).replace("\r\n", "\n") == expected,
            "Simulator JS differs from checkout",
        )
        card = page.locator("hecs-overview")
        await expect(card.locator("main")).to_be_visible(timeout=40000)
        print("Mount", path, round(time.perf_counter() - start, 2), "s")
        await page.wait_for_timeout(1300)
        tabs = ("Charging",) if path == "energy-cars" else TABS
        for width in (1366 if path != "controls" else 460, 390, 320):
            await page.set_viewport_size({"width": width, "height": 1700})
            for tab in tabs:
                if tab != "Charging":
                    await card.locator("nav").get_by_text(tab, exact=True).click()
                await page.wait_for_timeout(450)
                key = f"{path}.{tab}.{width}"
                await expect(
                    card.get_by_role("region", name=tab, exact=True)
                ).to_be_visible()
                metrics = await inspect_view(page, key, width != 390)
                results[key] = metrics["height"]
                if path == "energy-plan" and width == 1366:
                    if tab == "Now":
                        await expect(card.locator(".picture img")).to_be_visible()
                        await expect(
                            card.locator(".distribution .destination:visible").first
                        ).to_be_visible()
                        await check_sources(page)
                        await degraded(page)
                    if tab == "Costs":
                        await compare(page)
                    if tab == "Devices":
                        await expect(
                            card.locator(".battery-meter").first
                        ).to_be_visible()
                    if tab == "Control":
                        await expect(
                            card.get_by_text("Automatic control", exact=True)
                        ).to_be_visible()
                        await watch_transition(page, False)
                if path == "energy-cars":
                    await expect(card.locator("hui-tile-card").first).to_be_visible()
                    await expect(
                        card.locator("hui-history-graph-card").first
                    ).to_be_visible()
                    if width == 1366:
                        await watch_transition(page, True)
                if images and width >= 460:
                    file = {"Charging": "cars", "Now": "dashboard"}.get(
                        tab, tab.lower()
                    )
                    if path == "controls":
                        if tab != "Now":
                            continue
                        file = "compact"
                    await page.mouse.move(0, 0)
                    await page.evaluate("document.activeElement?.blur()")
                    await card.screenshot(
                        path=images / f"{file}.png", animations="disabled"
                    )
                    if file == "dashboard":
                        url = await card.locator(".picture img").get_attribute("src")
                        require(
                            url and url.startswith("/api/image_proxy/"),
                            "Unexpected plan URL",
                        )
                        pic = await page.context.new_page()
                        await pic.set_content(
                            '<body style="margin:0"><img width="1100" alt="Plan"></body>'
                        )
                        await pic.locator("img").evaluate(
                            "(e,url)=>{e.src=url;return e.decode()}",
                            api.base + str(url),
                        )
                        await pic.locator("img").screenshot(path=images / "plan.png")
                        await pic.close()
        if path == "energy-plan":
            await page.reload(wait_until="commit")
            await expect(
                card.get_by_role("button", name="Control", exact=True).first
            ).to_have_attribute("aria-pressed", "true", timeout=30000)
            await card.locator("nav").get_by_text("Now", exact=True).click()
            # Start with dark media before HA selects a theme. Switching a
            # loaded session can trigger a reload in the middle of axe.run.
            phone = await open_page(browser, api, {"width": 320, "height": 1700})
            phone.on("pageerror", lambda e: errors.append(str(e)))
            await phone.add_init_script(path=axe)
            await phone.emulate_media(color_scheme="dark", reduced_motion="reduce")
            await phone.goto(f"{api.base}/hecs-review/{path}")
            dark = phone.locator("hecs-overview[dark]")
            await expect(dark.locator("main")).to_be_visible(timeout=60000)
            await phone.wait_for_timeout(4500)  # first service worker activation
            await expect(
                dark.get_by_role("region", name="Now", exact=True)
            ).to_be_visible(timeout=30000)
            await inspect_view(phone, "dark", True)
            require(
                await phone.locator("hecs-overview").evaluate(
                    "e=>e.hasAttribute('dark')"
                ),
                "Expected actual dark theme",
            )
            if images:
                await dark.screenshot(path=images / "phone.png")
            await phone.context.close()
            await page.emulate_media(color_scheme="light", forced_colors="active")
            await inspect_view(page, "forced", False)
            await page.emulate_media(forced_colors="none")
            await page.evaluate("document.documentElement.style.fontSize='200%'")
            await inspect_view(page, "zoom", False)
    require(not errors, f"Client errors {errors[:2]}")
    return {
        "fingerprint": fingerprint,
        "checks": dict.fromkeys(
            [
                "now",
                "costs",
                "devices",
                "control",
                "cars",
                "control_card",
                "intervals",
                "sources",
                "degraded",
            ],
            True,
        ),
        "heights": results,
        "browser": browser.version,
    }


async def main() -> None:
    """Run the browser checks against an isolated instance."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8199)
    parser.add_argument("--axe", type=Path, required=True)
    parser.add_argument("--images", type=Path)
    parser.add_argument(
        "--result", type=Path, default=ROOT / "dev/screen-review/rendered.json"
    )
    args = parser.parse_args()
    if args.images:
        args.images.mkdir(exist_ok=True, parents=True)
    async with aiohttp.ClientSession() as session, async_playwright() as pw:
        api = Api(session, args.port)
        await api.login()
        await generate(api)
        browser = await pw.chromium.launch()
        try:
            result = await audit(browser, api, args.axe, args.images)
        finally:
            await browser.close()
        args.result.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print("Verified", len(result["checks"]), "checks on", result["fingerprint"])


if __name__ == "__main__":
    asyncio.run(main())
