"""Car charging: follow the sun, use cheap power, or be full by a set time."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import floor

OFF = "off"
SOLAR = "solar"
CHEAP = "cheap"
SMART = "smart"
NOW = "now"
MODES = (OFF, SOLAR, CHEAP, SMART, NOW)

START_HOLD_S = 90.0
RESTART_WAIT_S = 600.0
CHANGE_WAIT_S = 45.0
IMPORT_STOP_S = 300.0
HARD_IMPORT_KW = 2.0
OUTSIDE_STOP_S = 120.0
STEP_UP = 4
STEP_DOWN = 6


@dataclass(frozen=True)
class CarSpec:
    """What the owner told us about the car and charger."""

    key: str
    name: str
    volts: float = 230.0
    phases: int = 1
    min_amps: int = 6
    max_amps: int = 32
    battery_kwh: float = 60.0
    adjustable: bool = True  # the charge current can be changed

    def kw(self, amps: float) -> float:
        """Power at this current."""
        return amps * self.volts * self.phases / 1000

    def amps(self, kw: float) -> int:
        """Whole amps that fit inside this power."""
        return max(floor(kw * 1000 / (self.volts * self.phases) + 1e-6), 0)


@dataclass(frozen=True)
class CarState:
    """One reading of the car. None means unknown, never 'no'."""

    plugged: bool | None
    charging: bool | None
    kw: float = 0.0
    soc: float | None = None
    target_soc: float = 80.0
    home: bool | None = None


@dataclass(frozen=True)
class SiteState:
    """One reading of the house, as the car controller needs it."""

    ts: float
    export_kw: float
    import_kw: float
    battery_in_kw: float = 0.0
    battery_out_kw: float = 0.0
    battery_soc: float | None = None
    battery_first_soc: float = 80.0  # below this the home battery is filled first
    import_limit_kw: float = 100.0
    grid_charging_kw: float = 0.0


@dataclass(frozen=True)
class CarCommand:
    """What the car should do. `on` None means leave it alone."""

    on: bool | None
    amps: int
    reason: str


def spare_for_cars(site: SiteState, flexible_kw: float) -> float:
    """KW that could be used without buying or draining the home battery.

    flexible_kw is what the cars and waiting loads are using already.
    """
    spare = site.export_kw - site.import_kw + flexible_kw - site.battery_out_kw
    spare += site.grid_charging_kw
    if site.battery_soc is None or site.battery_soc >= site.battery_first_soc:
        spare += max(site.battery_in_kw - site.grid_charging_kw, 0.0)
    return spare


@dataclass
class CarController:
    """Decides for one car. Holds only timers; the caller does the switching."""

    spec: CarSpec
    ours: bool = False
    above_since: float | None = None
    short_since: float | None = None
    stopped_at: float = float("-inf")
    changed_at: float = float("-inf")
    amps: int = 0
    mode: str = ""
    seen_charging: bool = False
    quiet_since: float | None = None
    outside_stops: int = 0

    def _watch(self, mode: str, car: CarState, ts: float) -> None:
        """Count charges that ended without HECS asking for it."""
        if mode != self.mode:
            self.mode, self.outside_stops = mode, 0
        if car.charging:
            self.seen_charging, self.quiet_since = True, None
        elif self.ours and self.seen_charging:
            if self.quiet_since is None:
                self.quiet_since = ts
            elif ts - self.quiet_since >= OUTSIDE_STOP_S:
                self.outside_stops += 1
                self.seen_charging, self.quiet_since = False, None
                self.stopped_at, self.ours, self.amps = ts, False, 0

    def decide(
        self,
        mode: str,
        car: CarState,
        site: SiteState,
        spare_kw: float,
        *,
        cheap: bool = False,
        booked: bool = False,
    ) -> CarCommand:
        """One decision. spare_kw already includes what this car is using."""
        self._watch(mode, car, site.ts)
        charging = bool(car.charging)
        if mode == OFF:
            return self._release(charging, site, "Charging control is off")
        if car.home is False:
            self._reset()
            return CarCommand(None, 0, "Car is away")
        if car.plugged is False:
            self._reset()
            return CarCommand(None, 0, "Not plugged in")
        if car.soc is not None and car.soc >= car.target_soc:
            return self._release(charging, site, f"Charged to {car.soc:.0f}%")
        if self.outside_stops >= 2 and not charging:
            return CarCommand(
                None, 0, "The car keeps stopping itself; leaving it until replugged"
            )
        room = site.import_limit_kw - site.import_kw + car.kw + site.export_kw
        ceiling = min(self.spec.amps(room), self.spec.max_amps)
        if mode == NOW:
            return self._run(ceiling, site, "Charging now because you asked", car)
        if mode == CHEAP and cheap:
            return self._run(ceiling, site, "Charging on cheap power", car)
        if mode == SMART and booked:
            return self._run(ceiling, site, "Charging in its booked cheap time", car)
        return self._solar(charging, min(spare_kw, room), ceiling, site, car)

    def _reset(self) -> None:
        # Unplugging is not a failed start, so it must not arm the restart wait.
        self.above_since = self.short_since = None
        self.stopped_at = float("-inf")
        self.ours = self.seen_charging = False
        self.quiet_since = None
        self.outside_stops = 0
        self.amps = 0

    def _stop(self, site: SiteState, reason: str) -> CarCommand:
        self.stopped_at = site.ts
        self.above_since = self.short_since = None
        self.ours = self.seen_charging = False
        self.amps = 0
        return CarCommand(False, 0, reason)

    def _release(self, charging: bool, site: SiteState, reason: str) -> CarCommand:
        if charging and self.ours:
            return self._stop(site, reason)
        self.above_since = self.short_since = None
        return CarCommand(None, 0, reason)

    def _run(
        self, ceiling: int, site: SiteState, reason: str, car: CarState
    ) -> CarCommand:
        self.above_since = self.short_since = None
        wanted = ceiling if self.spec.adjustable else self.spec.max_amps
        if ceiling < self.spec.min_amps or wanted > ceiling:
            if car.charging and self.ours:
                return self._stop(site, "Paused: the house is near its power limit")
            return CarCommand(None, 0, "Waiting: the house is near its power limit")
        # Going down protects the breaker, so it is instant. Going up is gentle.
        settled = site.ts - self.changed_at >= CHANGE_WAIT_S
        if not self.amps or wanted < self.amps or (settled and wanted != self.amps):
            self.amps, self.changed_at = wanted, site.ts
        self.ours = True
        return CarCommand(True, self.amps, reason)

    def _solar(
        self,
        charging: bool,
        spare_kw: float,
        ceiling: int,
        site: SiteState,
        car: CarState,
    ) -> CarCommand:
        least = self.spec.min_amps if self.spec.adjustable else self.spec.max_amps
        need_kw = self.spec.kw(least)
        if not charging:
            return self._solar_start(spare_kw, need_kw, least, ceiling, site)
        if not self.ours:
            return CarCommand(None, 0, "Somebody else started this charge")
        if ceiling < least:
            return self._stop(site, "Paused: the house is near its power limit")
        if spare_kw >= need_kw - 0.15:
            self.short_since = None
        elif self.short_since is None:
            self.short_since = site.ts
        if self.short_since is not None:
            hard = spare_kw < need_kw - HARD_IMPORT_KW
            limit = IMPORT_STOP_S / 2 if hard else IMPORT_STOP_S
            if site.ts - self.short_since >= limit:
                return self._stop(site, "Stopped: not enough spare sun")
        if self.spec.adjustable and site.ts - self.changed_at >= CHANGE_WAIT_S:
            now = self.amps or self.spec.amps(car.kw) or least
            want = max(min(self.spec.amps(spare_kw), ceiling), least)
            # One more amp has to be covered by real spare sun, so it never hunts.
            if want > now and spare_kw < self.spec.kw(now + 1) + 0.1:
                want = now
            new = max(min(want, now + STEP_UP), now - STEP_DOWN, least)
            if new != self.amps:
                self.amps, self.changed_at = new, site.ts
        return CarCommand(True, self.amps or least, "Charging on spare sun")

    def _solar_start(
        self,
        spare_kw: float,
        need_kw: float,
        least: int,
        ceiling: int,
        site: SiteState,
    ) -> CarCommand:
        self.short_since = None
        if spare_kw < need_kw + 0.1 or ceiling < least:
            # Short dips are ignored once a start has been sent.
            if not self.ours:
                self.above_since = None
            return CarCommand(None, 0, f"Waiting for {need_kw:.1f} kW of spare sun")
        if self.above_since is None:
            self.above_since = site.ts
        if site.ts - self.stopped_at < RESTART_WAIT_S:
            return CarCommand(None, 0, "Waiting a few minutes before restarting")
        if site.ts - self.above_since < START_HOLD_S:
            return CarCommand(None, 0, "Checking that the spare sun lasts")
        fits = min(self.spec.amps(spare_kw), ceiling)
        self.amps = fits if self.spec.adjustable else self.spec.max_amps
        self.changed_at, self.ours = site.ts, True
        return CarCommand(True, self.amps, "Charging on spare sun")


def car_order(cars: Sequence[tuple[str, float | None, bool]]) -> list[str]:
    """Who gets spare sun first: already charging, then the emptiest.

    Each item is (key, state of charge, charging now).
    """
    ranked = sorted(cars, key=lambda c: (not c[2], 50.0 if c[1] is None else c[1]))
    return [key for key, _, _ in ranked]


def energy_needed(
    battery_kwh: float, soc: float | None, target: float, loss: float = 0.1
) -> float:
    """KWh from the wall to reach the target. An unknown SoC asks for a third."""
    gap = target / 3 if soc is None else target - soc
    return max(gap, 0.0) / 100 * battery_kwh / (1 - loss)
