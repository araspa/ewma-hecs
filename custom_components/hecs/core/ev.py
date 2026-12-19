"""Car charging: follow the sun, use cheap power, or be full by a set time."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from math import floor
from typing import Any

from .ewma import Ewma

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

# Feeding a car from the home battery: gentle, and never the last of it.
FEED_KW = 3.0
FEED_KEEP_KWH = 2.0
FEED_START_KWH = 1.0
FEED_STOP_KWH = 0.3
FED = "Charging from the home battery, which holds more than the house needs"
PACK_AGREE = 0.15  # how far apart measured charges may be and still be believed

# Who gets the spare sun. The home battery's place in the order has this name.
BATTERY = "battery"
SHARE_FROM = 80.0  # below this the home battery keeps all the sun it can take
SHARE_FULL = 95.0  # from here the next in line may have all of it
SOLD_KW = 0.15  # more than this going out means the battery takes all it can
SOLD_FOR_S = 30.0  # for this long, so that one odd reading is not believed
TAKES_MORE_KW = 0.2
REMEMBER_S = 900.0
ASK_KW = 0.5
ASK_FOR_S = 180.0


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


def sun_into_battery(site: SiteState) -> float:
    """KW the home battery takes from the sun, not from the grid."""
    return max(site.battery_in_kw - site.grid_charging_kw, 0.0)


def surplus(site: SiteState, flexible_kw: float) -> float:
    """KW of sun the house itself does not need.

    It is what is sold, what the cars and loads that HECS runs use already
    (flexible_kw), and what the home battery takes from the sun. Buying power or
    draining the home battery makes it smaller.
    """
    free = site.export_kw - site.import_kw - site.battery_out_kw
    return free + site.grid_charging_kw + flexible_kw + sun_into_battery(site)


def handover(soc: float | None, start: float, full: float) -> float:
    """Share, 0 to 1, of the home battery's sun that the next in line may have.

    Below `start` the battery keeps it all. From `full` the next in line may have
    it all. In between the share grows evenly, so a car comes on gently instead
    of taking everything at once. The same number twice hands over in one step.
    """
    if soc is None or soc >= full:
        return 1.0
    if soc < start:
        return 0.0
    return (soc - start) / (full - start)


@dataclass
class Handover:
    """How much sun the home battery keeps while others wait for it.

    A battery that slows down near full, or that is limited, cannot use all it is
    given. Sun being sold while the battery charges shows how much it takes, and
    that is remembered. Without it a car that took the sold sun would be told to
    give it back, and the two would swap for ever.

    A car that takes all the rest hides whether the battery could take more by
    now. So every quarter of an hour the battery is offered a little more for a
    few minutes. If it takes it, the memory is dropped. If not, nothing changes.

    The fastest charge ever seen counts as well as the size that was typed in,
    so a size that was typed too small does not give the battery's sun away.
    """

    takes_kw: float | None = None
    learned_at: float = 0.0
    learned_soc: float = 0.0
    sold_since: float | None = None
    asked_at: float | None = None
    before_kw: float = 0.0
    peak_kw: float = 0.0

    def forget(self) -> None:
        """The battery was told to do something else, so what it took is old."""
        self.takes_kw, self.sold_since, self.asked_at = None, None, None

    def _check(self, site: SiteState, sun_in: float, soc: float) -> None:
        """Drop what was learned when it no longer holds, and ask now and then."""
        if self.takes_kw is None:
            return
        took = self.takes_kw if self.asked_at is None else self.before_kw
        if sun_in > took + TAKES_MORE_KW or soc < self.learned_soc - 1.0:
            self.takes_kw, self.asked_at = None, None
        elif self.asked_at is None:
            if site.ts - self.learned_at >= REMEMBER_S:
                self.before_kw, self.asked_at = self.takes_kw, site.ts
                self.takes_kw += ASK_KW
        elif site.ts - self.asked_at >= ASK_FOR_S:
            if sun_in > self.before_kw + TAKES_MORE_KW / 2:
                self.takes_kw = None  # it took some of the extra
            else:
                self.takes_kw, self.learned_at = self.before_kw, site.ts
            self.asked_at = None

    def _learn(self, site: SiteState, sun_in: float) -> None:
        soc = site.battery_soc
        if soc is None:
            self.forget()
            return
        self.peak_kw = max(self.peak_kw, sun_in)
        self._check(site, sun_in, soc)
        if site.export_kw <= SOLD_KW:
            self.sold_since = None
            return
        if self.sold_since is None:
            self.sold_since = site.ts
        if site.ts - self.sold_since >= SOLD_FOR_S:
            self.takes_kw, self.learned_at, self.learned_soc = sun_in, site.ts, soc
            self.asked_at = None

    def keep(
        self,
        site: SiteState,
        left_kw: float,
        share: float,
        most_kw: float,
        *,
        gradual: bool = True,
    ) -> float:
        """KW of `left_kw` that stays with the home battery.

        share is the part the next in line may have, from `handover`. most_kw is
        the fastest the battery charges. In one step (not gradual) the battery
        keeps what it takes now, or nothing.
        """
        sun_in = sun_into_battery(site)
        if not gradual:
            return (1.0 - share) * sun_in
        self._learn(site, sun_in)
        most = max(most_kw, self.peak_kw)
        room = most if self.takes_kw is None else min(most, self.takes_kw)
        return (1.0 - share) * max(min(left_kw, room), 0.0)


def spare_order(
    saved: Sequence[str] | None,
    cars: Sequence[str],
    loads: Sequence[str],
    *,
    battery: bool = True,
) -> list[str]:
    """Who gets the spare sun, first to last.

    With nothing saved: the home battery, then the cars, then everything else, in
    the order they were given. A saved order is followed as it is, and names it
    does not know are skipped. What it leaves out is fitted in as the usual order
    would have it: the home battery first, a car after the last car, and anything
    else at the end.
    """
    usual = [*([BATTERY] if battery else []), *cars, *loads]
    if not saved:
        return usual
    order: list[str] = []
    for key in saved:
        if key in usual and key not in order:
            order.append(key)
    if battery and BATTERY not in order:
        order.insert(0, BATTERY)
    after = [place for place, key in enumerate(order) if key in cars]
    if not after and battery:
        after = [order.index(BATTERY)]
    at = after[-1] + 1 if after else 0
    order[at:at] = [key for key in cars if key not in order]
    return [*order, *(key for key in loads if key not in order)]


def spare_for_cars(site: SiteState, flexible_kw: float) -> float:
    """KW that could be used without buying or draining the home battery.

    flexible_kw is what the cars and waiting loads are using already. The home
    battery comes first and hands over in one step at `battery_first_soc`.
    """
    share = handover(site.battery_soc, site.battery_first_soc, site.battery_first_soc)
    return surplus(site, flexible_kw) - (1.0 - share) * sun_into_battery(site)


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
        feed_kw: float = 0.0,
    ) -> CarCommand:
        """One decision. spare_kw already includes what this car is using.

        feed_kw is what the home battery may give this car on top of the sun.
        """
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
        fed = feed_kw - site.import_kw + site.export_kw if feed_kw > 0 else spare_kw
        command = self._solar(
            charging, min(max(spare_kw, fed), room), ceiling, site, car
        )
        if command.on and fed > spare_kw:
            return replace(command, reason=FED)
        return command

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
        now = self.amps or self.spec.amps(car.kw) or least
        if self.spec.adjustable and now > ceiling:
            # Going down protects the breaker, so it is instant, as in `_run`.
            self.amps, self.changed_at = ceiling, site.ts
        elif self.spec.adjustable and site.ts - self.changed_at >= CHANGE_WAIT_S:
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


def battery_feed(spare_kwh: float | None, running: bool) -> float:
    """KW the home battery may give a car, from the kWh the plan does not need.

    It starts with a clear kWh to give and stops before the keep-back is touched,
    so a small change in the plan cannot switch the car on and off.
    """
    if spare_kwh is None:
        return 0.0
    least = FEED_STOP_KWH if running else FEED_START_KWH
    return FEED_KW if spare_kwh - FEED_KEEP_KWH >= least else 0.0


@dataclass
class PackLearner:
    """Measures a car's battery from real charges: kWh in for each point gained.

    The size typed in at set-up is often the size on the brochure. A car that has
    lost some of its battery, or one whose size was a guess, is measured here.
    """

    size: Ewma = field(default_factory=lambda: Ewma(alpha=0.2, low=5.0, high=300.0))
    start_soc: float | None = None
    energy: float = 0.0
    last_ts: float | None = None

    def update(
        self, ts: float, soc: float | None, kw: float, charging: bool, loss: float = 0.1
    ) -> bool:
        """Feed one reading. Returns True when a charge was counted."""
        previous, self.last_ts = self.last_ts, ts
        if soc is None or previous is None or not 0 < ts - previous <= 600:
            self.start_soc = None
            return False
        if charging:
            if self.start_soc is None:
                self.start_soc, self.energy = soc, 0.0
            else:
                self.energy += kw * (1 - loss) * (ts - previous) / 3600
            return False
        if self.start_soc is None:
            return False
        rise, energy, self.start_soc = soc - self.start_soc, self.energy, None
        # A small rise is mostly rounding, and the top few points charge slowly.
        if rise < 15 or energy <= 0:
            return False
        return self.size.update(100 * energy / rise)

    def estimate(self, typed: float) -> tuple[float, bool]:
        """(kWh, confirmed). Unconfirmed means keep using the size that was typed."""
        size = self.size
        if size.value is None or size.n < 3 or size.std > PACK_AGREE * size.value:
            return typed, False  # too few charges, or charges that do not agree
        return size.value, True

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return self.size.dump()

    def load(self, data: Any) -> None:
        """Restore it."""
        self.size.load(data)


@dataclass
class MeterMatch:
    """Checks that the house meters see a car's power when it starts to charge.

    A car reading in the wrong unit, a charger on a circuit the house meter does
    not cover, or three phases typed as one all look the same from here: the house
    load does not rise by what the car says it takes. Then the car's power hides in
    the house load, or is counted twice, and every forecast is a little wrong.
    """

    share: Ewma = field(default_factory=lambda: Ewma(alpha=0.25, low=-1.0, high=4.0))
    base: float | None = None
    base_ts: float = 0.0
    since: float | None = None
    counted: bool = False

    def update(self, ts: float, house_kw: float | None, car_kw: float) -> None:
        """Feed one reading. house_kw is everything the house uses, car included."""
        if house_kw is None:
            self.since = None
            return
        if car_kw < 1.0:
            if car_kw < 0.1:
                old = (
                    house_kw
                    if self.base is None or ts - self.base_ts > 900
                    else self.base
                )
                self.base, self.base_ts = 0.5 * old + 0.5 * house_kw, ts
            self.since, self.counted = None, False
            return
        if self.since is None:
            self.since = ts
        settled = ts - self.since >= 120
        fresh = self.base is not None and ts - self.base_ts <= 900
        if settled and fresh and not self.counted and self.base is not None:
            self.counted = True
            self.share.update(min(max((house_kw - self.base) / car_kw, -1.0), 4.0))

    @property
    def seen(self) -> float | None:
        """Share of the car's power the house meters see, once that is clear."""
        if self.share.value is None or self.share.n < 6:
            return None
        return self.share.value

    @property
    def problem(self) -> str | None:
        """What to tell the owner, or None."""
        seen = self.seen
        if seen is None or 0.5 <= seen <= 1.8:
            return None
        return (
            f"the house meters see {seen:.0%} of the power this car reports; "
            "check its power sensor, volts and phases"
        )

    def dump(self) -> dict[str, Any]:
        """State worth keeping."""
        return self.share.dump()

    def load(self, data: Any) -> None:
        """Restore it."""
        self.share.load(data)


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
