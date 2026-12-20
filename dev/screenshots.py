# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Takes the screenshots in docs/images from a running demo.

python dev/demo.py --ready --fresh          in one terminal, then
python dev/screenshots.py                   dashboard.png, cars.png, control.png
                                            and plan.png

python dev/demo.py --fresh --port 8200 --config dev/.wizard
python dev/screenshots.py --port 8200 wizard    wizard.png, and every page of it
                                                in dev/.steps

Needs: pip install playwright pillow && playwright install chromium
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from demo import CLIENT, ROOT, Api
from PIL import Image
from playwright.async_api import async_playwright

if TYPE_CHECKING:
    from playwright.async_api import Browser, Page

IMAGES = ROOT / "docs" / "images"
TEXT = """() => {
  const words = [];
  const walk = (node) => {
    if (node.nodeType === 3 && node.data.trim()) words.push(node.data.trim());
    if (["STYLE", "SCRIPT"].includes(node.nodeName)) return;
    if (node.value && typeof node.value === "string") words.push(`[${node.value}]`);
    if (node.shadowRoot) walk(node.shadowRoot);
    node.childNodes.forEach(walk);
  };
  const root = document.querySelector("home-assistant").shadowRoot;
  const dialog = root.querySelector("dialog-data-entry-flow");
  if (dialog) walk(dialog);
  return words.join(" | ");
}"""
ONWARD = re.compile("^(Continue|Skip)$")
NEXT = re.compile("^(Submit|Next|Finish|Skip and finish)$")
BEST_PAGE = "Do these numbers look right?"
# What to type on each page of the wizard, one set for every time it comes up.
TYPE: dict[str, list[dict[str, str]]] = {
    "Battery": [{"Fastest charge": "5", "Fastest discharge": "5"}],
    "Sun forecast": [{"Panel size": "8"}],
    "Your prices": [
        {
            "Plan name": "Evening peak",
            "Normal price per kWh": "28",
            "Feed-in price per kWh": "4",
            "Daily charge": "110",
        }
    ],
    "Hours with another price": [{"Price per kWh": "52"}, {"Price per kWh": "19"}],
}
# The corners of everything of this kind on the page, in pixels.
BOX = """(kind) => {
  const all = [];
  const walk = (node) => {
    if (node.localName === kind) all.push(node.getBoundingClientRect());
    if (node.shadowRoot) walk(node.shadowRoot);
    node.childNodes.forEach(walk);
  };
  walk(document.querySelector("home-assistant").shadowRoot);
  const seen = all.filter((box) => box.width > 0 && box.height > 0);
  const x = Math.min(...seen.map((box) => box.left));
  const y = Math.min(...seen.map((box) => box.top));
  return {
    x, y,
    width: Math.max(...seen.map((box) => box.right)) - x,
    height: Math.max(...seen.map((box) => box.bottom)) - y,
  };
}"""


ENERGY = [
    {
        "type": "grid",
        "stat_energy_from": "sensor.sim_bought",
        "power_config": {"stat_rate": "sensor.sim_grid_power"},
        "cost_adjustment_day": 0,
    },
    {
        "type": "solar",
        "stat_energy_from": "sensor.sim_solar",
        "stat_rate": "sensor.sim_solar_power",
    },
    {
        "type": "battery",
        "stat_energy_from": "sensor.sim_battery_out",
        "stat_energy_to": "sensor.sim_battery_in",
        "power_config": {"stat_rate_inverted": "sensor.sim_battery_power"},
        "stat_soc": "sensor.sim_battery_level",
        "capacity": 13.5,
    },
]


async def ask(api: Api, *messages: dict[str, Any]) -> list[Any]:
    """Send messages over the WebSocket API, one answer each."""
    answers = []
    async with api.session.ws_connect(f"{api.base}/api/websocket") as ws:
        await ws.receive_json()
        token = api.headers["Authorization"].removeprefix("Bearer ")
        await ws.send_json({"type": "auth", "access_token": token})
        await ws.receive_json()
        for number, message in enumerate(messages, 1):
            await ws.send_json({"id": number, **message})
            answers.append(await ws.receive_json())
    return answers


async def open_page(browser: Browser, api: Api, size: dict[str, int]) -> Page:
    """Open a browser tab that is already logged in."""
    tokens = {
        "access_token": api.headers["Authorization"].removeprefix("Bearer "),
        "token_type": "Bearer",
        "expires_in": 1800,
        "expires": int(time.time() * 1000) + 1_800_000,
        "refresh_token": "",
        "hassUrl": api.base,
        "clientId": CLIENT,
    }
    context = await browser.new_context(
        viewport=size, device_scale_factor=2, service_workers="block"
    )
    await context.add_init_script(
        f"localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});"
        "localStorage.setItem('dockedSidebar', '\"always_hidden\"');"
    )
    return await context.new_page()


async def shoot(page: Page, kind: str, path: Path, edge: int = 16) -> None:
    """Photograph only the elements of one kind, without any metadata."""
    box = await page.evaluate(BOX, kind)
    clip = {
        "x": max(box["x"] - edge, 0),
        "y": max(box["y"] - edge, 0),
        "width": box["width"] + 2 * edge,
        "height": box["height"] + 2 * edge,
    }
    tidy(await page.screenshot(clip=clip), path)


def tidy(png: bytes, path: Path) -> None:
    """Save the pixels and nothing else."""
    Image.open(BytesIO(png)).convert("RGB").save(path, optimize=True)
    print("saved", path.relative_to(ROOT))


async def dashboard(api: Api, browser: Browser) -> None:
    """The dashboard HECS builds, and the plan on its own."""
    await api.call("POST", "/api/services/sim_house/set", {"soc": 60, "car_soc": 35})
    control = {"entity_id": "switch.hecs_control"}
    await api.call("POST", "/api/services/switch/turn_on", control)
    print("giving the car and the pumps three minutes to start")
    await asyncio.sleep(180)
    built = await api.call(
        "POST", "/api/services/hecs/get_dashboard?return_response", {}
    )
    cars = await api.call(
        "POST", "/api/services/hecs/get_dashboard?return_response", {"view": "cars"}
    )
    views = [yaml.safe_load(b["service_response"]["yaml"]) for b in (built, cars)]
    path = {"url_path": "hecs-demo"}
    _, saved = await ask(  # the first one fails when it is already there
        api,
        {
            "type": "lovelace/dashboards/create",
            "title": "HECS",
            "mode": "storage",
            "show_in_sidebar": True,
            **path,
        },
        {
            "type": "lovelace/config/save",
            "config": {"views": views},
            **path,
        },
    )
    print("dashboard:", saved.get("error", "saved"))
    page = await open_page(browser, api, {"width": 1500, "height": 2000})
    await page.goto(f"{api.base}/hecs-demo")
    await page.wait_for_timeout(12_000)
    await shoot(page, "hui-card", IMAGES / "dashboard.png")
    await page.goto(f"{api.base}/hecs-demo/energy-cars")
    await page.wait_for_timeout(12_000)
    await shoot(page, "hui-card", IMAGES / "cars.png")
    card = await api.call(
        "POST", "/api/services/hecs/get_control_card?return_response", {}
    )
    path = {"url_path": "hecs-control"}
    view = {
        "title": "Control",
        "type": "panel",
        "cards": [yaml.safe_load(card["service_response"]["yaml"])],
    }
    _, saved = await ask(
        api,
        {
            "type": "lovelace/dashboards/create",
            "title": "HECS control",
            "mode": "storage",
            "show_in_sidebar": False,
            **path,
        },
        {"type": "lovelace/config/save", "config": {"views": [view]}, **path},
    )
    print("control card:", saved.get("error", "saved"))
    page = await open_page(browser, api, {"width": 520, "height": 2600})
    await page.goto(f"{api.base}/hecs-control")
    await page.wait_for_timeout(12_000)
    await shoot(page, "hui-card", IMAGES / "control.png", 8)
    states = await api.call("GET", "/api/states")
    image = next(s for s in states if s["entity_id"].startswith("image."))
    address = api.base + image["attributes"]["entity_picture"]
    page = await open_page(browser, api, {"width": 1200, "height": 700})
    await page.set_content(f'<body style="margin:0"><img id="plan" src="{address}">')
    await page.wait_for_timeout(3000)
    tidy(await page.locator("#plan").screenshot(), IMAGES / "plan.png")


async def wizard(api: Api, browser: Browser, steps: Path) -> None:
    """Go through the whole set-up like a person, with a picture of every page."""
    await ask(api, {"type": "energy/save_prefs", "energy_sources": ENERGY})
    page = await open_page(browser, api, {"width": 900, "height": 1300})
    page.on("pageerror", lambda error: print("   page error:", error))
    await page.goto(f"{api.base}/config/integrations/dashboard/add?domain=hecs")
    await page.get_by_role("button", name="OK", exact=True).click()
    before = ""
    visits: dict[str, int] = {}
    for number in range(40):
        for _ in range(15):
            await page.wait_for_timeout(1000)
            words = await page.evaluate(TEXT)
            if words != before:
                break
        await page.wait_for_timeout(700)
        words = await page.evaluate(TEXT)
        print(number, words[:900] or "(closed)")
        title = words.split(" | ")[0]
        visit = visits[title] = visits.get(title, -1) + 1
        for label, value in dict(enumerate(TYPE.get(title, []))).get(visit, {}).items():
            field = page.get_by_role("spinbutton", name=label)
            field = field.or_(page.get_by_role("textbox", name=label))
            await field.first.fill(value)
            await page.keyboard.press("Tab")
        await page.screenshot(path=steps / f"{number:02}.png")
        if title == BEST_PAGE:
            # Only the wizard itself, on a plain background.
            hide = "(on) => document.querySelector('home-assistant').shadowRoot"
            hide += ".querySelector('home-assistant-main').style.opacity = on ? 0 : 1"
            await page.evaluate(hide, True)
            await page.wait_for_timeout(300)
            await shoot(page, "dialog", IMAGES / "wizard.png", 32)
            await page.evaluate(hide, False)
        button = page.get_by_role("button", name=NEXT).or_(page.get_by_text(ONWARD))
        if words == before or not await button.count():
            break
        before = words
        await button.last.click()


async def main() -> int:
    """Log in, open a browser, take the pictures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("what", nargs="?", choices=("ready", "wizard"), default="ready")
    parser.add_argument("--port", type=int, default=8199)
    parser.add_argument("--steps", type=Path, default=ROOT / "dev" / ".steps")
    args = parser.parse_args()
    args.steps.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession() as session, async_playwright() as play:
        api = Api(session, args.port)
        await api.login()
        browser = await play.chromium.launch()
        if args.what == "wizard":
            await wizard(api, browser, args.steps)
        else:
            await dashboard(api, browser)
        await browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
