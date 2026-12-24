# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Starts a real Home Assistant with a simulated house in it.

python dev/demo.py                 sunny house, HECS ready to be added in the browser
python dev/demo.py --ready         the same, with HECS already set up
python dev/demo.py --ready --fresh forget everything and start again

Log in at http://localhost:8199 with demo / demo. Press Ctrl+C to stop.
Only this computer can open it, unless you add --network.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import shutil
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

ROOT = Path(__file__).resolve().parent.parent
CLIENT = "http://localhost/"
RESTART = 100  # how Home Assistant says it wants to be started again
CITIES = {
    "canberra": (-35.31, 149.12, "Australia/Sydney"),
    "new_delhi": (28.61, 77.21, "Asia/Kolkata"),
    "pretoria": (-25.75, 28.19, "Africa/Johannesburg"),
    "brasilia": (-15.79, -47.88, "America/Sao_Paulo"),
    "lima": (-12.05, -77.04, "America/Lima"),
    "honolulu": (21.31, -157.86, "Pacific/Honolulu"),
}
CONFIGURATION = """\
# Written by dev/demo.py
homeassistant:
  name: Simulated house
  latitude: {latitude}
  longitude: {longitude}
  time_zone: {zone}
  unit_system: metric
  currency: AUD
  country: AU
frontend:
energy:
history:
logbook:
my:
sun:
system_health:
recorder:
logger:
  default: warning
  logs:
    custom_components.hecs: debug
    custom_components.sim_house: debug
# Stand-ins for a weather warning feed and an inverter's export limit.
input_text:
  demo_warnings:
    name: Demo warnings text
    initial: none
input_number:
  demo_export_limit:
    name: Demo export limit
    min: 0
    max: 10000
    step: 100
    unit_of_measurement: W
    mode: box
template:
  - sensor:
      - name: Demo warnings
        unique_id: demo_warnings
        state: "{{{{ states('input_text.demo_warnings') or 'none' }}}}"
"""
# What HECS 2 adds on top of hecs_settings.json. Nothing here is from a real house.
WARNINGS = "sensor.demo_warnings"
WARNINGS_TEXT = "input_text.demo_warnings"
EXPORT_LIMIT = "input_number.demo_export_limit"
EXPORT_LIMIT_W = 10000  # the owner's own export limit, before HECS ever touches it
V2_OPTIONS: dict[str, Any] = {
    "warning_entities": [WARNINGS],
    "gust_weather": "weather.sim_weather",
    "export_control": EXPORT_LIMIT,
    "curtail": True,
}
V2_CAR: dict[str, Any] = {"grid_soc": 80, "learn_ready": True}
DEMAND: dict[str, Any] = {
    "demand_rate": 0.45,
    "demand_start": "16:00",
    "demand_end": "21:00",
    "demand_days": "weekdays",
    "demand_keep_under": 3.0,
}


# Home Assistant's first-run step "core_config" adds integrations that call outside
# services (met.no weather, Radio Browser, Google Translate). Written as already done
# before the first start, so the step never runs and the simulated house calls nobody.
FIRST_RUN: dict[str, Any] = {
    "version": 4,
    "minor_version": 1,
    "key": "onboarding",
    "data": {"done": ["core_config"]},
}


def sunniest() -> str:
    """The city where it is closest to eleven in the morning."""
    return min(
        CITIES,
        key=lambda c: abs(datetime.now(ZoneInfo(CITIES[c][2])).hour - 11),
    )


# A folder that carries this file was made by these tools, so they may empty it.
MARKER = ".hecs-dev-folder"


def claim_folder(folder: Path) -> None:
    """Take a new or empty folder, or one of these tools' own, and mark it so."""
    ours = not folder.exists() or (
        folder.is_dir() and ((folder / MARKER).is_file() or not any(folder.iterdir()))
    )
    if not ours:
        raise SystemExit(
            f"Nothing in {folder} was touched, because it holds files that this tool "
            "did not make: name a new or empty folder, or delete this one yourself."
        )
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER).write_text("Made by the HECS developer tools. Safe to delete.\n")


def fresh_folder(folder: Path) -> None:
    """Empty a folder for a new house. Somebody else's folder is left alone."""
    claim_folder(folder)
    shutil.rmtree(folder, ignore_errors=True)
    claim_folder(folder)


def kept_city(config: Path) -> str | None:
    """The city a demo house already stands in. Its history belongs to that place."""
    try:
        written = (config / "configuration.yaml").read_text()
    except FileNotFoundError:
        return None
    lines = {line.strip() for line in written.splitlines()}
    return next(
        (name for name, place in CITIES.items() if f"time_zone: {place[2]}" in lines),
        None,
    )


def prepare(config: Path, city: str) -> None:
    """Write the settings and copy both integrations in."""
    latitude, longitude, zone = CITIES[city]
    config.mkdir(parents=True, exist_ok=True)
    (config / "configuration.yaml").write_text(
        CONFIGURATION.format(latitude=latitude, longitude=longitude, zone=zone)
    )
    first_run = config / ".storage" / "onboarding"
    if not first_run.exists():  # later starts keep what Home Assistant wrote
        first_run.parent.mkdir(exist_ok=True)
        first_run.write_text(json.dumps(FIRST_RUN, indent=2))
    target = config / "custom_components"
    shutil.rmtree(target, ignore_errors=True)
    ignore = shutil.ignore_patterns("__pycache__")
    for source in (ROOT / "custom_components", ROOT / "dev" / "custom_components"):
        shutil.copytree(source, target, dirs_exist_ok=True, ignore=ignore)


def add_hecs(config: Path, options: Path, *, demand: bool = True) -> None:
    """Put a finished HECS set-up where Home Assistant keeps its settings.

    The storm watch, the export limit and the car's grid limit are always added. A
    demand charge is added to the plan unless `demand` is False.
    """
    path = config / ".storage" / "core.config_entries"
    stored = json.loads(path.read_text())
    entries = stored["data"]["entries"]
    if any(e["domain"] == "hecs" for e in entries):
        return
    sim = next(e for e in entries if e["domain"] == "sim_house")
    wanted = json.loads(options.read_text())
    wanted["options"]["forecast_entries"] = [sim["entry_id"]]
    wanted["options"].update(V2_OPTIONS)
    if demand:
        wanted["options"]["plan"].update(DEMAND)
    for sub in wanted["subentries"]:
        if sub["subentry_type"] == "car":
            sub["data"].update(V2_CAR)
    entries.append(
        {
            **sim,
            "entry_id": "demo0hecs",
            "domain": "hecs",
            "title": "HECS",
            "data": {},
            "options": wanted["options"],
            "subentries": [
                {**sub, "subentry_id": f"demo0{i}", "unique_id": None}
                for i, sub in enumerate(wanted["subentries"])
            ],
        }
    )
    path.write_text(json.dumps(stored, indent=2))


def ready(states: list[dict[str, Any]], *, learned: bool) -> bool:
    """Whether HECS's pages have a plan to show, made after learning if `learned`."""
    said = [s["attributes"] for s in states if s["entity_id"].startswith("sensor.")]
    planned = any(len(a.get("plan") or []) > 1 for a in said)
    return planned and (not learned or any(a.get("days_learned") for a in said))


class Api:
    """Just enough of Home Assistant's API."""

    def __init__(self, session: aiohttp.ClientSession, port: int) -> None:
        """Remember where it is."""
        self.session, self.base = session, f"http://localhost:{port}"
        self.headers: dict[str, str] = {}

    async def call(self, method: str, path: str, body: Any = None) -> Any:
        """One request."""
        async with self.session.request(
            method, self.base + path, json=body, headers=self.headers
        ) as answer:
            text = await answer.text()
            if answer.status >= 400:
                raise RuntimeError(f"{method} {path}: {answer.status} {text}")
            return json.loads(text) if text else None

    async def wait(self) -> None:
        """Until it answers."""
        for _ in range(240):
            with contextlib.suppress(aiohttp.ClientError, RuntimeError):
                await self.call("GET", "/manifest.json")
                return
            await asyncio.sleep(0.5)
        raise RuntimeError("Home Assistant did not start")

    async def token(self, code: str) -> None:
        """Swap a login code for a token."""
        form = {"client_id": CLIENT, "grant_type": "authorization_code", "code": code}
        async with self.session.post(f"{self.base}/auth/token", data=form) as answer:
            token = (await answer.json())["access_token"]
        self.headers = {"Authorization": f"Bearer {token}"}

    async def login(self) -> None:
        """Create the demo user the first time, log in after that."""
        steps: list[dict[str, Any]] = []
        with contextlib.suppress(RuntimeError):  # gone once it is all done
            steps = await self.call("GET", "/api/onboarding")
        if any(s["step"] == "user" and not s["done"] for s in steps):
            person = {"name": "Demo", "username": "demo", "password": "demo"}
            answer = await self.call(
                "POST",
                "/api/onboarding/users",
                {**person, "client_id": CLIENT, "language": "en"},
            )
            await self.token(answer["auth_code"])
            await self.call("POST", "/api/onboarding/analytics")
            await self.call(
                "POST",
                "/api/onboarding/integration",
                {"client_id": CLIENT, "redirect_uri": CLIENT},
            )
            return
        flow = await self.call(
            "POST",
            "/auth/login_flow",
            {
                "client_id": CLIENT,
                "handler": ["homeassistant", None],
                "redirect_uri": CLIENT,
            },
        )
        answer = await self.call(
            "POST",
            f"/auth/login_flow/{flow['flow_id']}",
            {"client_id": CLIENT, "username": "demo", "password": "demo"},
        )
        await self.token(answer["result"])

    async def entries(self) -> set[str]:
        """Domains that are set up."""
        found = await self.call("GET", "/api/config/config_entries/entry")
        return {e["domain"] for e in found}

    async def owner_limit(self) -> None:
        """Give the stand-in export limit the owner's value once.

        It has no initial value in configuration.yaml, so a restart keeps whatever
        HECS last wrote, as a real inverter would.
        """
        data = {"entity_id": EXPORT_LIMIT, "value": EXPORT_LIMIT_W}
        await self.call("POST", "/api/services/input_number/set_value", data)

    async def set_goal(self, level: float) -> None:
        """Set HECS's daily battery goal, found by its English name."""
        for _ in range(120):
            for state in await self.call("GET", "/api/states"):
                name = str(state["attributes"].get("friendly_name", ""))
                if state["entity_id"].startswith("number.") and name.endswith(
                    "Battery goal"
                ):
                    data = {"entity_id": state["entity_id"], "value": level}
                    await self.call("POST", "/api/services/number/set_value", data)
                    return
            await asyncio.sleep(0.5)
        raise RuntimeError("HECS did not add its battery goal")

    async def planned(self, *, learned: bool) -> bool:
        """Wait until HECS has a plan to show. False after three minutes.

        HECS learns the history after it has started, and looks again every 30
        seconds (TICK_S in const.py), so three minutes is six of its looks.
        """
        for _ in range(360):
            if ready(await self.call("GET", "/api/states"), learned=learned):
                return True
            await asyncio.sleep(0.5)
        return False


def listen_on(config: Path, port: int, *, network: bool) -> None:
    """Say where Home Assistant listens: this computer only, unless `network`.

    Written where Home Assistant keeps these settings, before every start. An
    `http:` section in configuration.yaml would be on trial there, and undone
    after five minutes.
    """
    from homeassistant.components.http import config as http  # noqa: PLC0415

    wanted: dict[str, Any] = {"server_port": port}
    if not network:
        wanted["server_host"] = "127.0.0.1"
    stable = {
        **http.HTTP_STORAGE_SCHEMA(wanted),
        "created_at": datetime.now(UTC).isoformat(),
        "error": None,
        "error_message": None,
    }
    stored = {
        "version": http.STORAGE_VERSION,
        "minor_version": http.STORAGE_MINOR_VERSION,
        "key": http.STORAGE_KEY,
        "data": {"stable": stable, "pending": None, "yaml_migration_done": True},
    }
    path = config / ".storage" / http.STORAGE_KEY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stored, indent=2))


async def start(
    config: Path, port: int, *, network: bool = False
) -> asyncio.subprocess.Process:
    """Run Home Assistant."""
    folder = await asyncio.to_thread(config.resolve)
    await asyncio.to_thread(listen_on, folder, port, network=network)
    return await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "homeassistant",
        "-c",
        str(folder),
        # From the repo root Python can load custom_components before HA adds
        # its config folder, hiding the simulator in dev/custom_components.
        cwd=folder,
        env={**os.environ, "SETUP_PORT": str(port)},
    )


async def stop(process: asyncio.subprocess.Process) -> None:
    """Ask it to stop and wait."""
    if process.returncode is None:
        process.send_signal(signal.SIGINT)
        await process.wait()


async def main() -> None:
    """Prepare, start, seed, and stay up."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "dev" / ".demo")
    parser.add_argument("--city", choices=CITIES)
    parser.add_argument("--port", type=int, default=8199)
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--ready", action="store_true", help="set HECS up as well")
    parser.add_argument(
        "--network",
        action="store_true",
        help="let other computers on your network in; the login is demo / demo",
    )
    args = parser.parse_args()
    if args.fresh:
        fresh_folder(args.config)
    else:
        claim_folder(args.config)
    prepare(args.config, args.city or kept_city(args.config) or sunniest())
    process = await start(args.config, args.port, network=args.network)
    try:
        async with aiohttp.ClientSession() as session:
            api = Api(session, args.port)
            await api.wait()
            await api.login()
            if "sim_house" not in await api.entries():
                body = {"handler": "sim_house", "show_advanced_options": False}
                await api.call("POST", "/api/config/config_entries/flow", body)
                await api.call(
                    "POST", "/api/services/sim_house/seed_history", {"days": args.days}
                )
                await api.owner_limit()
            if args.ready and "hecs" not in await api.entries():
                await asyncio.sleep(15)  # settings are saved with a delay
                await stop(process)
                add_hecs(args.config, ROOT / "dev" / "hecs_settings.json")
                process = await start(args.config, args.port, network=args.network)
                await api.wait()
                await api.login()
                await api.set_goal(80)
            # The next line says the house is ready; the visual check starts on it.
            # Less than two days of made-up history hold no whole day to learn.
            if args.ready and not await api.planned(learned=args.days > 1):
                print(
                    "\n  HECS still has no plan: its pages may look empty.", flush=True
                )
        where = f"http://localhost:{args.port}"
        print(f"\n  Open {where} and log in as demo / demo\n", flush=True)
        while await process.wait() == RESTART:
            process = await start(args.config, args.port, network=args.network)
    finally:
        await stop(process)


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(main())
