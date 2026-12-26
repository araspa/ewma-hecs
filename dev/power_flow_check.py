# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Smoke test the shipped power-flow card in offline Chromium with made-up readings.

    python dev/power_flow_check.py
    python dev/power_flow_check.py --image docs/images/power-flow.png
    python dev/power_flow_check.py --gallery docs/images

Needs Playwright and its Chromium browser. Never connects to Home Assistant.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from playwright.async_api import Locator, Page, async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "custom_components/hecs/power-flow.js"
TAG = "hecs-power-flow"
WIDTHS = (320, 390, 520, 800)
POWER = re.compile(r"(\d+(?:\.\d+)?)\s*(k?W)\b", re.I)
DEVICES = {
    "car": ("Electric car", 1420),
    "pool": ("Pool pump", 520),
    "hvac": ("Cooling", 610),
    "water": ("Hot water", 120),
    "load": ("Ventilation", 30),
    "appliance": ("Dishwasher", 100),
}


def require(ok: object, message: str) -> None:
    """Fail even if Python optimisation is enabled."""
    if not ok:
        raise RuntimeError(message)


def fixture(*devices: str, solar: bool = True, battery: bool = True) -> dict[str, Any]:
    """4.90 kW solar supplies a 2.85 kW home, 1.23 kW battery and 820 W export."""
    states: dict[str, dict[str, Any]] = {}

    def entity(
        name: str, value: str | int | float, unit: str = "", domain: str = "sensor"
    ) -> str:
        entity_id = f"{domain}.example_{name}"
        states[entity_id] = {
            "entity_id": entity_id,
            "state": str(value),
            "attributes": {"unit_of_measurement": unit} if unit else {},
        }
        return entity_id

    ids = {
        "house_power": entity("house_power", 2850, "W"),
        "flow_grid_house": entity("flow_grid_house", 0 if solar else 2.85, "kW"),
    }
    if solar:
        ids["flow_solar_house"] = entity("flow_solar_house", 2.85, "kW")
        ids["flow_solar_grid"] = entity("flow_solar_grid", 820, "W")
    if battery:
        ids["level"] = entity("level", 67, "%")
        for key in ("flow_grid_battery", "flow_battery_house", "flow_battery_grid"):
            ids[key] = entity(key, 0, "kW")
        if solar:
            ids["flow_solar_battery"] = entity("flow_solar_battery", 1230, "W")
    totals = {"grid_in": 0.0 if solar else 2.85, "grid_out": 0.82 if solar else 0.0}
    if solar:
        totals["solar"] = 4.90 if battery else 3.67
    if battery:
        totals.update(battery_in=1.23 if solar else 0.0, battery_out=0.0)
    states[ids["house_power"]]["attributes"].update(
        flow_power_kw=totals,
        flow_power_valid=True,
        flow_sample_time=datetime.now(UTC).isoformat(),
    )
    parts = []
    for kind in devices:
        label, watts = DEVICES[kind]
        part = {
            "key": kind,
            "name": label,
            "kind": kind,
            "power": entity(kind, watts, "W"),
        }
        if kind == "car":
            part.update(
                soc=entity("soc", 53, "%"),
                plugged=entity("plugged", "on", domain="binary_sensor"),
                status=entity("status", "charging"),
                tracker=entity("tracker", "home", domain="device_tracker"),
            )
        if kind == "hvac":
            part["temperature"] = entity("temperature", 23, "°C")
        parts.append(part)
    return {
        "config": {
            "type": f"custom:{TAG}",
            "entities": ids,
            "solar": solar,
            "battery": battery,
            "devices": parts,
        },
        "hass": {
            "connected": True,
            "config": {"time_zone": "UTC"},
            "themes": {"darkMode": False},
            "locale": {"language": "en"},
            "states": states,
        },
    }


async def mount(page: Page, sample: dict[str, Any]) -> Locator:
    """Render the installed class without the Home Assistant shell."""
    await page.evaluate(
        """({config, hass}) => {
        const card = document.createElement("hecs-power-flow");
        card.setConfig(config);
        document.body.replaceChildren(card);
        card.hass = hass;
    }""",
        sample,
    )
    card = page.locator(TAG)
    await expect(card).to_be_visible()
    return card


def node(card: Locator, key: str) -> Locator:
    """Find a meter by its stable logical key."""
    return card.locator(f'button[data-key="{key}"]')


async def watts(card: Locator, key: str, expected: int) -> None:
    """Check rendered units and amount, separately from the card's formatter."""
    text = (await node(card, key).inner_text()).replace(",", "")
    values = [
        float(n) * (1000 if unit.lower() == "kw" else 1)
        for n, unit in POWER.findall(text)
    ]
    require(
        any(abs(n - expected) <= 5 for n in values),
        f"{key} expected {expected} W, got {text!r}",
    )


async def check_layout(card: Locator, width: int, labels: dict[str, str]) -> None:
    """Check readable labels, touch target sizes and layout after resizing."""
    for key, name in labels.items():
        button = node(card, key)
        await expect(button).to_be_visible()
        await expect(button).to_have_accessible_name(re.compile(re.escape(name), re.I))
    layout = await card.evaluate("""async e => {
        await new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)));
        const r = e.shadowRoot;
        const bounds = e.getBoundingClientRect();
        const nodes = [...r.querySelectorAll("button[data-key]")].filter(n=>n.getClientRects().length);
        const bad = [];
        const areas = [];
        for (const n of nodes) {
            const b = n.getBoundingClientRect();
            for (const other of areas) {
                if (Math.min(b.right, other.right)-Math.max(b.left,other.left)>1 &&
                    Math.min(b.bottom,other.bottom)-Math.max(b.top,other.top)>1)
                    bad.push(n.dataset.key + " overlaps another node");
            }
            areas.push(b);
            if (b.width < 24 || b.height < 24 || b.left < bounds.left-1 || b.top < bounds.top-1 ||
                b.right > bounds.right+1 || b.bottom > bounds.bottom+1 ||
                n.scrollWidth > n.clientWidth+1 || n.scrollHeight > n.clientHeight+1)
                bad.push(n.dataset.key);
        }
        return {width:Math.round(bounds.width),height:Math.round(bounds.height),
            overflow: Math.max(0,document.documentElement.scrollWidth-innerWidth,e.scrollWidth-e.clientWidth),
            labels:Object.fromEntries(nodes.map(n=>[n.dataset.key,n.innerText.toLowerCase()])),bad};
    }""")
    require(
        0 < layout["width"] <= width
        and layout["height"] > 0
        and not layout["overflow"]
        and not layout["bad"]
        and set(layout["labels"]) == set(labels),
        f"Layout error at {width}px: {layout}",
    )
    for key, name in labels.items():
        require(
            name.lower() in layout["labels"][key], f"Missing visible label {name!r}"
        )
    print(
        f"{layout['width']} x {layout['height']} px, {len(labels)} nodes, no overflow"
    )


async def check_main(card: Locator, sample: dict[str, Any]) -> None:
    """Check measured totals, legacy route sums and recovery without reloading."""
    hass = sample["hass"]
    ids = sample["config"]["entities"]
    home = hass["states"][ids["house_power"]]
    main = {"home": 2850, "solar": 4900, "grid": 820, "battery": 1230}

    async def refresh() -> None:
        await card.evaluate("(e,h) => {e.hass=h;}", hass)

    async def totals() -> None:
        for key, value in main.items():
            await watts(card, key, value)
        await expect(node(card, "grid")).to_contain_text("Export")

    await totals()
    attrs = home["attributes"]
    for changes in (
        {"flow_power_valid": False, "flow_power_kw": {}},
        {"flow_sample_time": "2020-01-01T00:00:00Z"},
        {"flow_sample_time": "2100-01-01T00:00:00Z"},
        {"flow_sample_time": None},
        {"flow_sample_time": "invalid"},
        {"flow_power_kw": {"grid_in": -1}},
        {"unit_of_measurement": "kWh"},
        {},
    ):
        hass["connected"] = bool(changes)
        home["attributes"] = {**attrs, **changes}
        await refresh()
        for key in main:
            target = node(card, key)
            await expect(target).to_contain_text("Unavailable")
            require(
                not POWER.search(await target.inner_text()),
                f"Stale {key} power still visible",
            )
        if not changes:
            await expect(node(card, "car")).to_contain_text("Unavailable")
        hass["connected"] = True
        home["attributes"] = attrs
        await refresh()
        await totals()

    home["attributes"] = {
        **attrs,
        "flow_power_kw": {**attrs["flow_power_kw"], "grid_in": 2, "grid_out": 2.82},
    }
    await refresh()
    await expect(card.locator(".alert")).to_contain_text("differ from meter totals")
    await expect(node(card, "grid")).to_contain_text("2.82 kW")
    home["attributes"] = attrs
    # A missing route does not invalidate a measured total.
    solar = hass["states"][ids["flow_solar_house"]]
    solar["state"] = "unavailable"
    await refresh()
    await totals()
    # Older HECS configurations have only the seven directed flow sensors.
    home["attributes"] = {"unit_of_measurement": "W"}
    await refresh()
    await expect(node(card, "solar")).to_contain_text("Unavailable")
    solar["state"] = "2.85"
    await refresh()
    await totals()
    home["attributes"] = attrs
    await refresh()
    print(
        "Measured totals and seven-path fallback passed, including missing, stale and disconnected readings"
    )


async def exercise(page: Page) -> None:
    """Use the same mounted card for live changes, loss of signal and recovery."""
    sample = fixture(*DEVICES)
    card = await mount(page, sample)
    labels = {"home": "Home", "grid": "Grid", "battery": "Battery", "solar": "Solar"}
    labels.update({k: name for k, (name, _) in DEVICES.items()})
    for width in WIDTHS:
        await page.set_viewport_size({"width": width, "height": 1400})
        await check_layout(card, width, labels)
    await check_main(card, sample)
    # Two independent cars, a thermostat without a compressor meter, and a clamp.
    second = fixture("car", "car", "hvac", "pool")
    car1, car2, climate, pump = second["config"]["devices"]
    states = second["hass"]["states"]
    car2.update(key="second", name="Second car", tracker="device_tracker.second")
    states[car2["tracker"]] = {"state": "not_home", "attributes": {}}
    climate.pop("power")
    climate.pop("temperature")
    climate["climate"] = "climate.example"
    second["hass"]["config"]["unit_system"] = {"temperature": "°C"}
    states[climate["climate"]] = {
        "state": "cool",
        "attributes": {"current_temperature": 23.5, "hvac_action": "idle"},
    }
    states[pump["power"]]["attributes"]["unit_of_measurement"] = "A"
    two = await mount(page, second)
    await watts(two, car1["key"], 1420)
    await expect(node(two, "second")).to_contain_text("Away")
    await expect(node(two, "hvac")).to_contain_text("Idle")
    await expect(node(two, "hvac")).to_contain_text("23.5°C")
    await expect(node(two, "hvac")).to_be_disabled()
    await expect(node(two, "pool")).to_contain_text("Unavailable")
    print("Two cars, unmetered thermostat and amp-only clamp passed")
    card = await mount(page, sample)
    await watts(card, "car", 1420)
    home = node(card, "home")
    await home.focus()
    await page.keyboard.press("Enter")
    ids = sample["config"]["entities"]
    require(
        await page.evaluate("window.opened") == [ids["house_power"]],
        "Wrong source or duplicate activation",
    )
    state = sample["hass"]["states"]

    async def update(entity_id: str, value: str, unit: str | None = None) -> None:
        state[entity_id]["state"] = value
        if unit:
            state[entity_id]["attributes"]["unit_of_measurement"] = unit
        await card.evaluate("(e,h) => {e.hass=h;}", sample["hass"])

    await update(ids["house_power"], "2.85", "kW")
    await watts(card, "home", 2850)
    for value in ("unknown", "unavailable"):
        await update(ids["house_power"], value)
        await expect(home).to_contain_text("Unavailable")
        require(
            not POWER.search(await home.inner_text()),
            "Missing demand displayed as a number",
        )
    await update(ids["house_power"], "0")
    await watts(card, "home", 0)
    await update(ids["house_power"], "2.85")
    car = sample["config"]["devices"][0]
    for field, absent, present in (
        ("status", "away", "charging"),
        ("plugged", "off", "on"),
        ("tracker", "not_home", "home"),
    ):
        await update(car[field], absent)
        text = await node(card, "car").inner_text()
        require(
            not POWER.search(text), f"Away power shown with {field}={absent}: {text}"
        )
        await update(car[field], present)
        await watts(card, "car", 1420)
    # An away car can still report a large public charging power, or its
    # tracker can display a retained home state after losing updates.
    state[car["status"]]["attributes"]["home_confirmed"] = False
    await update(car["power"], "180000")
    await expect(node(card, "car")).to_contain_text("Location unknown")
    require(
        not POWER.search(await node(card, "car").inner_text()),
        "Remote charge shown at home",
    )
    state[car["status"]]["attributes"]["home_confirmed"] = True
    await update(car["power"], "1420")
    await watts(card, "car", 1420)
    # Home Assistant never tells a browser when the tracker last reported, so
    # "home" may be hours old. Only the HECS car status can confirm it, and one
    # that was turned off after the card was saved, or has no value, does not.
    confirmed = state[car["status"]]
    for status in (None, "unavailable", "unknown"):
        if status is None:
            del state[car["status"]]
        else:
            state[car["status"]] = {"state": status, "attributes": {}}
        await update(car["tracker"], "home")
        text = await node(card, "car").inner_text()
        require(
            "Location unknown" in text and not POWER.search(text),
            f"Charging shown at home with car status {status}: {text!r}",
        )
        state[car["status"]] = confirmed
        await update(car["tracker"], "home")
        await watts(card, "car", 1420)
    await update(car["plugged"], " Not-Connected ")
    await expect(node(card, "car")).to_contain_text("Check plug")
    await update(car["power"], "0")
    await expect(node(card, "car")).to_contain_text("Unplugged")
    await update(car["plugged"], "on")
    await update(car["power"], "1420")
    await expect(node(card, "car")).to_contain_text("53%")
    await update(car["soc"], "unknown")
    await expect(node(card, "car")).not_to_contain_text("%")
    await watts(card, "car", 1420)
    running = await card.evaluate("""e=>e.shadowRoot.getAnimations({subtree:true})
        .filter(a=>a.playState==="running" && a.effect.getTiming().iterations===Infinity).length""")
    require(not running, "Continuous animations under reduced motion")
    print("Keyboard, W and kW conversion, car location, plug and reduced motion passed")
    for solar, battery in ((False, False), (False, True), (True, False)):
        card = await mount(page, fixture(solar=solar, battery=battery))
        shown = {"home": "Home", "grid": "Grid"}
        if solar:
            shown["solar"] = "Solar"
        if battery:
            shown["battery"] = "Battery"
        await check_layout(card, WIDTHS[-1], shown)


async def turned_off(page: Page) -> None:
    """HECS leaves a turned off sensor out of the card. The rest must still work."""
    for key, reason in (
        ("flow_grid_house", "Some flow readings are unavailable."),
        ("house_power", "House usage now"),
    ):
        sample = fixture("car")
        del sample["config"]["entities"][key]
        error = await page.evaluate(
            """config => {
                try { document.createElement("hecs-power-flow").setConfig(config); }
                catch (err) { return err.message; }
            }""",
            sample["config"],
        )
        require(not error, f"Configuration error without {key}: {error}")
        card = await mount(page, sample)
        await expect(card.locator(".alert")).to_contain_text(reason)
        await watts(card, "car", 1420)
    # Without the site sample no main reading may pass for a current one.
    for key in ("home", "grid", "battery", "solar"):
        await expect(node(card, key)).to_contain_text("Unavailable")
        require(
            not POWER.search(await node(card, key).inner_text()),
            f"{key} power shown without the site sample",
        )
    require(
        await page.evaluate("""() => {
            try { document.createElement("hecs-power-flow").setConfig({}); }
            catch { return true; }
        }"""),
        "Accepted a card with no entities",
    )
    print("Turned off sensors passed")


async def wrong_clock(page: Page) -> None:
    """A device with the wrong time says so when that hides the readings."""
    # HECS samples now. A clock 90 s slow sees that sample 90 s in the future,
    # and one 6 minutes fast sees it 360 s in the past. The limits are 60 s and 300 s.
    for ahead, reason in (
        (50, ""),
        (-240, ""),
        (90, "The clock on this device is behind Home Assistant."),
        (-360, "check the clock on this device"),
    ):
        sample = fixture()
        home = sample["config"]["entities"]["house_power"]
        sample["hass"]["states"][home]["attributes"]["flow_sample_time"] = (
            datetime.now(UTC) + timedelta(seconds=ahead)
        ).isoformat()
        card = await mount(page, sample)
        alert = await card.locator(".alert").text_content() or ""
        if reason:
            require(reason in alert, f"Sample {ahead} s ahead: {alert!r}")
            await expect(node(card, "home")).to_contain_text("Unavailable")
        else:
            require(not alert, f"Sample {ahead} s ahead: {alert!r}")
            await watts(card, "home", 2850)
    print("Wrong device clock passed")


async def reading_from_elsewhere(page: Page) -> None:
    """Charging power that HECS cannot place at home is not drawn from Home."""
    # Made up: the car drove home from a public charger, Home uses 0.6 kW, and
    # only the tracker has reported since. HECS then says plugged None. Next the
    # plug reports too, while the charger still says 50 kW: Home charging power
    # stays unknown. A real 420 W at home is part of the 600 W and must show.
    for plugged, home_power, power, seen in (
        (True, "0.42", "420", "420 W"),
        # The raw meter can update before HECS validates a new reading. A
        # previous zero or unrelated numeric value is no proof of this charge.
        (True, "0", "50000", "Power unknown"),
        (True, "0.42", "50000", "Power unknown"),
        (True, "0.42", "421", "421 W"),
        (True, "NaN", "50000", "Power unknown"),
        (True, None, "420", "420 W"),
        (None, "0", "0", "0 W"),
        (None, None, "50000", "Plug unknown"),
        (None, "unknown", "50000", "Plug unknown"),
        (True, "unknown", "50000", "Power unknown"),
        (True, "unavailable", "50000", "Power unknown"),
    ):
        sample = fixture("car", solar=False, battery=False)
        states = sample["hass"]["states"]
        ids = sample["config"]["entities"]
        home = states[ids["house_power"]]
        home["state"] = "600"
        home["attributes"]["flow_power_kw"] = {"grid_in": 0.6, "grid_out": 0}
        states[ids["flow_grid_house"]]["state"] = "0.6"
        car = sample["config"]["devices"][0]
        states[car["power"]]["state"] = power
        states[car["status"]]["attributes"] = {
            "home_confirmed": True,
            "plugged": plugged,
        }
        if home_power is not None:
            car["home_power"] = "sensor.example_home_charge_power"
            states[car["home_power"]] = {
                "state": home_power,
                "attributes": {"unit_of_measurement": "kW"},
            }
        card = await mount(page, sample)
        case = f"plugged {plugged}, home charging power {home_power}, meter {power} W"
        lines = (await node(card, "car").inner_text()).split("\n")
        require(
            lines == ["Electric car", "53%", seen], f"Car circle with {case}: {lines}"
        )
        arrows = await card.evaluate(
            """e => [...e.shadowRoot.querySelectorAll(".arrow")]
                .filter(a => getComputedStyle(a).visibility === "visible").length"""
        )
        # Grid to Home always flows here. The car adds an arrow only with power.
        require(
            arrows == 1 + (seen in ("420 W", "421 W")), f"{arrows} arrows with {case}"
        )
        await watts(card, "home", 600)
        # The raw meter stays in the details, wherever the car is.
        row = card.locator("button.line", has_text="charger reading (any location)")
        require(
            await row.locator("b").text_content() == f"{power} W",
            f"Raw charger reading missing with {case}",
        )
    # HECS can prove the reading later without any change of the raw meter.
    states[car["power"]]["state"] = "7000"
    states[car["home_power"]]["state"] = "unknown"
    await card.evaluate("(e,h) => {e.hass=h;}", sample["hass"])
    await expect(node(card, "car")).to_contain_text("Power unknown")
    await card.evaluate(
        """(e, id) => {
        const states = {...e.ha.states, [id]: {...e.ha.states[id], state: "7"}};
        e.hass = {...e.ha, states};
    }""",
        car["home_power"],
    )
    await watts(card, "car", 7000)
    print("Charging power from another place passed")


async def plug_words(page: Page) -> None:
    """A plug that says not connected is unplugged, however the words are joined."""
    # The card names a disagreement from 300 W up, as HECS counts that as charging.
    for word, idle, busy in (
        ("connected", "0 W", "7.2 kW"),
        ("Charging", "0 W", "7.2 kW"),
        ("not_connected", "Unplugged", "Check plug"),
        ("no car", "Unplugged", "Check plug"),
        ("not connected", "Unplugged", "Check plug"),
        ("Vehicle Not Connected", "Unplugged", "Check plug"),
        ("not plugged in", "Unplugged", "Check plug"),
        ("no vehicle", "Unplugged", "Check plug"),
        ("EV-disconnected", "Unplugged", "Check plug"),
        ("ev_disconnected", "Unplugged", "Check plug"),
    ):
        for power, seen in ((0, idle), (7200, busy)):
            sample = fixture("car")
            states = sample["hass"]["states"]
            car = sample["config"]["devices"][0]
            states[car["plugged"]]["state"] = word
            states[car["power"]]["state"] = str(power)
            card = await mount(page, sample)
            lines = (await node(card, "car").inner_text()).split("\n")
            require(
                lines == ["Electric car", "53%", seen],
                f"Plug says {word!r} at {power} W: {lines}",
            )
    print("Plug words passed")


async def below_zero(page: Page) -> None:
    """A meter that answers is never called unavailable, also below zero."""
    # Up to 5 W below zero is noise of an idle meter. More means that the clamp
    # faces the wrong way or that the meter is the wrong one. No answer stays
    # Unavailable. Every value is typed here, none comes from the card.
    for power, unit, seen in (
        ("0", "W", "0 W"),
        ("520", "W", "520 W"),
        ("unknown", "W", "Unavailable"),
        ("-2", "A", "Unavailable"),
        ("-0.4", "W", "0 W"),
        ("-5", "W", "0 W"),
        ("-0.003", "kW", "0 W"),
        ("-6", "W", "Check meter"),
        ("-1.2", "kW", "Check meter"),
    ):
        sample = fixture("car", "pool")
        states = sample["hass"]["states"]
        for device in sample["config"]["devices"]:
            state = states[device["power"]]
            state["state"] = power
            state["attributes"]["unit_of_measurement"] = unit
        card = await mount(page, sample)
        for key, rest in (("car", ["Electric car", "53%"]), ("pool", ["Pool pump"])):
            lines = (await node(card, key).inner_text()).split("\n")
            require(lines == [*rest, seen], f"Meter reads {power} {unit}: {lines}")
        arrows = await card.evaluate(
            """e => [...e.shadowRoot.querySelectorAll(".arrow")]
                .filter(a => getComputedStyle(a).visibility === "visible").length"""
        )
        # Solar flows to Home, battery and grid. Only 520 W adds car and pump.
        require(arrows == 3 + 2 * (seen == "520 W"), f"{arrows} arrows at {power}")
        # Home comes from HECS, never from a device meter.
        await watts(card, "home", 2850)
    # The circle opens the meter to check.
    await page.evaluate("window.opened.length = 0")
    await node(card, "pool").click()
    opened = await page.evaluate("window.opened")
    require(opened == [device["power"]], f"Check meter opened {opened}")
    # An unplugged or absent car says so, whatever its meter reads.
    states[sample["config"]["devices"][0]["plugged"]]["state"] = "off"
    await card.evaluate("(e,h) => {e.hass=h;}", sample["hass"])
    await expect(node(card, "car")).to_contain_text("Unplugged")
    print("Readings below zero passed")


async def no_unit(page: Page) -> None:
    """A power sensor without a unit reads as W, as HECS itself reads it."""
    # Only the device class says that it is power. Amps or a bare number stay
    # unknown, and a unit that is there always counts.
    for attributes, seen in (
        ({"device_class": "power", "unit_of_measurement": "W"}, "3.4 kW"),
        ({"device_class": "power", "unit_of_measurement": "A"}, "Unavailable"),
        ({"device_class": "current"}, "Unavailable"),
        ({}, "Unavailable"),
        ({"device_class": "power"}, "3.4 kW"),
        ({"device_class": "power", "unit_of_measurement": None}, "3.4 kW"),
    ):
        sample = fixture("car", "pool")
        for device in sample["config"]["devices"]:
            state = sample["hass"]["states"][device["power"]]
            state.update(state="3400", attributes=attributes)
        card = await mount(page, sample)
        for key, rest in (("car", ["Electric car", "53%"]), ("pool", ["Pool pump"])):
            lines = (await node(card, key).inner_text()).split("\n")
            require(lines == [*rest, seen], f"3400 with {attributes}: {lines}")
    print("Power without a unit passed")


async def power_units(page: Page) -> None:
    """A meter shows in every unit of power that HECS itself reads."""
    # 1 BTU per hour is 0.293 W, so 10000 of them are 2.93 kW and 500 are
    # 146.5 W. Giga is 10 to the power 9 and tera 10 to the power 12. A BTU
    # alone is energy and VA is not W, so both stay unknown.
    for value, unit, seen in (
        ("3400", "W", "3.4 kW"),
        ("3.4", "kW", "3.4 kW"),
        ("0.0034", "MW", "3.4 kW"),
        ("520000", "mW", "520 W"),
        ("3400", "BTU", "Unavailable"),
        ("3400", "VA", "Unavailable"),
        ("unknown", "BTU/h", "Unavailable"),
        ("10000", "BTU/h", "2.93 kW"),
        ("500", "BTU/h", "147 W"),
        ("0", "BTU/h", "0 W"),
        ("-100", "BTU/h", "Check meter"),
        ("0.0000034", "GW", "3.4 kW"),
        ("3.4e-9", "TW", "3.4 kW"),
        # What rounds to 1,000 W is 1 kW, and what rounds to 999 W stays in W.
        ("999.4", "W", "999 W"),
        ("1000", "W", "1 kW"),
        ("1006", "W", "1.01 kW"),
        ("999.6", "W", "1 kW"),
        ("999.5", "W", "1 kW"),
        ("0.9996", "kW", "1 kW"),
    ):
        sample = fixture("car", "pool")
        for device in sample["config"]["devices"]:
            sample["hass"]["states"][device["power"]].update(
                state=value,
                attributes={"device_class": "power", "unit_of_measurement": unit},
            )
        card = await mount(page, sample)
        for key, rest in (("car", ["Electric car", "53%"]), ("pool", ["Pool pump"])):
            lines = (await node(card, key).inner_text()).split("\n")
            require(lines == [*rest, seen], f"{value} {unit}: {lines}")
    # The owner can show House usage now in any of these units too.
    sample = fixture()
    home = sample["hass"]["states"][sample["config"]["entities"]["house_power"]]
    home["state"] = "10000"
    home["attributes"]["unit_of_measurement"] = "BTU/h"
    await watts(await mount(page, sample), "home", 2931)
    print("Every unit of power passed")


async def number_style(page: Page) -> None:
    """Every number on the card follows the number format of the user's profile."""
    # Typed from the examples in the Home Assistant profile: 1,234,567.89 is
    # comma_decimal, 1.234.567,89 decimal_comma, 1 234 567,89 space_comma and
    # 1'234'567.89 quote_decimal. The browser of this check is American.
    sample = fixture("car", "pool", "hvac", "water")
    states, ids = sample["hass"]["states"], sample["config"]["entities"]
    car, pump, cooling, water = sample["config"]["devices"]
    states[ids["level"]]["state"] = "67.5"
    states[car["soc"]]["state"] = "53.25"
    states[pump["power"]]["state"] = "1234500"
    states[cooling["temperature"]]["state"] = "23.5"
    del water["power"]
    water["climate"] = "climate.example"
    sample["hass"]["config"]["unit_system"] = {"temperature": "°C"}
    states["climate.example"] = {
        "state": "heat",
        "attributes": {"current_temperature": 48.5},
    }

    async def check(card: Locator, large: str, point: str, case: str) -> None:
        for key, want in (
            ("home", "Home 2.85 kW"),
            ("solar", "Solar 4.9 kW"),
            ("grid", "Grid Export 820 W"),
            ("battery", "Battery 67.5% ↓ 1.23 kW"),
            ("car", "Electric car 53.25% 1.42 kW"),
            ("hvac", "Cooling 23.5°C 610 W"),
            ("water", "Hot water 48.5°C Heat mode"),
        ):
            text = " ".join((await node(card, key).inner_text()).split())
            require(
                sorted(text.split()) == sorted(want.replace(".", point).split()),
                f"{key} with {case}: {text!r}",
            )
        # A browser may put a narrow space or a curly mark between the thousands.
        text = " ".join((await node(card, "pool").inner_text()).split())
        text = text.replace("\u2019", "'")
        require(text == f"Pool pump {large} kW", f"pool with {case}: {text!r}")
        spoken = await node(card, "battery").get_attribute("aria-label")
        want = "Battery, 67.5%, Charging 1.23 kW, Discharging 0 W"
        require(
            spoken == want.replace("7.5", f"7{point}5").replace("1.23", f"1{point}23"),
            f"battery name with {case}: {spoken!r}",
        )
        note = await card.locator("details .note").last.text_content()
        want = "Grid import 0 W · export 820 W · "
        want += f"Battery charging 1{point}23 kW · discharging 0 W"
        require(note == want, f"totals with {case}: {note!r}")

    for language, style, large, point in (
        ("de", "none", "1234.5", "."),
        ("en", "decimal_comma", "1.234,5", ","),
        ("en", None, "1,234.5", "."),
        ("en", "language", "1,234.5", "."),
        ("en", "comma_decimal", "1,234.5", "."),
        ("de", "comma_decimal", "1,234.5", "."),
        ("de", "quote_decimal", "1'234.5", "."),
        ("de", "system", "1,234.5", "."),
        ("en", "space_comma", "1 234,5", ","),
        ("de", "language", "1.234,5", ","),
        ("de", None, "1.234,5", ","),
    ):
        sample["hass"]["locale"] = {"language": language}
        if style:
            sample["hass"]["locale"]["number_format"] = style
        card = await mount(page, sample)
        await check(card, large, point, f"{language}, {style}")
    # A change in the profile shows at once, with the same readings.
    for style, large, point in (
        ("comma_decimal", "1,234.5", "."),
        ("decimal_comma", "1.234,5", ","),
    ):
        await card.evaluate(
            "(e, s) => {e.hass = {...e.ha, locale: {...e.ha.locale, number_format: s}};}",
            style,
        )
        await check(card, large, point, f"a change to {style}")
    # Nothing is not less than nothing.
    states[pump["power"]]["state"] = "-0.0"
    states[cooling["temperature"]]["state"] = "-0.001"
    card = await mount(page, sample)
    for key, want in (("pool", "Pool pump 0 W"), ("hvac", "Cooling 0°C 610 W")):
        text = " ".join((await node(card, key).inner_text()).split())
        require(text == want, f"{key} at zero: {text!r}")
    print("Number format passed")


async def opened_reading(page: Page) -> None:
    """Solar, Grid and Battery open a reading of their own, never Home's use."""
    # Made-up paths in kW, the rest are 0. Each circle opens the path that
    # carries most of its power, read off the numbers here. "off" is a path
    # sensor that was turned off after the card was saved.
    for flows, off, level, expected in (
        (
            {"solar_house": 2.85, "solar_battery": 1.23, "solar_grid": 0.82},
            (),
            True,
            {
                "home": "house_power",
                "solar": "flow_solar_house",
                "grid": "flow_solar_grid",
                "battery": "level",
            },
        ),
        (
            {"solar_house": 0.6, "solar_battery": 4.4},
            (),
            False,
            {
                "home": "house_power",
                "solar": "flow_solar_battery",
                "grid": "flow_grid_house",
                "battery": "flow_solar_battery",
            },
        ),
        (
            {"grid_house": 0.6, "grid_battery": 4.4},
            (),
            False,
            {
                "home": "house_power",
                "solar": "flow_solar_house",
                "grid": "flow_grid_battery",
                "battery": "flow_grid_battery",
            },
        ),
        (
            {"battery_house": 0.6, "battery_grid": 3.0},
            (),
            False,
            {
                "home": "house_power",
                "grid": "flow_battery_grid",
                "battery": "flow_battery_grid",
            },
        ),
        (
            {"solar_house": 2.0, "solar_grid": 0.5},
            ("flow_solar_house", "flow_solar_grid"),
            False,
            {
                "solar": "flow_solar_battery",
                "grid": "flow_battery_grid",
                "battery": "flow_battery_house",
            },
        ),
    ):
        sample = fixture()
        ids, states = sample["config"]["entities"], sample["hass"]["states"]
        if not level:
            del ids["level"]

        def total(end: int, place: str, paths: dict[str, float] = flows) -> float:
            """Add the made-up paths that leave (0) or reach (1) one place."""
            return sum(
                kw for path, kw in paths.items() if path.split("_")[end] == place
            )

        for key in ids:
            if key.startswith("flow_"):
                states[ids[key]].update(
                    state=str(flows.get(key.removeprefix("flow_"), 0)),
                    attributes={"unit_of_measurement": "kW"},
                )
        home = states[ids["house_power"]]
        home["state"] = str(round(total(1, "house") * 1000))
        home["attributes"]["flow_power_kw"] = {
            "solar": total(0, "solar"),
            "grid_in": total(0, "grid"),
            "grid_out": total(1, "grid"),
            "battery_in": total(1, "battery"),
            "battery_out": total(0, "battery"),
        }
        for key in off:
            del states[ids[key]]
        card = await mount(page, sample)
        for key, source in expected.items():
            await page.evaluate("window.opened.length = 0")
            await node(card, key).click()
            opened = await page.evaluate("window.opened")
            require(
                opened == [f"sensor.example_{source}"],
                f"{key} opened {opened}, not {source}, with {flows}",
            )
    # The last path turned off leaves the sensor that holds the totals.
    sample = fixture(solar=False, battery=False)
    del sample["hass"]["states"]["sensor.example_flow_grid_house"]
    card = await mount(page, sample)
    await page.evaluate("window.opened.length = 0")
    await node(card, "grid").click()
    opened = await page.evaluate("window.opened")
    require(opened == ["sensor.example_house_power"], f"Grid only opened {opened}")
    print("Opened readings passed")


async def climate_words(page: Page) -> None:
    """Every mode and activity Home Assistant defines is named without a meter."""
    # The words are typed from Home Assistant's own lists. An activity comes first.
    for mode, action, seen in (
        ("off", None, "Off"),
        ("heat", None, "Heat mode"),
        ("cool", None, "Cool mode"),
        ("heat_cool", None, "Auto"),
        ("dry", None, "Dry"),
        ("fan_only", None, "Fan"),
        ("cool", "cooling", "Cooling"),
        ("heat", "heating", "Heating"),
        ("cool", "fan", "Fan"),
        ("auto", "idle", "Idle"),
        ("heat", "off", "Off"),
        ("unknown", None, "Unavailable"),
        ("own word", None, "Climate"),
        ("auto", None, "Auto"),
        ("dry", "drying", "Drying"),
        ("heat", "preheating", "Preheating"),
        ("heat", "defrosting", "Defrosting"),
    ):
        sample = fixture("hvac")
        device = sample["config"]["devices"][0]
        del device["power"]
        device["climate"] = "climate.example"
        sample["hass"]["states"]["climate.example"] = {
            "state": mode,
            "attributes": {"hvac_action": action} if action else {},
        }
        card = await mount(page, sample)
        lines = (await node(card, "hvac").inner_text()).split("\n")
        require(
            lines == ["Cooling", "23°C", seen], f"Climate {mode}, {action}: {lines}"
        )
        if seen in ("Preheating", "Defrosting"):
            await page.set_viewport_size({"width": WIDTHS[0], "height": 1400})
            await check_layout(
                card,
                WIDTHS[0],
                {
                    "home": "Home",
                    "grid": "Grid",
                    "solar": "Solar",
                    "battery": "Battery",
                    "hvac": seen,
                },
            )
    print("Climate words passed")


async def arrow_note(page: Page) -> None:
    """The note explains the battery arrows only where the card can draw them."""
    # The arrows stand beside a charge level. Without one the circle says Charging.
    for solar, battery, level, explained in (
        (True, True, True, True),
        (False, True, True, True),
        (False, False, False, False),
        (True, False, False, False),
        (True, True, False, False),
    ):
        sample = fixture(solar=solar, battery=battery)
        if battery and not level:
            del sample["config"]["entities"]["level"]
        card = await mount(page, sample)
        note = await card.locator("details .note").first.text_content() or ""
        home = f"solar {solar}, battery {battery}, level {level}: {note!r}"
        require(note.startswith("Home already includes the devices"), home)
        require(note.endswith("Select a reading for its source or largest path."), home)
        for word in ("battery", "↓", "↑", "charging"):
            require((word in note.lower()) == explained, f"{word} with {home}")
        if battery and solar:
            # 1.23 kW goes from solar to the battery.
            text = await node(card, "battery").inner_text()
            require(("↓" in text) == level, f"Battery arrow with {home}: {text!r}")
    print("Battery arrow note passed")


async def clock_style(page: Page) -> None:
    """The time of the reading follows the clock of the user's profile."""
    # Perth is 8 hours ahead: 10:07 in UTC is 18:07 there, 16:07 is 00:07.
    sample = fixture()
    hass = sample["hass"]
    hass["config"]["time_zone"] = "Australia/Perth"
    home = hass["states"][sample["config"]["entities"]["house_power"]]
    for utc, locale, want in (
        ("10:07", {"language": "en"}, "06:07 PM"),
        ("10:07", {"language": "en", "time_format": "language"}, "06:07 PM"),
        ("10:07", {"language": "en", "time_format": "24"}, "18:07"),
        ("16:07", {"language": "en", "time_format": "24"}, "00:07"),
        ("10:07", {"language": "en-GB"}, "18:07"),
        ("10:07", {"language": "en-GB", "time_format": "12"}, "06:07 pm"),
        ("16:07", {"language": "en-GB", "time_format": "12"}, "12:07 am"),
        # The browser of this check is American.
        ("10:07", {"language": "en-GB", "time_format": "system"}, "06:07 pm"),
    ):
        stamp = f"2031-06-04T{utc}:00Z"
        await page.clock.set_fixed_time(datetime.fromisoformat(stamp))
        home["attributes"]["flow_sample_time"] = stamp
        hass["locale"] = locale
        card = await mount(page, sample)
        # A browser may put a narrow space before PM.
        text = " ".join((await card.locator(".stamp").inner_text()).split())
        require(text == f"HECS {want}", f"{utc} UTC with {locale}: {text!r}")
        await watts(card, "home", 2850)
    # A change in the profile shows at once, with the same readings.
    await card.evaluate(
        "e => {e.hass = {...e.ha, locale: {...e.ha.locale, time_format: '24'}};}"
    )
    await expect(card.locator(".stamp")).to_have_text("HECS 18:07")
    print("Clock style passed")


def gallery_sample(*, night: bool) -> dict[str, Any]:
    """Two independent car meters, a pool pump and a metered climate system."""
    sample = fixture("car", "pool", "hvac")
    config, hass = sample["config"], sample["hass"]
    ids, states = config["entities"], hass["states"]
    hass["themes"]["darkMode"] = night
    hass["locale"]["time_format"] = "24"
    first, pump, climate = config["devices"]
    first["name"] = "Car 1"
    second = {"key": "second", "name": "Car 2", "kind": "car"}
    for field in ("power", "soc", "plugged", "status", "tracker"):
        source = states[first[field]]
        entity_id = second[field] = first[field] + "_2"
        states[entity_id] = {**source, "entity_id": entity_id}
    config["devices"].insert(1, second)
    climate["name"] = "Climate"

    def set_state(entity_id: str, value: str | float) -> None:
        states[entity_id]["state"] = str(value)

    charging, parked = (second, first) if night else (first, second)
    set_state(charging["soc"], 46 if night else 58)
    set_state(charging["power"], 2300 if night else 2760)
    set_state(parked["soc"], 86 if night else 83)
    set_state(parked["power"], 0)
    set_state(parked["tracker"], "home" if night else "not_home")
    set_state(parked["status"], "unplugged" if night else "away")
    set_state(parked["plugged"], "off")
    set_state(pump["power"], 0 if night else 660)
    set_state(climate["power"], 920 if night else 1030)
    set_state(climate["temperature"], 21.8 if night else 23.4)
    set_state(ids["level"], 53 if night else 71)

    # Device meters are part of Home. The remainder is ordinary unmetered demand.
    other = 480 if night else 350
    home = other + sum(int(states[d["power"]]["state"]) for d in config["devices"])
    grid, drain = (1100, 2600) if night else (0, 0)
    export, charge = (0, 0) if night else (600, 2400)
    solar = 0 if night else 7800
    require(solar + grid + drain == home + charge + export, "Unbalanced fixture")
    set_state(ids["house_power"], home)
    set_state(ids["flow_solar_house"], 0 if night else home / 1000)
    set_state(ids["flow_grid_house"], grid / 1000)
    set_state(ids["flow_battery_house"], drain / 1000)
    set_state(ids["flow_solar_grid"], export)
    set_state(ids["flow_solar_battery"], charge)
    states[ids["house_power"]]["attributes"].update(
        flow_sample_time="2026-06-15T20:15:00Z" if night else "2026-06-15T12:35:00Z",
        flow_power_kw={
            "solar": solar / 1000,
            "grid_in": grid / 1000,
            "grid_out": export / 1000,
            "battery_in": charge / 1000,
            "battery_out": drain / 1000,
        },
    )
    return sample


async def gallery(page: Page, directory: Path) -> None:
    """Check the shipped card in both themes before saving its two 2x examples."""
    await page.set_viewport_size({"width": 520, "height": 1200})
    labels = {
        "car": "Car 1",
        "solar": "Solar",
        "second": "Car 2",
        "grid": "Grid",
        "home": "Home",
        "pool": "Pool pump",
        "battery": "Battery",
        "hvac": "Climate",
    }
    images = {}
    for night in (False, True):
        sample = gallery_sample(night=night)
        meter = sample["config"]["entities"]["house_power"]
        stamp = sample["hass"]["states"][meter]["attributes"]["flow_sample_time"]
        await page.clock.set_fixed_time(datetime.fromisoformat(stamp))
        await page.emulate_media(color_scheme="dark" if night else "light")
        # Supply the text colour normally inherited from Home Assistant.
        await page.evaluate(
            """night => {
            document.body.style.setProperty("--primary-text-color", night ? "#edf4fb" : "#172b39");
            document.body.style.background = night ? "#101418" : "#fff";
        }""",
            night,
        )
        card = await mount(page, sample)
        await check_layout(card, 520, labels)
        await expect(card.locator(".alert")).to_be_hidden()
        await expect(card.locator(".alert")).to_have_text("")
        await expect(card.locator(".stamp")).to_contain_text(stamp[11:16])
        require(
            await card.evaluate("e=>e.hasAttribute('dark')") == night, "Wrong theme"
        )
        positions = await card.evaluate("""e=>[...e.shadowRoot.querySelectorAll('button[data-key]')]
            .sort((a,b)=>a.style.gridRow-b.style.gridRow || a.style.gridColumn-b.style.gridColumn)
            .map(n=>n.dataset.key)""")
        require(positions == list(labels), f"Wrong node order {positions}")
        values = (
            {
                "solar": 0,
                "home": 3700,
                "battery": 2600,
                "grid": 1100,
                "second": 2300,
                "hvac": 920,
                "pool": 0,
            }
            if night
            else {
                "solar": 7800,
                "home": 4800,
                "battery": 2400,
                "grid": 600,
                "car": 2760,
                "hvac": 1030,
                "pool": 660,
            }
        )
        for key, expected in values.items():
            await watts(card, key, expected)
        await expect(node(card, "grid")).to_contain_text(
            "Import" if night else "Export"
        )
        await expect(node(card, "battery")).to_have_accessible_name(
            re.compile("Discharging 2.6 kW" if night else "Charging 2.4 kW")
        )
        await expect(node(card, "car")).to_contain_text("86%" if night else "58%")
        await expect(node(card, "second")).to_contain_text("46%" if night else "83%")
        await expect(node(card, "hvac")).to_contain_text(
            "21.8°C" if night else "23.4°C"
        )
        await expect(node(card, "car" if night else "second")).to_contain_text(
            "Unplugged" if night else "Away"
        )
        filename = "power-night.png" if night else "power-day.png"
        images[filename] = await card.screenshot(animations="disabled", scale="device")
        require(
            int.from_bytes(images[filename][16:20], "big") == 1040, "Expected 2x PNG"
        )
    await asyncio.to_thread(directory.mkdir, exist_ok=True, parents=True)
    for filename, image in images.items():
        await asyncio.to_thread((directory / filename).write_bytes, image)
        print("Saved", filename)


async def main() -> None:
    """Inspect the local script, then optionally save a synthetic example."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, help="Save a synthetic example PNG at 2x")
    parser.add_argument(
        "--gallery",
        type=Path,
        metavar="DIRECTORY",
        help="Save day and night examples at 2x",
    )
    args = parser.parse_args()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(
                offline=True,
                service_workers="block",
                device_scale_factor=2,
                reduced_motion="reduce",
                color_scheme="light",
            )
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.on("request", lambda _: errors.append("Unexpected network request"))
            await page.set_content(
                '<!doctype html><html lang="en"><meta charset="utf-8">'
                "<style>body{margin:0;font:16px system-ui;color:#182f43;background:white}</style><body></body></html>"
            )
            await page.evaluate("""() => {
                window.opened=[];
                document.addEventListener('hass-more-info',e=>window.opened.push(e.detail.entityId));
            }""")
            await page.add_script_tag(
                content=MODULE.read_text(encoding="utf-8"), type="module"
            )
            await page.wait_for_function(
                "customElements.get('hecs-power-flow') !== undefined"
            )
            await exercise(page)
            await turned_off(page)
            await wrong_clock(page)
            await reading_from_elsewhere(page)
            await plug_words(page)
            await below_zero(page)
            await no_unit(page)
            await power_units(page)
            await number_style(page)
            await opened_reading(page)
            await climate_words(page)
            await arrow_note(page)
            await clock_style(page)
            require(not errors, f"Browser errors: {errors}")
            if args.image:
                await page.set_viewport_size({"width": 520, "height": 1200})
                # Keep the synthetic solar example at a reproducible daytime hour.
                sample = fixture("car", "pool", "hvac", "water")
                sample["hass"]["locale"]["time_format"] = "24"
                instant = "2026-06-15T13:24:00Z"
                await page.clock.set_fixed_time(datetime.fromisoformat(instant))
                home_id = sample["config"]["entities"]["house_power"]
                sample["hass"]["states"][home_id]["attributes"]["flow_sample_time"] = (
                    instant
                )
                card = await mount(page, sample)
                await expect(node(card, "car")).to_be_visible()
                args.image.parent.mkdir(parents=True, exist_ok=True)
                await card.screenshot(
                    path=args.image, animations="disabled", scale="device"
                )
            if args.gallery:
                await gallery(page, args.gallery)
            require(not errors, f"Browser errors: {errors}")
        finally:
            await browser.close()
    print("Power flow passed in offline Chromium")


if __name__ == "__main__":
    asyncio.run(main())
