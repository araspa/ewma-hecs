# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Car charging: follow the sun, use cheap power, or be full by a set time."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from math import floor, isfinite
from statistics import median
from typing import Any

from .ewma import Ewma, clamp

OFF = "off"
SOLAR = "solar"
CHEAP = "cheap"
SMART = "smart"
NOW = "now"
MODES = (OFF, SOLAR, CHEAP, SMART, NOW)

START_HOLD_S = 90.0
RESTART_WAIT_S = 600.0
CLOUDY_WAIT_S = 1200.0  # when the last stop was less than CLOUDY_FOR_S ago
CLOUDY_FOR_S = 3600.0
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
NOW_WORD = "Charging now because you asked"
CHEAP_WORD = "Charging on cheap power"
BOOKED_WORD = "Charging in its booked cheap time"
# A car charging on bought power. The home battery must not run it.
BOUGHT = (NOW_WORD, CHEAP_WORD, BOOKED_WORD)
OTHERS = "Somebody else started this charge"
NOT_SURE = "Running since before HECS restarted. Not sure it is ours, so leaving it"
PART_SUN = "Charging with partial solar cover. Grid power is allowed"
LOW_SUN = "Spare solar is low. Charging will pause if the shortage continues"
NEAR_LIMIT = "Waiting: the house is near its power limit"
PAUSED_LIMIT = "Paused: the house is near its power limit"
PACK_AGREE = 0.15  # how far apart measured charges may be and still be believed
LATE_LEVEL_S = 1200.0  # the last level of a charge may come this late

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
# A full car is left alone until it has dropped this many points, so the small
# losses of a parked car do not wake it for a top-up every hour.
RESTART_GAP = 3.0
LEAST_SUN_SHARE = 0.25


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
    grid_soc: float = 100.0  # bought power fills it no higher than this; sun goes on
    tracked: bool = False
    ready: bool = True  # configured level and power readings are trustworthy
    continuing: bool = True  # no evidence of a plug or charger change
    left_on: bool = False  # the switch is still on, only because HECS turned it on
    current_known: bool = True  # the current of the charger can be read, if it has one

    @property
    def location_ok(self) -> bool:
        """Only a positive vehicle location permits home charging."""
        return self.home is True

    @property
    def home_kw(self) -> float:
        """Only a charge at this house contributes to its power balance."""
        return self.kw if self.location_ok and self.plugged is True else 0.0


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
    # The home battery is kept for the house while a car charges on bought power,
    # so what it gives the house now will come from the grid.
    battery_held: bool = False
    # What the home battery gives the cars now, beyond what the rest of the house
    # needs after the sun. It is not room on the grid for any car.
    battery_to_cars_kw: float = 0.0


@dataclass(frozen=True)
class CarCommand:
    """What the car should do. `on` None means leave it alone."""

    on: bool | None
    amps: int
    reason: str
    claim_amps: int = 0  # priority for spare sun, never sent to the charger


def sun_into_battery(site: SiteState) -> float:
    """KW the home battery takes from the sun, not from the grid."""
    return max(site.battery_in_kw - site.grid_charging_kw, 0.0)


def load_with_cars(
    load_kw: float | None,
    *,
    pv: float,
    grid_in: float | None,
    grid_out: float | None,
    battery_kw: float,
) -> float | None:
    """The house load with the cars in it, for sharing the battery with them.

    A load sensor or an inverter may leave out a car charger on its own circuit,
    so the balance of the meters, which always holds the cars, is used when it
    says more. battery_kw is what the battery gives, less what it takes.
    """
    if grid_in is None and grid_out is None:
        return load_kw
    balance = pv + (grid_in or 0.0) - (grid_out or 0.0) + battery_kw
    return balance if load_kw is None else max(load_kw, balance)


def battery_to_cars(
    battery_out_kw: float, load_kw: float | None, pv_kw: float, cars_kw: float
) -> float:
    """KW the home battery gives the cars, when it runs the rest of the house first.

    The rest of the house is the load less the cars, after the sun. What the
    battery gives beyond that goes into the cars. With no load reading, all the
    battery gives up to what the cars draw is counted, to be safe.
    """
    cars = max(cars_kw, 0.0)
    out = max(battery_out_kw, 0.0)
    if load_kw is None:
        return min(out, cars)
    house = max(load_kw - cars - max(pv_kw, 0.0), 0.0)
    return clamp(out - house, 0.0, cars)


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
    restart_wait: float = RESTART_WAIT_S
    changed_at: float = float("-inf")
    amps: int = 0
    mode: str = ""
    seen_charging: bool = False
    quiet_since: float | None = None
    outside_stops: int = 0
    full_at: float | None = None  # the target it last reached
    grid_full_at: float | None = None  # the limit for bought power it last reached
    last_home_ts: float | None = None
    interrupted: bool = False
    power_fault: bool = False
    unsure: bool = False  # ours before a restart, and not known since
    ended: bool = False  # a charge with an end has ended: stop, unless wanted
    left_behind: bool = False  # our switch stayed on while the car was away
    home_idle_since: float | None = None  # and it is back, but does not charge

    def _same_charge(self, car: CarState, ts: float) -> bool:
        """Whether nothing speaks against our own charge, a short while on."""
        return (
            self.ours
            and self.amps > 0
            and self.last_home_ts is not None
            and 0 <= ts - self.last_home_ts <= OUTSIDE_STOP_S
            and car.plugged is True
            # A charge that was only just asked for may still have to begin.
            and (car.charging is not False or not self.seen_charging)
            and car.continuing
        )

    def _continuous(self, car: CarState, ts: float) -> bool:
        """Only a short dropout can be bridged, never a departure."""
        return (
            self._same_charge(car, ts)
            and (car.charging is True or not self.seen_charging)
            and car.ready
        )

    @property
    def went_quiet(self) -> bool:
        """Whether our charge has just ended, and nobody knows yet for how long."""
        return self.ours and self.seen_charging and self.quiet_since is not None

    def asked_again(self) -> None:
        """A person wants a charge now, so earlier stops no longer count."""
        self.outside_stops = 0
        self.seen_charging, self.quiet_since = False, None

    def gap(self, car: CarState, ts: float) -> bool:
        """Whether the plug or the location went missing only a moment ago.

        That is no unplugged car, so the charge keeps its owner. After two
        minutes it could be another car or another charge. The other readings
        may come back a little later than the plug, and are waited for too.
        """
        if car.plugged is not None:
            if self.interrupted and self._same_charge(car, ts):
                late = not car.ready or not car.current_known
                return car.home is None or (car.home is True and late)
            return car.home is None and self._continuous(car, ts)
        return (
            car.home is not False
            and self.last_home_ts is not None
            and 0 <= ts - self.last_home_ts <= OUTSIDE_STOP_S
            and (car.continuing or not self.ours)
        )

    @staticmethod
    def _reached(soc: float, level: float, at: float | None) -> float | None:
        """Whether the car still counts as having reached a level it was filled to."""
        if soc >= level:
            return level
        if at is not None and (at != level or soc <= level - RESTART_GAP):
            return None
        return at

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
        battery_budget_kw: float | None = None,
        running_kw: float = 0.0,
        sun_share: float = 1.0,
        most_amps: int | None = None,
    ) -> CarCommand:
        """One decision. spare_kw already includes what this car is using.

        running_kw is the measured draw of lower priority loads that may
        take several minutes to stop. They cannot give the car their sun yet.
        feed_kw is what the home battery may give this car on top of the sun.
        sun_share is how much of the car's lowest charge speed the spare sun has
        to cover before it starts. At 1 it charges on sun alone. At 0.5 it starts
        on half and the grid gives the rest.
        most_amps is one more upper bound, from the room on the phases.
        """
        # A charge of its own that HECS sees running ends that claim.
        behind = self.left_behind and not (self.ours and car.charging)
        self.left_behind = car.left_on and (behind or car.home is False)
        if car.home is False or car.charging:
            self.home_idle_since = None
        # Even releasing control can issue a stop. Never stop a charge elsewhere.
        if not car.location_ok:
            if self.gap(car, site.ts):
                # No writes here. Keep a pending deadline only while the same
                # confirmed home session keeps drawing its expected current.
                self.interrupted = self.ours
            else:
                self._reset()
            reason = "Car is away" if car.home is False else "Car location is unknown"
            return CarCommand(None, 0, reason)
        if self.gap(car, site.ts):
            # No writes here either, and nothing to forget: it was not unplugged.
            if car.plugged is None:
                self.interrupted = self.ours
                return CarCommand(None, 0, "Plug status is unknown")
            if car.current_known:
                # Our own charge again. Power and level get until the next update.
                self.interrupted, self.last_home_ts = False, site.ts
            return CarCommand(None, 0, "Waiting for fresh car readings")
        if self.interrupted and not self._continuous(car, site.ts):
            self._reset()
        self.interrupted = False
        self.last_home_ts = site.ts
        if car.plugged is not True:
            out = car.plugged is False
            if out:
                self.power_fault = False
            # Left on, our switch would start the next car at any price and hour.
            # Watching only, HECS lets go of its own charge and does nothing more.
            stop = out and car.left_on and (self.ours or mode != OFF)
            self._reset()
            return CarCommand(
                False if stop else None,
                0,
                "Not plugged in" if out else "Plug status is unknown",
            )
        charging = bool(car.charging)
        if self.left_behind and car.charging is False:
            if self.home_idle_since is None:
                self.home_idle_since = site.ts
            elif site.ts - self.home_idle_since >= OUTSIDE_STOP_S:
                # Our switch did not start it, so a later charge is a person's.
                self.left_behind = False
        if self.ours or car.charging is False:
            self.unsure = False
        if self.power_fault:
            return CarCommand(None, 0, "Check charger power and reconnect the car")
        if car.charging is None and not car.ready and self.ours:
            # Missing or implausible meter power cannot confirm a stop.
            # The home, plug and current must still identify our own session.
            self.power_fault = True
            if car.continuing:
                return self._stop(site, "Cannot verify charger power")
            self._reset()
            return CarCommand(None, 0, "Cannot verify the same charge")
        if mode == OFF:
            if charging and car.ready:
                # Watch-only completion alerts still need a measured charge.
                # Observing a manual session never makes it ours.
                self.seen_charging = True
            if car.charging is False and not self.ended:
                self.ours = self.seen_charging = False
                self.amps = 0
            return self._release(charging, site, "Charging control is off")
        if not car.ready:
            return self._release(charging, site, "Waiting for fresh car readings")
        if charging and self.left_behind and not self.ours:
            # Our own switch started this charge as the car came home, so it is
            # ours to end. Nobody chose it, so it gets no wait for more sun.
            self.ours, self.left_behind = True, False
            self.short_since = site.ts - IMPORT_STOP_S
        self._watch(mode, car, site.ts)
        if charging and not self.ours and mode != NOW:
            return CarCommand(None, 0, NOT_SURE if self.unsure else OTHERS)
        grid_ok = True
        if car.soc is not None:
            self.full_at = self._reached(car.soc, car.target_soc, self.full_at)
            # Asked to charge now, the car tops up as soon as it is under target.
            asked = mode == NOW and car.soc < car.target_soc
            if self.full_at is not None and not asked:
                return self._release(charging, site, f"Charged to {car.soc:.0f}%")
            grid_soc = min(car.grid_soc, car.target_soc)
            self.grid_full_at = self._reached(car.soc, grid_soc, self.grid_full_at)
            grid_ok = self.grid_full_at is None
        if self.outside_stops >= 2 and not charging:
            return CarCommand(
                None, 0, "The car keeps stopping itself; leaving it until replugged"
            )
        room = site.import_limit_kw - site.import_kw + car.kw + site.export_kw
        ceiling = min(self.spec.amps(room), self.spec.max_amps)
        # Bought power. When the home battery is kept for the house while the car
        # buys, the house moves onto the grid: what the battery gives now is not
        # room on the grid, for Charge now too, or the main breaker could trip.
        # When the battery is not kept, as in a demand window, it runs the rest of
        # the house first, and what it gives the cars beyond that is not grid room
        # for any car: the car gets only the room left on the grid. The battery may
        # still cover the car, as HECS does not hold it there; it keeps the car no
        # faster than the grid room allows.
        held = site.battery_out_kw if site.battery_held else site.battery_to_cars_kw
        bought = min(self.spec.amps(room - held), self.spec.max_amps)
        if most_amps is not None:
            ceiling, bought = min(ceiling, most_amps), min(bought, most_amps)
        if mode == NOW:
            return self._run(bought, site, NOW_WORD, car)
        if mode == CHEAP and cheap and grid_ok:
            return self._run(bought, site, CHEAP_WORD, car)
        if mode == SMART and booked and grid_ok:
            return self._run(bought, site, BOOKED_WORD, car)
        # A top-up may use only the proven battery budget. The hard ceiling
        # drops immediately even if the ordinary solar ramp would wait.
        bounded = mode == SOLAR and battery_budget_kw is not None
        if bounded and battery_budget_kw is not None:
            ceiling = min(ceiling, self.spec.amps(min(battery_budget_kw, feed_kw)))
        priority = min(spare_kw, room)
        spare_kw -= running_kw
        fed = feed_kw - site.import_kw + site.export_kw if feed_kw > 0 else spare_kw
        share = clamp(sun_share, LEAST_SUN_SHARE, 1.0)
        if site.battery_soc is not None and site.battery_soc < site.battery_first_soc:
            share = 1.0  # the home battery is still filling, so it must not pay
        if not grid_ok:
            share = 1.0  # past the grid limit nothing may be bought for the car
        command = self._solar(
            charging,
            min(max(spare_kw, fed), room),
            ceiling,
            site,
            car,
            share,
            bounded=bounded,
        )
        least = self.spec.min_amps if self.spec.adjustable else self.spec.max_amps
        need = self.spec.kw(least) * share
        if (
            command.on is None
            and self.spec.amps(room) < least
            and max(spare_kw, fed) >= need + 0.1
        ):
            command = replace(command, reason=NEAR_LIMIT)  # it is not the sun
        if running_kw > 0:
            # Keep the priority claim separate from the charge current. A
            # pump may need longer to stop than the car needs to start, and
            # one step of the current ramp may be smaller than the pump.
            ready = not charging and site.ts - self.stopped_at >= self.restart_wait
            if (command.on or ready) and priority >= need + 0.1 and ceiling >= least:
                claim = max(least, min(self.spec.amps(priority), ceiling))
                command = replace(command, claim_amps=claim)
        if command.on and fed > spare_kw:
            return replace(command, reason=FED)
        if command.reason == LOW_SUN:
            return command
        if command.on and not grid_ok and mode in (CHEAP, SMART):
            return replace(
                command,
                reason=f"Past {min(car.grid_soc, car.target_soc):.0f}%, so on spare"
                " sun only",
            )
        return command

    def _reset(self) -> None:
        # Unplugging is not a failed start, so it must not arm the restart wait.
        self.above_since = self.short_since = None
        self.stopped_at = float("-inf")
        self.ours = self.seen_charging = False
        self.quiet_since = None
        self.outside_stops = 0
        self.amps = 0
        self.full_at = self.grid_full_at = None
        self.last_home_ts = None
        self.interrupted = self.unsure = False

    def _stop(
        self, site: SiteState, reason: str, wait: float = RESTART_WAIT_S
    ) -> CarCommand:
        self.stopped_at, self.restart_wait = site.ts, wait
        self.above_since = self.short_since = None
        self.ours = self.seen_charging = False
        self.amps = 0
        return CarCommand(False, 0, reason)

    def lower(self, amps: int, ts: float, reason: str) -> CarCommand | None:
        """Lower our running charge. It never raises, starts or stops one."""
        amps = max(amps, self.spec.min_amps)
        if not (self.ours and self.spec.adjustable and amps < self.amps):
            return None
        self.amps, self.changed_at = amps, ts
        return CarCommand(True, amps, reason)

    def stand_down(self, car: CarState, site: SiteState, reason: str) -> CarCommand:
        """Stop the charge HECS started, and start nothing. Others are left alone."""
        ours = self.ours
        command = self.decide(OFF, car, site, 0.0)
        if command.on is not None or not car.location_ok or self.gap(car, site.ts):
            return command
        if car.plugged is False and car.left_on:
            return CarCommand(False, 0, reason)  # or it starts the next charge
        # Our switch must not stay on. It also starts a charge by itself when the
        # car comes home to it, and that charge is ours to stop.
        idle = car.charging is False and (ours or car.left_on)
        if car.plugged is True and (idle or (self.left_behind and car.left_on)):
            return self._stop(site, reason)
        return command

    def _release(self, charging: bool, site: SiteState, reason: str) -> CarCommand:
        if self.ours and (charging or self.ended):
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
                return self._stop(site, PAUSED_LIMIT)
            return CarCommand(None, 0, NEAR_LIMIT)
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
        share: float = 1.0,
        *,
        bounded: bool = False,
    ) -> CarCommand:
        least = self.spec.min_amps if self.spec.adjustable else self.spec.max_amps
        full_kw = self.spec.kw(least)
        need_kw = full_kw * share
        if self.ended and self.ours and spare_kw < need_kw - 0.15:
            # No wait for a cloud: nothing but the ended charge wanted grid power.
            return self._stop(site, "Stopped: the charge you asked for has ended")
        if not charging:
            return self._solar_start(
                spare_kw, need_kw, least, ceiling, site, bounded=bounded
            )
        if ceiling < least:
            return self._stop(site, PAUSED_LIMIT)
        if spare_kw >= need_kw - 0.15:
            self.short_since = None
        elif self.short_since is None:
            self.short_since = site.ts
        if self.short_since is not None:
            hard = spare_kw < need_kw - HARD_IMPORT_KW
            limit = IMPORT_STOP_S / 2 if hard else IMPORT_STOP_S
            if site.ts - self.short_since >= limit:
                # Passing clouds should not switch a car on and off all day.
                again = site.ts - self.stopped_at < CLOUDY_FOR_S
                wait = CLOUDY_WAIT_S if again else RESTART_WAIT_S
                return self._stop(site, "Stopped: not enough spare sun", wait)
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
        if self.short_since is not None:
            return CarCommand(True, self.amps or least, LOW_SUN)
        if spare_kw < full_kw - 0.15 and share < 1.0:
            return CarCommand(True, self.amps or least, PART_SUN)
        return CarCommand(True, self.amps or least, "Charging on spare sun")

    def _solar_start(
        self,
        spare_kw: float,
        need_kw: float,
        least: int,
        ceiling: int,
        site: SiteState,
        *,
        bounded: bool = False,
    ) -> CarCommand:
        self.short_since = None
        if spare_kw < need_kw + (0 if bounded else 0.1) or ceiling < least:
            # Short dips are ignored once a start has been sent.
            if not self.ours:
                self.above_since = None
            return CarCommand(None, 0, f"Waiting for {need_kw:.1f} kW of spare sun")
        if self.above_since is None:
            self.above_since = site.ts
        if site.ts - self.stopped_at < self.restart_wait:
            return CarCommand(None, 0, "Waiting a few minutes before restarting")
        if site.ts - self.above_since < START_HOLD_S:
            return CarCommand(None, 0, "Checking that the spare sun lasts")
        fits = max(min(self.spec.amps(spare_kw), ceiling), least)
        self.amps = fits if self.spec.adjustable else self.spec.max_amps
        self.changed_at, self.ours = site.ts, True
        reason = (
            PART_SUN
            if spare_kw < self.spec.kw(least) - 0.15
            else "Charging on spare sun"
        )
        return CarCommand(True, self.amps, reason)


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
    A car may show its last level only a while after the charge. So a charge is
    counted when it ends, and counted anew with each level that still comes in.
    """

    size: Ewma = field(default_factory=lambda: Ewma(alpha=0.2, low=5.0, high=300.0))
    start_soc: float | None = None
    energy: float = 0.0
    last_ts: float | None = None
    before: Ewma = field(default_factory=Ewma)  # the size without this charge
    ended_at: float | None = None  # None: no level is waited for
    end_soc: float = 0.0  # the level shown as it ended
    used_soc: float = 0.0  # the level it was last counted with
    last_soc: float | None = None  # the level of the update before
    left_soc: float | None = None  # a start level given up for a lower one

    def update(
        self, ts: float, soc: float | None, kw: float, charging: bool, loss: float = 0.1
    ) -> bool:
        """Feed one reading. Returns True when a charge was counted."""
        previous, self.last_ts = self.last_ts, ts
        shown, self.last_soc = self.last_soc, soc
        if soc is None or previous is None or not 0 < ts - previous <= 600:
            self.start_soc = self.ended_at = None
            return False
        if self.ended_at is not None and (
            ts - self.ended_at > LATE_LEVEL_S or (charging and soc < self.end_soc)
        ):
            self.settle()  # a car that starts again from a lower level has driven
        jumped = (
            self.start_soc is not None
            and shown is not None
            and self.left_soc is not None
            and shown < self.left_soc <= soc
            and soc - shown > shown - self.start_soc
        )
        if jumped:
            # The lower level was wrong: it jumps back in one step, where a charge
            # climbs. So it counts from here, with the energy from now on.
            self.start_soc, self.energy, self.left_soc = soc, 0.0, None
        if charging:
            if self.start_soc is None:
                self.start_soc, self.energy, self.left_soc = soc, 0.0, None
                self.before = replace(self.size)
            elif self.ended_at is None and not jumped:
                self.energy += kw * (1 - loss) * (ts - previous) / 3600
                if shown is not None and max(shown, soc) < self.start_soc:
                    # The first level was from before the drive. Two in a row are
                    # lower, so it is no odd reading, and it counts from here.
                    self.left_soc = self.start_soc
                    self.start_soc, self.energy = soc, 0.0
            self.ended_at = None  # after a short pause the same charge goes on
            return False
        if self.start_soc is None:
            return False
        if self.ended_at is None:
            self.ended_at = ts
            self.end_soc = self.used_soc = soc
        elif max(soc, self.end_soc) == self.used_soc:
            return False
        self.used_soc = max(soc, self.end_soc)
        self.size = replace(self.before)
        rise = self.used_soc - self.start_soc
        # A small rise is mostly rounding, and the top few points charge slowly.
        if rise < 15 or self.energy <= 0:
            return False
        return self.size.update(100 * self.energy / rise)

    def settle(self) -> None:
        """Wait no longer for a level. What was counted stays."""
        if self.ended_at is not None:
            self.start_soc = self.ended_at = None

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


# A whole-house rise can precede the car's power report by a minute.
# Keep several samples on each side of that uncertain interval.
METER_DELAY_S = 60.0
METER_SETTLE_S = 120.0
METER_GAP_S = 90.0
METER_IDLE_S = 60.0
METER_VERSION = 2


@dataclass
class MeterMatch:
    """Compare one quiet baseline and one settled reading per home charge.

    A gap, overlapping appliance change or interrupted session is not evidence
    of a wiring fault. Only the score survives a restart, never a partial start.
    """

    share: Ewma = field(default_factory=lambda: Ewma(alpha=0.25, low=0.0, high=4.0))
    base: float | None = None
    base_ts: float = 0.0
    counted: bool = False
    previous: dict[str, float | int] | None = None
    _last: float | None = None
    _quiet: list[tuple[float, float]] = field(default_factory=list)
    _active: list[tuple[float, float, float]] = field(default_factory=list)

    def _close(self) -> None:
        self.counted = True
        self.base = None
        self._active.clear()
        self._quiet.clear()

    def _idle(self, ts: float, house: float) -> None:
        if self.base is not None:
            self._close()
        if self._quiet and ts - self._quiet[-1][0] < 5:
            return
        self._quiet = [(t, kw) for t, kw in self._quiet if ts - t <= 180]
        self._quiet.append((ts, house))
        # A single false zero must never count the same session twice.
        if len(self._quiet) >= 3 and ts - self._quiet[0][0] >= METER_IDLE_S:
            self.counted = False

    def _baseline(self, ts: float, sent_at: float | None) -> None:
        # Ignore the last minute of apparent idle, even when the car says zero.
        before = [(t, kw) for t, kw in self._quiet if ts - t > METER_DELAY_S]
        if len(before) < 2 or before[-1][0] - before[0][0] < 15:
            # An immediate HECS start can have a shorter history. Its own
            # pre-command reading still predates any load from that request.
            if sent_at is None or not 0 <= ts - sent_at <= METER_GAP_S:
                self._close()
                return
            before = [(t, kw) for t, kw in self._quiet if t <= sent_at]
        baseline = [kw for _, kw in before]
        if not baseline or max(baseline) - min(baseline) > 0.4:
            self._close()
            return
        self.base, self.base_ts = median(baseline), before[-1][0]
        self._quiet.clear()

    def update(
        self,
        ts: float,
        house_kw: float | None,
        car_kw: float | None,
        *,
        sent_at: float | None = None,
    ) -> None:
        """Take an ordered pair of house and vehicle readings in kW."""
        if not isfinite(ts) or (self._last is not None and ts <= self._last):
            return
        if self._last is not None and ts - self._last > METER_GAP_S:
            self._close()
        self._last = ts
        if (
            house_kw is None
            or isinstance(house_kw, bool)
            or not 0 <= house_kw < 1e6
            or car_kw is None
            or isinstance(car_kw, bool)
            or not 0 <= car_kw < 1e6
        ):
            self._close()
            return
        if car_kw < 0.1:
            self._idle(ts, house_kw)
            return
        if self.counted:
            self._quiet.clear()  # interrupted idle does not add up
            return
        if self.base is None:
            self._baseline(ts, sent_at)
        if self.base is None or ts - self.base_ts > 900:
            self._close()
            return
        if car_kw < 1.0:
            self._active.clear()
            return
        self._measure(ts, house_kw, car_kw, self.base)

    def _measure(self, ts: float, house: float, car: float, base: float) -> None:
        if self._active and abs(car - self._active[0][2]) > 0.05 * car:
            self._active.clear()  # a ramp needs a new steady window
        if self._active and ts - self._active[-1][0] < 5:
            return
        self._active.append((ts, house, car))
        if ts - self._active[0][0] < METER_SETTLE_S:
            return
        # Allow the site meter time to catch up, too. A large drop while
        # charging is steady means another load changed during this start.
        final = [(kw, power) for t, kw, power in self._active if ts - t <= 60]
        demand = [kw for kw, _ in final]
        high = max(kw for _, kw, _ in self._active)
        self._close()
        if len(final) < 2 or high - min(demand) > max(0.4, 0.1 * car):
            return
        rise = median(demand) - base
        power = median(kw for _, kw in final)
        # A simultaneous large appliance stopping can look exactly like a
        # low ratio. If the entire charge fits in the new total, abstain.
        if rise < -0.15 or (
            rise < power / 2 and power - rise >= 2 and median(demand) >= power
        ):
            return
        self.share.update(clamp(rise / power, 0.0, 4.0))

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
        """Preserve the pre-upgrade score separately from qualified samples."""
        return {
            **self.share.dump(),
            "version": METER_VERSION,
            "previous": self.previous,
        }

    def load(self, data: Any) -> None:
        """Requalify the old timing-sensitive score once, without losing it."""
        if not isinstance(data, dict):
            return
        if data.get("version") == METER_VERSION:
            self.share.load(data)
            prior = data.get("previous")
        elif "version" not in data:
            prior = data
        else:
            return
        old = Ewma(low=-1.0, high=4.0)
        old.load(prior)
        if old.value is not None:
            self.previous = {"value": old.value, "n": old.n}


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
