# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Exercise HECS in Home Assistant with a simulated installation.

python dev/smoke.py          everything, about an hour and three quarters
python dev/smoke.py battery  only the checks whose name contains "battery"

It starts its own Home Assistant on port 8198 with the simulated house. It puts the
house in whichever city of `demo.py` has the most spare sun over the run, and says how
much that is.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import re
import sys
import time
from calendar import monthrange
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from types import ModuleType
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
import yaml
from demo import (
    CITIES,
    DEMAND,
    EXPORT_LIMIT,
    EXPORT_LIMIT_W,
    RESTART,
    ROOT,
    WARNINGS_TEXT,
    Api,
    add_hecs,
    fresh_folder,
    prepare,
    start,
    stop,
)

PORT = 8198
ENTRY = "demo0hecs"
MODE = "select.sim_storage_control_mode"
DEAR = 0.9  # dollars per kWh, above every rate in hecs_settings.json
PARTS = {"car": "demo00", "pool": "demo01", "water": "demo02", "ac": "demo03"}
STORM = "Severe Thunderstorm Warning for the demo district"
PAUSED = "Paused: this half hour is close to the month's highest"
# Held under the limit: right in the demand window only while the room left in
# the half hour is less than the car's least charge.
NEAR_LIMIT = (
    "Paused: the house is near its power limit",
    "Waiting: the house is near its power limit",
)
# The demo car's least charge: 6 A at 230 V on one phase (hecs_settings.json).
CAR_MIN_KW = 6 * 230 / 1000
RUN_MIN = 105  # about as long as a whole run takes, in minutes
# A line of home-assistant.log that begins an entry: its level, its part, its words.
LOG_ENTRY = re.compile(
    r"\d{4}-\d\d-\d\d [\d:.]+ (DEBUG|INFO|WARNING|ERROR|CRITICAL) "
    r"\(.*?\) \[([^\]]*)\] (.*)"
)
SERIOUS = ("WARNING", "ERROR", "CRITICAL")
# What a right run says too, by its level and the part that says it. The same words
# from any other part, or at another level, are still a complaint.
EXPECTED = (
    # Every start: integrations that are not Home Assistant's own, and a package it
    # would like that is not installed.
    ("WARNING", "homeassistant.loader", "which has not been tested"),
    ("WARNING", "aiohttp_fast_zlib", "zlib_ng and isal are not available"),
    # check_self_test_refused_in_watch_only presses the button on purpose.
    (
        "ERROR",
        "homeassistant.components.websocket_api.http.connection",
        "button.press: HECS is set to watch only, so it does not test",
    ),
    # check_battery_crash kills Home Assistant on purpose.
    ("WARNING", "homeassistant.components.recorder.util", "was shutdown cleanly"),
    ("WARNING", "homeassistant.components.recorder.util", "Ended unfinished session"),
)
# Warnings about other people's packages, whichever part of theirs says them.
EXPECTED_WORDS = ("mutagen", "pre-release")

type Check = Callable[["Smoke"], Awaitable[None]]


class Smoke:
    """One running house."""

    def __init__(self, api: Api, config: Path) -> None:
        """Nothing is known yet."""
        self.api, self.config = api, config
        self.process: asyncio.subprocess.Process | None = None
        self.ids: dict[str, str] = {}
        self.devices: dict[str, str] = {}
        self.log: list[str] = []  # the complaints of every start

    def read_log(self) -> None:
        """Keep this start's complaints: the next start begins a new log."""
        self.log += complaints(self.config / "home-assistant.log")

    async def ws(self, kind: str, **extra: Any) -> Any:
        """One question over the WebSocket."""
        token = self.api.headers["Authorization"].removeprefix("Bearer ")
        async with self.api.session.ws_connect(f"{self.api.base}/api/websocket") as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": token})
            await ws.receive_json()
            await ws.send_json({"id": 1, "type": kind, **extra})
            answer = await ws.receive_json()
        if not answer["success"]:
            raise RuntimeError(f"{kind}: {answer['error']}")
        return answer["result"]

    async def learn_names(self) -> None:
        """Entity ids depend on the language, so look them up."""
        for entity in await self.ws("config/entity_registry/list"):
            if entity["platform"] == "hecs":
                key = entity["unique_id"].removeprefix(f"{ENTRY}_")
                self.ids[key] = entity["entity_id"]
        for device in await self.ws("config/device_registry/list"):
            for domain, key in device["identifiers"]:
                if domain == "hecs":
                    self.devices[key.removeprefix(f"{ENTRY}_")] = device["id"]

    async def state(self, name: str) -> str:
        """State of an entity id, or of one of HECS's own keys."""
        entity_id = name if "." in name else self.ids[name]
        return str((await self.api.call("GET", f"/api/states/{entity_id}"))["state"])

    async def number(self, name: str) -> float:
        """The same as a number."""
        return float(await self.state(name))

    async def attr(self, name: str, key: str) -> Any:
        """One attribute of an entity id, or of one of HECS's own keys."""
        entity_id = name if "." in name else self.ids[name]
        found = await self.api.call("GET", f"/api/states/{entity_id}")
        return found["attributes"].get(key)

    async def act(self, action: str, **data: Any) -> None:
        """Run an action."""
        domain, _, name = action.partition(".")
        await self.api.call("POST", f"/api/services/{domain}/{name}", data)

    async def ask(self, action: str, **data: Any) -> Any:
        """Run a HECS action that answers."""
        path = f"/api/services/hecs/{action}?return_response"
        return (await self.api.call("POST", path, data))["service_response"]

    async def sim(self, **data: Any) -> None:
        """Bend reality."""
        await self.act("sim_house.set", **data)

    async def writes(self) -> list[str]:
        """Every write to the house's devices since it was made, stops included."""
        path = "/api/services/sim_house/writes?return_response"
        answer = await self.api.call("POST", path, {})
        return list(answer["service_response"]["writes"])

    async def until(
        self, what: str, test: Callable[[], Awaitable[bool]], minutes: float = 2
    ) -> None:
        """Wait for something to become true."""
        begin = time.monotonic()
        while not await test():
            if time.monotonic() - begin > minutes * 60:
                why = await self.state("why")
                raise AssertionError(f"not within {minutes} min: {what} ({why})")
            await asyncio.sleep(3)
        print(f"    {what} ({time.monotonic() - begin:.0f} s)", flush=True)

    async def mode_is(self, mode: str, minutes: float = 2) -> None:
        """Wait for the inverter's mode."""

        async def same() -> bool:
            return await self.state(MODE) == mode

        await self.until(f"inverter is in {mode}", same, minutes)

    async def calm_down(self, soc: float = 85) -> None:
        """Every check starts with the battery in its normal mode."""
        await self.api.login()  # a login lasts half an hour
        await self.sim(meters=True, plugged=True, cloud=0, soc=soc, dark=False)
        # Dear enough that buying never pays, whatever time of day this runs.
        await self.act("hecs.set_event", price=DEAR, hours=3)
        await self.act("hecs.back_to_auto")
        await self.mode_is("auto", 12)

    async def boot(self) -> None:
        """Start and wait until HECS has read the meters once."""
        self.read_log()  # Home Assistant moves it aside when it starts
        self.process = await start(self.config, PORT)
        await self.api.wait()
        await self.api.login()

        async def ready() -> bool:
            entries = await self.api.call("GET", "/api/config/config_entries/entry")
            return any(
                e["entry_id"] == ENTRY and e["state"] == "loaded" for e in entries
            )

        for _ in range(60):
            if await ready():
                break
            await asyncio.sleep(1)
        await self.learn_names()

    async def reconfigure(self, **changes: Any) -> dict[str, Any]:
        """Change HECS's settings with Home Assistant stopped, then start it again.

        None takes a setting away. A dict for "plan" changes only the plan's keys it
        names. Gives back the settings as they were, to put them back after.
        """
        assert self.process is not None
        await stop(self.process)
        path = self.config / ".storage" / "core.config_entries"
        stored = json.loads(path.read_text())
        entry = next(e for e in stored["data"]["entries"] if e["entry_id"] == ENTRY)
        options = entry["options"]
        before: dict[str, Any] = json.loads(json.dumps(options))
        for key, value in changes.items():
            target, items = (
                (options["plan"], value.items())
                if key == "plan"
                else (options, [(key, value)])
            )
            for name, wanted in items:
                if wanted is None:
                    target.pop(name, None)
                else:
                    target[name] = wanted
        path.write_text(json.dumps(stored, indent=2))
        await self.boot()
        return before

    async def seed_half_hour(self, start: datetime, kw: float) -> None:
        """Start again with one measured half hour of demand in HECS's store.

        Measuring one takes half an hour. HECS reads the saved half hour back as it
        does after any restart, and counts it.
        """
        assert self.process is not None
        await stop(self.process)
        path = self.config / ".storage" / f"hecs.{ENTRY}"
        stored = json.loads(path.read_text())
        stored["data"]["foresight"]["demand"] = {
            "peak": 0.0,
            "month": f"{start:%Y-%m}",
            "block": {"start": start.isoformat(), "used": kw / 2, "measured": 1800},
        }
        path.write_text(json.dumps(stored))
        await self.boot()

    def car(self) -> str:
        """The key HECS gives the car, as in `<car>_car_mode`."""
        return next(
            k.removesuffix("_car_mode") for k in self.ids if k.endswith("_car_mode")
        )

    async def local_now(self) -> datetime:
        """The time on Home Assistant's own clock, which is the simulated city's."""
        zone = (await self.api.call("GET", "/api/config"))["time_zone"]
        return datetime.now(ZoneInfo(zone))

    async def local_hour(self) -> int:
        """The hour on that clock."""
        return (await self.local_now()).hour


async def check_watch_only(s: Smoke) -> None:
    """With control off nothing is touched."""

    async def untouched() -> None:
        assert await s.state("control") == "off", "Watch-only check ran with control on"
        written = await s.writes()
        assert not written, f"written to with control off: {written}"
        assert await s.state(MODE) == "auto"
        for entity in (
            "switch.sim_car_charge",
            "switch.sim_pool_pump",
            "switch.sim_hot_water",
            "climate.sim_air_conditioner",
        ):
            assert await s.state(entity) == "off", f"{entity} is not off"
        assert await s.number(EXPORT_LIMIT) == EXPORT_LIMIT_W

    await untouched()  # everything since the first start, before a restart forgets it
    try:
        # A nearly full battery leaves the sun to spare, so a HECS that ignored the
        # switch would want the loads and the car. HECS doubts a jump of more than 15
        # points for 5 minutes (core/hygiene.py), and a restart forgets the doubt.
        await s.sim(cloud=0, soc=96, car_soc=50)
        await s.reconfigure()
        # 5 minutes: a load waits 120 s for spare sun (core/loads.py START_HOLD_S)
        # and the car waits 90 s (core/ev.py START_HOLD_S).
        for _ in range(100):
            await untouched()
            await asyncio.sleep(3)
    finally:
        await s.sim(soc=60)  # the battery checks that follow start near here
        await s.reconfigure()
    await untouched()  # and what that last stop wrote


async def check_battery_charge_and_release(s: Smoke) -> None:
    """A person asks for a charge and then changes their mind."""
    await s.act("switch.turn_on", entity_id=s.ids["control"])
    await s.act("hecs.charge_battery", target=95, power=3, hours=1)
    await s.mode_is("charge_from_grid", 1)

    async def right_power() -> bool:
        asked = await s.state("number.sim_grid_charge_power")
        return asked == "3000.0" and await s.number("sensor.sim_battery_power") > 2900

    await s.until("it charges at the 3 kW that was asked for", right_power, 1)
    await s.act("hecs.back_to_auto")
    await s.mode_is("auto", 1)
    await s.act("hecs.charge_battery", target=95, hours=1)
    await s.mode_is("charge_from_grid", 1)


async def check_battery_stops_at_target(s: Smoke) -> None:
    """The request ends by itself once the level is reached."""
    await s.sim(soc=50)
    await s.act("hecs.charge_battery", target=70, hours=1)
    await s.mode_is("charge_from_grid", 1)
    await s.sim(soc=69.9)
    await s.mode_is("auto", 1)
    assert await s.number("sensor.sim_battery_level") >= 70


async def check_battery_reload(s: Smoke) -> None:
    """Reloading the integration hands the battery back."""
    await s.sim(soc=50)
    await s.act("hecs.charge_battery", target=95, hours=1)
    await s.mode_is("charge_from_grid", 6)
    await s.api.call("POST", f"/api/config/config_entries/entry/{ENTRY}/reload")
    assert await s.state(MODE) == "auto", "reload left the battery charging"


async def check_battery_disable(s: Smoke) -> None:
    """So does switching the integration off."""
    await s.act("hecs.charge_battery", target=95, hours=1)
    await s.mode_is("charge_from_grid", 1)
    await s.ws("config_entries/disable", entry_id=ENTRY, disabled_by="user")
    assert await s.state(MODE) == "auto", "disabling left the battery charging"
    await s.ws("config_entries/disable", entry_id=ENTRY, disabled_by=None)
    assert await s.state("control") == "on", "the control switch was forgotten"


async def check_battery_restart(s: Smoke) -> None:
    """And so does a restart of Home Assistant."""
    await s.act("hecs.charge_battery", target=95, hours=1)
    await s.mode_is("charge_from_grid", 1)
    assert s.process is not None
    await s.act("homeassistant.restart")
    assert await s.process.wait() == RESTART
    house = json.loads((s.config / ".storage" / "sim_house").read_text())
    assert house["data"]["switches"]["mode"] == "auto", "the restart left it charging"
    print("    the battery was handed back before the stop")
    await s.boot()
    assert await s.state("control") == "on"
    assert await s.state(MODE) == "auto"


async def check_battery_crash(s: Smoke) -> None:
    """After a power cut, HECS remembers the charge it started and ends it."""
    await s.act("hecs.charge_battery", target=95, hours=1)
    await s.mode_is("charge_from_grid", 1)
    await asyncio.sleep(12)  # long enough to be written down
    assert s.process is not None
    s.process.kill()
    await s.process.wait()
    await s.boot()
    assert await s.state(MODE) == "charge_from_grid"
    await s.mode_is("auto", 5)


# Keep this with the manual charge tests at 50%. Resetting the simulator
# from the solar tests' full battery would first trigger the level-jump guard.
async def check_battery_blind(s: Smoke) -> None:
    """Losing the meters lets go of the battery after a few minutes."""
    await s.act("hecs.charge_battery", target=95, hours=1)
    await s.mode_is("charge_from_grid", 1)
    await s.sim(meters=False)
    await asyncio.sleep(120)
    assert await s.state(MODE) == "charge_from_grid", "it let go too early"
    await s.mode_is("auto", 5)
    await s.sim(meters=True)


async def check_car_follows_sun(s: Smoke) -> None:
    """The car takes the sun the house does not need, and no more."""
    await s.sim(cloud=0, soc=85, car_soc=50, plugged=True)

    async def charging() -> bool:
        return await s.number("sensor.sim_car_power") > 1300

    try:
        await s.until("the car starts", charging, 8)
    except AssertionError:
        # A pump or heater that has just started stays on for at least 15 minutes
        # (min_on in dev/hecs_settings.json). A weak sun leaves nothing for the car
        # until then. With both of them off, nothing excuses a car that waits.
        loads = ("switch.sim_pool_pump", "switch.sim_hot_water")
        if "on" not in [await s.state(name) for name in loads]:
            raise
        await s.until("the car starts after the pool and the hot water", charging, 12)
    await asyncio.sleep(150)
    for _ in range(10):
        grid = await s.number("sensor.sim_grid_power")
        battery = await s.number("sensor.sim_battery_power")
        assert grid < 600 and battery > -600, f"grid {grid} W, battery {battery} W"
        await asyncio.sleep(6)
    amps = await s.number("number.sim_car_current")
    print(f"    charging at {amps:.0f} A without buying")
    # Full cloud at a summer noon still leaves about 2 kW, enough for the car.
    await s.sim(cloud=1, dark=True)

    async def stopped() -> bool:
        return await s.state("switch.sim_car_charge") == "off"

    await s.until("the car stops when the sun goes", stopped, 15)


async def check_car_full(s: Smoke) -> None:
    """Charge now, whatever the price, until the target."""
    await s.sim(cloud=1, car_soc=50, plugged=True)

    async def connected() -> bool:
        # The simulator reports the cable before HECS necessarily reads it.
        # Ask the coordinator for its view before issuing one charge request.
        cars = (await s.ws("hecs/support"))["cars"]
        return (
            len(cars) == 1 and cars[0]["plugged"] is True and cars[0]["ready"] is True
        )

    await s.until("HECS confirms the cable and fresh car readings", connected, 2)
    await s.act("hecs.charge_car", device_id=s.devices[PARTS["car"]], target=60)

    async def fast() -> bool:
        return await s.number("sensor.sim_car_power") > 6000

    await s.until("the car charges at full power", fast, 2)
    await s.sim(car_soc=60.1)

    async def stopped() -> bool:
        return await s.state("switch.sim_car_charge") == "off"

    await s.until("it stops at the target", stopped, 2)


async def check_loads_follow_sun(s: Smoke) -> None:
    """With the car gone, the pool and the hot water get the sun."""
    await s.sim(cloud=0, soc=96, plugged=False)

    async def running() -> bool:
        if await s.state("switch.sim_pool_pump") != "on":
            return False
        if await s.state("switch.sim_hot_water") == "on":
            return True
        # Early in the day there is too little sun for both. Waiting is right then.
        grid = await s.number("sensor.sim_grid_power")
        battery = await s.number("sensor.sim_battery_power")
        return max(battery, 0) - grid < 2400

    await s.until("the spare sun is used", running, 12)
    for name in ("pool_pump", "hot_water"):
        print(f"    {name} is {await s.state(f'switch.sim_{name}')}")
    # Spare sun, not bought power: the car check's limit, after the same wait. HECS
    # does not run the dishwasher, so what that takes is allowed on top.
    await asyncio.sleep(150)
    for _ in range(10):
        grid = await s.number("sensor.sim_grid_power")
        battery = await s.number("sensor.sim_battery_power")
        limit = 600 + await s.number("sensor.sim_dishwasher_power")
        assert grid < limit and battery > -limit, (
            f"not on spare sun: grid {grid} W, battery {battery} W"
        )
        await asyncio.sleep(6)
    await s.act("switch.turn_off", entity_id="switch.sim_pool_pump")
    await s.api.login()  # a login lasts half an hour
    # Watch until HECS could want it again: at least 10 minutes off (min_off in
    # dev/hecs_settings.json) and 120 s of spare sun (core/loads.py START_HOLD_S).
    for _ in range(130):
        await asyncio.sleep(6)
        assert await s.state("switch.sim_pool_pump") == "off", "it fought a person"
    print("    a pump switched off by hand stays off")
    await s.act("hecs.run_load", device_id=s.devices[PARTS["ac"]], minutes=20)

    async def cooling() -> bool:
        return await s.state("climate.sim_air_conditioner") in ("cool", "heat")

    await s.until("the air conditioner runs when asked", cooling, 2)
    await s.act("hecs.back_to_auto")

    async def pumping() -> bool:
        return await s.state("switch.sim_pool_pump") == "on"

    # Back to automatic forgets the hand, so the pump returns after its 120 s.
    await s.until("the pool pump is back on the spare sun", pumping, 5)
    await s.api.login()
    await s.sim(cloud=1, dark=True)

    async def off() -> bool:
        pool = await s.state("switch.sim_pool_pump")
        return pool == await s.state("switch.sim_hot_water") == "off"

    # A pump that has just started stays on for at least 15 minutes (min_on in
    # dev/hecs_settings.json), longer than core/loads.py STOP_HOLD_S. Two to spare.
    await s.until("the loads stop when the sun goes", off, 17)


async def check_battery_free_power(s: Smoke) -> None:
    """Free power on a dark day fills the battery."""
    # Darkness changes the simulated panels immediately. A sunny forecast
    # from a previous check can still cover the next hour, even after reload.
    await s.sim(cloud=1, dark=True, soc=30)
    before = await s.reconfigure(has_solar=False)
    try:
        try:
            await s.act("hecs.set_event", price=0, hours=2)
            await s.mode_is("charge_from_grid", 8)
        finally:
            await s.sim(cloud=0, dark=False, soc=85)
            await s.act("hecs.set_event", price=DEAR, hours=2)
        await s.mode_is("auto", 12)
    finally:
        await s.reconfigure(has_solar=before.get("has_solar"))


async def _power_flow_answer(s: Smoke) -> None:
    """Check the standalone card against the simulated installation."""
    answer = await s.ask("get_power_flow_card")
    assert isinstance(answer.get("yaml"), str), answer
    try:
        card = yaml.safe_load(answer["yaml"])
    except yaml.YAMLError as err:
        raise AssertionError("Invalid power flow card YAML") from err
    assert isinstance(card, dict) and card.get("type") == "custom:hecs-power-flow", card
    assert card.get("solar") is True and card.get("battery") is True, card
    flows = {k: v for k, v in s.ids.items() if k.startswith("flow_")}
    assert len(flows) == 7, flows
    assert card.get("entities") == {
        **flows,
        "house_power": s.ids["house_power"],
        "level": "sensor.sim_battery_level",
    }, card

    devices = {item["key"]: item for item in card["devices"]}
    assert len(devices) == len(card["devices"]) == 5, devices
    for key, kind, meter, status in (
        (PARTS["car"], "car", "car", "car_status"),
        (PARTS["pool"], "pool", "pool", "load_status"),
        (PARTS["water"], "water", "hot_water", "load_status"),
        (PARTS["ac"], "hvac", "ac", "load_status"),
        ("demo04", "appliance", "dishwasher", "running"),
    ):
        item = devices.get(key, {})
        assert item.get("kind") == kind and item.get("name"), key
        assert item.get("power") == f"sensor.sim_{meter}_power", key
        assert item.get("status") == s.ids[f"{key}_{status}"], key
    car, air = devices[PARTS["car"]], devices[PARTS["ac"]]
    assert car.get("soc") == "sensor.sim_car_level", car
    assert car.get("plugged") == "binary_sensor.sim_car_plugged", car
    assert air.get("climate") == "climate.sim_air_conditioner", air
    assert air.get("temperature") == "sensor.sim_indoor", air

    # One state response keeps the balance check on the same meter sample.
    house = await s.api.call("GET", f"/api/states/{s.ids['house_power']}")
    attrs = house["attributes"]
    assert attrs.get("flow_power_valid") is True, attrs
    assert attrs.get("flow_sample_time"), attrs
    power = attrs.get("flow_power_kw", {})
    assert set(power) == {
        "solar",
        "grid_in",
        "grid_out",
        "battery_in",
        "battery_out",
    }, power
    assert all(isfinite(kw) and kw >= 0 for kw in power.values()), power
    supply = power["solar"] + power["grid_in"] + power["battery_out"]
    demand = float(house["state"]) + power["grid_out"] + power["battery_in"]
    assert abs(supply - demand) < 0.01, (supply, demand)

    # That balance holds by construction, as HECS works the house use out of these
    # same figures. So hold each one against the simulated meters too: by day, and
    # at night with the car started by hand, so power is bought and the battery used.
    await _flows_match(s, ("solar",))
    await s.sim(dark=True, car_on=True, car_amps=32, plugged=True, car_soc=50)
    try:
        await _flows_match(s, ("grid_in", "battery_out"))
    finally:
        await s.sim(dark=False, car_on=False, car_amps=16)


def flow_mismatch(hecs: dict[str, float], meters: dict[str, float]) -> list[str]:
    """HECS's power figures, in kW, that are not what the simulated meters say, in W."""
    grid, battery = meters["grid"] / 1000, meters["battery"] / 1000
    true = {
        "solar": meters["solar"] / 1000,
        "house": meters["house"] / 1000,
        "grid_in": max(grid, 0.0),
        "grid_out": max(-grid, 0.0),
        "battery_in": max(battery, 0.0),  # the meter is positive while charging
        "battery_out": max(-battery, 0.0),
    }
    return [
        f"{name}: HECS {hecs[name]:.2f} kW, meter {kw:.2f} kW"
        for name, kw in true.items()
        if abs(hecs[name] - kw) > 0.15
    ]


async def _flows_match(s: Smoke, busy: tuple[str, ...]) -> None:
    """Wait for HECS's figures to be the meters', with the `busy` flows running."""
    wrong: list[str] = []

    async def same() -> bool:
        house = await s.api.call("GET", f"/api/states/{s.ids['house_power']}")
        attrs = house["attributes"]
        meters = {
            name: await s.number(f"sensor.sim_{name}_power")
            for name in ("solar", "house", "grid", "battery")
        }
        if not attrs.get("flow_power_valid"):
            wrong[:] = ["HECS has no power figures"]
            return False
        found = {**attrs["flow_power_kw"], "house": float(house["state"])}
        wrong[:] = flow_mismatch(found, meters)
        # A flow that is not running says nothing about which way round it is read.
        wrong.extend(f"{name} is not running" for name in busy if found[name] <= 0.5)
        return not wrong

    # HECS looks every half minute and the house's own use steps every five
    # minutes (dev/custom_components/sim_house/model.py), so 3 minutes is ample.
    try:
        await s.until("the power figures match the meters", same, 3)
    except AssertionError as err:
        raise AssertionError(f"{err}; {'; '.join(wrong)}") from err


async def check_answers(s: Smoke) -> None:
    """Everything that answers a question."""
    best = await s.ask("best_time", minutes=90, power=1.5)
    assert best["cost"] <= best["cost_if_started_now"] + 0.01, best
    gain = await s.ask("what_if", battery_kwh=20)
    assert gain["days"] >= 25, gain
    assert len((await s.ask("compare_plans"))["plans"]) == 2
    for page in ("energy", "cars", "control"):
        compact = page == "control"
        action = "get_control_card" if compact else "get_dashboard"
        data = {} if compact else {"view": page}
        view = yaml.safe_load((await s.ask(action, **data))["yaml"])
        card = view if compact else view["cards"][0]
        assert card["type"] == "custom:hecs-overview", page
        assert card["page"] == page and card["groups"], page
        assert card["entities"]["why"] == s.ids["why"], page
        classic = yaml.safe_load((await s.ask(action, classic=True, **data))["yaml"])
        assert classic["type"] == ("vertical-stack" if compact else "sections"), page
        if page == "energy":
            assert any(
                tile["type"] == "picture-entity"
                for section in classic["sections"]
                for tile in section["cards"]
            )
    await _power_flow_answer(s)
    assert await s.state("stage") in ("learning", "ready", "control")
    for key in ("plan", "why", "price", "cost_today", "trust", "health"):
        assert await s.state(key) not in ("unknown", "unavailable"), key
    print(f"    best time {best}\n    what if {gain}")


async def check_self_test_refused_in_watch_only(s: Smoke) -> None:
    """Watch only refuses the battery test and leaves the battery alone."""
    try:
        await s.reconfigure(watch_only=True)
        before = await s.state("control_test")
        press = {"entity_id": s.ids["test_control"]}
        refused = ""
        try:
            await s.ws(
                "call_service", domain="button", service="press", service_data=press
            )
        except RuntimeError as err:
            refused = str(err)
        assert "watch only" in refused, refused or "the test was not refused"
        for _ in range(10):
            assert await s.state(MODE) == "auto", "Watch only touched the battery"
            await asyncio.sleep(3)
        assert await s.state("control_test") == before
        print("    refused, and the battery was left alone")
    finally:  # the checks after this one need control back
        await s.reconfigure(watch_only=None)
        await s.act("switch.turn_on", entity_id=s.ids["control"])


async def check_battery_goal(s: Smoke) -> None:
    """A daily goal is planned for and said, and 0 takes it away."""

    async def goal(percent: int, ahead: timedelta, answer: str) -> None:
        by = (await s.local_now() + ahead).strftime("%H:%M")
        number, time_of_day = s.ids["battery_goal"], s.ids["battery_goal_by"]
        await s.act("number.set_value", entity_id=number, value=percent)
        await s.act("time.set_value", entity_id=time_of_day, time=f"{by}:00")

        async def planned() -> bool:
            return (await s.state("battery_goal_status")).startswith(answer)

        await s.until(f"a goal of {percent}% by {by} is {answer!r}", planned, 5)
        print(f"    {await s.state('battery_goal_status')}")

    # From half full, 80% takes under an hour at 5 kW into 13.5 kWh
    # (hecs_settings.json), so in three hours it is on track. Ten minutes add under
    # 7 points, so a goal of 100% by then is out of reach.
    await goal(80, timedelta(hours=3), "On track: 80%")
    await goal(100, timedelta(minutes=10), "Out of reach")
    await s.act("number.set_value", entity_id=s.ids["battery_goal"], value=0)

    async def gone() -> bool:
        return await s.state("battery_goal_status") == "No goal"

    await s.until("no goal once it is 0", gone, 5)


async def check_demand_guard(s: Smoke) -> None:
    """In the demand window, Charge now charges and a car on cheap power waits."""
    hour = await s.local_hour()
    window = {
        **DEMAND,
        "demand_start": f"{max(hour - 1, 0):02d}:00",
        "demand_end": f"{min(hour + 2, 23):02d}:59",
        "demand_days": "all",
        "demand_keep_under": 0.5,
    }
    await s.reconfigure(plan=window)
    try:
        # Unknown, never 0, until a half hour inside the window has been measured.
        for key in ("demand_peak", "demand_cost"):
            said = await s.state(key)
            assert said == "unknown", (
                f"{key} says {said} before a half hour is measured"
            )
        assert await s.attr("demand_peak", "limit_kw") == window["demand_keep_under"]
        shown = await s.attr("demand_peak", "window")
        assert shown == f"{window['demand_start']} to {window['demand_end']}", shown

        # The window's first half hour with 0.2 kWh bought in it: a peak of 0.4 kW.
        first = (await s.local_now()).replace(
            hour=max(hour - 1, 0), minute=0, second=0, microsecond=0
        )
        await s.seed_half_hour(first, 0.4)

        async def counted() -> bool:
            return await s.state("demand_peak") != "unknown"

        await s.until("the saved half hour is counted", counted, 2)
        peak = await s.number("demand_peak")
        assert peak == 0.4, f"a peak of {peak} kW for a half hour of 0.4 kW"
        due = window["demand_rate"] * 0.4 * monthrange(first.year, first.month)[1]
        cost = await s.number("demand_cost")
        assert abs(cost - due) < 0.01, f"demand cost {cost}, but {due:.2f} is due"
        car = s.car()
        mode = await s.state(f"{car}_car_mode")
        await s.sim(cloud=1, dark=True, soc=85, car_soc=40, plugged=True)
        await s.act("hecs.set_event", price=0, hours=2)  # cheap enough to charge
        select = s.ids[f"{car}_car_mode"]
        await s.act("select.select_option", entity_id=select, option="now")

        now_seen: list[str] = []

        async def charging() -> bool:
            power = await s.number("sensor.sim_car_power")
            now_seen[:] = [
                f"car: {await s.state(f'{car}_car_status')}, {power:.0f} W",
                f"grid {await s.number('sensor.sim_grid_power'):.0f} W",
                f"battery {await s.number('sensor.sim_battery_power'):.0f} W",
                f"house {await s.number('sensor.sim_house_power'):.0f} W",
                f"{await s.state(MODE)}",
                f"room {await s.attr('demand_peak', 'room_kw')} kW",
            ]
            return power > 6000

        # Charge now pushes this half hour over the limit, so the guard wakes.
        # An earlier check may leave the car fuller: a drop of more than 15
        # points is doubted for 5 minutes before it is believed, so wait 8.
        try:
            await s.until("Charge now charges, also in the window", charging, 8)
        except AssertionError as err:
            raise AssertionError(f"{err} [{'; '.join(now_seen)}]") from None
        await s.act("select.select_option", entity_id=select, option="cheap")

        seen: list[str] = []

        async def waits() -> bool:
            status = await s.state(f"{car}_car_status")
            power = await s.number("sensor.sim_car_power")
            grid = await s.number("sensor.sim_grid_power")
            battery = await s.number("sensor.sim_battery_power")
            room = await s.attr("demand_peak", "room_kw")
            seen[:] = [
                f"car: {status}, {power:.0f} W",
                f"grid {grid:.0f} W, battery {battery:.0f} W, {await s.state(MODE)}",
                f"month's peak {await s.state('demand_peak')} kW, room {room} kW",
            ]
            if power >= 100:
                return False
            if status == PAUSED:
                return True
            # Kept under the limit is right only when the car truly does not fit:
            # the home battery's own output is not taken off the room here.
            tight = room is not None and float(room) < CAR_MIN_KW
            return status in NEAR_LIMIT and tight

        # Paused by the guard, or, once a new half hour starts, kept under the
        # limit because less room is left than the car's least charge.
        try:
            await s.until("on cheap power the car stops and waits", waits, 5)
        except AssertionError as err:
            raise AssertionError(f"{err} [{'; '.join(seen)}]") from None
        await s.act("select.select_option", entity_id=select, option=mode)
    finally:
        await s.act("hecs.clear_events")  # the free power must not reach later checks
        await s.reconfigure(plan=dict.fromkeys(DEMAND))


async def check_negative_price(s: Smoke) -> None:
    """Selling at a loss sets the export limit to 0, and it comes back after."""
    # A full battery, no car and a tank that is already hot: spare sun is sold.
    await s.sim(cloud=0, soc=100, plugged=False, tank=0)

    async def selling() -> bool:
        return await s.number("sensor.sim_grid_power") < -500  # negative sells

    await s.until("spare sun is being sold", selling, 2)
    before = await s.reconfigure(plan={"export_rate": -0.05})
    try:

        async def stopped() -> bool:
            limit = await s.number(EXPORT_LIMIT)
            # HECS calls it stopped under 0.15 kW (core/curtail.py STOPPED_KW).
            sold = -await s.number("sensor.sim_grid_power")
            said = await s.state("selling_stopped")
            return limit == 0 and sold < 150 and said == "on"

        await s.until("the export limit is 0 and tested", stopped, 6)
    finally:
        await s.reconfigure(plan={"export_rate": before["plan"]["export_rate"]})

    async def back() -> bool:
        return await s.number(EXPORT_LIMIT) == EXPORT_LIMIT_W

    await s.until("the owner's export limit is back", back, 5)
    assert await s.state("selling_stopped") == "off"


async def check_always_on(s: Smoke) -> None:
    """The always-on use is unknown until three nights are measured, then watts."""
    # This run makes a new house and takes about two hours, and only hours HECS
    # measured itself count (core/baseload.py, MIN_NIGHTS): no night has passed.
    said = await s.state("always_on")
    assert said == "unknown", f"no night is measured yet, but it says {said}"
    print(f"    always-on use: {said}")


async def check_storm_watch(s: Smoke) -> None:
    """A storm warning fills the battery to the storm reserve and says why.

    Last on purpose: the watch stays on for an hour after the warning ends.
    """
    await s.sim(cloud=1, soc=50)
    # A jump in the level is doubted for 300 s and nothing is bought meanwhile
    # (core/hygiene.py, JumpGuard hold_s). Wait that out before the warning, with a
    # look of HECS (const.py TICK_S) to spare on each side, so that it does not
    # lengthen the fill.
    await asyncio.sleep(360)
    await s.act("input_text.set_value", entity_id=WARNINGS_TEXT, value=STORM)

    async def watching() -> bool:
        return await s.state("storm_watch") == "on"

    await s.until("the storm watch is on", watching, 2)
    # HECS's own rules set how long a right fill may take. The plan is worked out
    # every 300 s (const.py PLAN_EVERY_S). The battery's mode changes at most every
    # 300 s (core/battery_control.py MIN_DWELL_S), and a release just before the
    # plan asks to fill starts that again. HECS looks every 30 s. Together: 10.5
    # minutes.
    await s.api.login()  # a login lasts half an hour
    await s.mode_is("charge_from_grid", 11)
    why = await s.state("why")
    assert "Storm reserve" in why, why
    await s.act("input_text.set_value", entity_id=WARNINGS_TEXT, value="none")
    # Above the reserve it stops buying. The watch stays on for an hour, so the
    # plan may still hold the battery (block_discharging) to keep it over the
    # reserve. A hold may still take spare sun, but nothing bought goes into the
    # battery, and the storm is no longer the reason.
    await s.sim(soc=85)
    storm_seen: list[str] = []

    async def stopped_buying() -> bool:
        mode = await s.state(MODE)
        why = await s.state("why")
        battery = await s.number("sensor.sim_battery_power")
        sun = await s.number("sensor.sim_solar_power")
        house = await s.number("sensor.sim_house_power")
        storm_seen[:] = [mode, why, f"battery {battery:.0f} W, sun {sun:.0f} W"]
        if "storm" in why.lower():
            return False
        if mode == "auto":
            return True
        sun_only = battery <= max(sun - house, 0.0) + 200
        return mode == "block_discharging" and sun_only

    try:
        await s.until(
            "above the reserve it stops buying from the grid", stopped_buying, 8
        )
    except AssertionError as err:
        raise AssertionError(f"{err} [{'; '.join(storm_seen)}]") from None


def expected(level: str, part: str, said: str) -> bool:
    """Whether a right run writes this too."""
    theirs = not part.startswith("custom_components.")
    if theirs and level == "WARNING" and any(w in said for w in EXPECTED_WORDS):
        return True
    return any(
        (level, part) == (at, who) and words in said for at, who, words in EXPECTED
    )


def complaints(log: Path) -> list[str]:
    """What HECS or Home Assistant grumbled about.

    Every warning, error and critical entry counts unless a right run writes it too,
    and so does a traceback logged at a lower level.
    """
    found: list[str] = []
    header, done = "", False  # the entry being read, and whether it is dealt with
    for line in log.read_text(errors="replace").splitlines():
        if entry := LOG_ENTRY.match(line):
            level, part, said = entry.groups()
            header, done = line, level in SERIOUS
            if done and not expected(level, part, said):
                found.append(line)
        elif line.startswith("Traceback") and not done:
            found.append(header or line)
            done = True
        elif not header and any(f" {level} " in line for level in SERIOUS):
            found.append(line)  # not written the way Home Assistant writes entries
    return found


def house_model() -> ModuleType:
    """The simulated house's sun and use, without Home Assistant."""
    path = ROOT / "dev" / "custom_components" / "sim_house" / "model.py"
    spec = importlib.util.spec_from_file_location("sim_house_model", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def spare_sun(start: datetime) -> dict[str, float]:
    """For each city, the least the panels make above the house's use in a run, kW."""
    model = house_model()
    found: dict[str, float] = {}
    for city, (latitude, longitude, zone) in CITIES.items():
        house = model.House(latitude, longitude, model.Switches(cloud=0.0))
        spare = []
        for minutes in range(0, RUN_MIN + 1, 5):
            when = (start + timedelta(minutes=minutes)).astimezone(ZoneInfo(zone))
            house.step(when, 0.0)
            spare.append(house.pv - house.base_load(when))
        found[city] = min(spare)
    return found


async def prepare_house(config: Path) -> None:
    """Seed a fresh house and put HECS in it."""
    fresh_folder(config)
    spare = spare_sun(datetime.now(UTC))
    city = max(spare, key=lambda name: spare[name])
    print(f"The house is in {city}: at least {spare[city]:.1f} kW of spare sun")
    if spare[city] < CAR_MIN_KW:
        print("Too little sun for the car: checks that want spare sun can fail")
    prepare(config, city)
    process = await start(config, PORT)
    try:
        async with aiohttp.ClientSession() as session:
            api = Api(session, PORT)
            await api.wait()
            await api.login()
            body = {"handler": "sim_house", "show_advanced_options": False}
            await api.call("POST", "/api/config/config_entries/flow", body)
            await api.call("POST", "/api/services/sim_house/seed_history", {"days": 40})
            await api.owner_limit()
            await asyncio.sleep(15)  # settings are saved with a delay
    finally:
        await stop(process)
    # Making the house wrote the owner's export limit, before HECS was there: the
    # list of writes that Watch only is judged by starts empty.
    (config / ".storage" / "sim_house.writes").unlink(missing_ok=True)
    # No demand charge here: check_demand_guard adds one around the time it runs.
    add_hecs(config, ROOT / "dev" / "hecs_settings.json", demand=False)


async def main() -> int:
    """Run the checks in the order they are written."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("only", nargs="*")
    parser.add_argument("--config", type=Path, default=ROOT / "dev" / ".smoke")
    args = parser.parse_args()
    checks: dict[str, Check] = {
        name.removeprefix("check_"): value
        for name, value in globals().items()
        if name.startswith("check_")
        and (not args.only or any(only in name for only in args.only))
    }
    if not checks:
        parser.error("no smoke scenarios match the selected names")
    await prepare_house(args.config)
    failed = 0
    async with aiohttp.ClientSession() as session:
        house = Smoke(Api(session, PORT), args.config)
        await house.boot()
        try:
            enable_control = bool(args.only)
            for name, check in checks.items():
                # Filtering must preserve the initial control-off observation.
                if enable_control and name != "watch_only":
                    await house.act("switch.turn_on", entity_id=house.ids["control"])
                    enable_control = False
                print(f"{name}: {(check.__doc__ or '').strip()}", flush=True)
                try:
                    # Start manual battery checks close to the simulator's
                    # initial 55%. A setup jump to 85% makes the level suspect
                    # for five minutes before the actual test even starts.
                    await house.calm_down(50 if name.startswith("battery_") else 85)
                    await check(house)
                    print("    PASS", flush=True)
                except Exception as err:  # whatever it is, the other checks still run
                    failed += 1
                    known = isinstance(err, AssertionError | RuntimeError)
                    kind = "" if known else f"{type(err).__name__}: "
                    print(f"    FAIL {kind}{err}", flush=True)
        finally:
            if house.process:
                await stop(house.process)
    house.read_log()  # the last start's
    log = house.log
    print("\n".join(["", "Log:", *(log or ["nothing to complain about"])]))
    print(f"\n{len(checks) - failed} of {len(checks)} passed")
    return 1 if failed or log else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
