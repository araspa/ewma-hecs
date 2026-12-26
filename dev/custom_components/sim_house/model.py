# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A small house made of numbers: sun, battery, car, pool, hot water and air-con.

Nothing here knows about Home Assistant, so the same house is used for the live demo,
for the history that HECS learns from, and for the fast cost test in `dev/race.py`.
Power is in kW, energy in kWh, temperature in Celsius.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from math import acos, asin, cos, degrees, exp, pi, radians, sin
from random import Random

AUTO = "auto"
CHARGE = "charge_from_grid"
HOLD = "block_discharging"
EXPORT = "discharge_to_grid"
MODES = [AUTO, HOLD, CHARGE, EXPORT]

# Typical use in each hour of the day, starting at midnight.
NIGHT = (0.30, 0.28, 0.27, 0.26, 0.27, 0.35, 0.80, 1.10, 0.85, 0.55, 0.50, 0.55)
NOON = (0.70, 0.55, 0.50, 0.60, 0.90, 1.70, 2.30, 2.10, 1.50, 1.10, 0.70, 0.40)
BASE = (*NIGHT, *NOON)


def sun(when: datetime, latitude: float, longitude: float) -> tuple[float, float]:
    """(height, compass bearing) of the sun in degrees, to about a degree."""
    utc = when.timestamp() / 86400
    day = utc + 2440587.5 - 2451545.0
    g = radians((357.529 + 0.98560028 * day) % 360)
    q = 280.459 + 0.98564736 * day
    ecliptic = radians((q + 1.915 * sin(g) + 0.020 * sin(2 * g)) % 360)
    tilt = radians(23.439)
    declination = asin(sin(tilt) * sin(ecliptic))
    # Equation of time, then the hour angle from local solar time.
    ascension = degrees(acos(max(-1, min(1, cos(ecliptic) / cos(declination)))))
    if sin(ecliptic) < 0:
        ascension = 360 - ascension
    equation = ((q - ascension + 180) % 360 - 180) / 15
    solar = (utc % 1) * 24 + longitude / 15 + equation
    angle = radians((solar - 12) * 15)
    lat = radians(latitude)
    height = asin(
        sin(lat) * sin(declination) + cos(lat) * cos(declination) * cos(angle)
    )
    below = cos(height) * cos(lat) or 1e-9
    ratio = (sin(declination) - sin(height) * sin(lat)) / below
    bearing = degrees(acos(max(-1.0, min(1.0, ratio))))
    if sin(angle) > 0:
        bearing = 360 - bearing
    return degrees(height), bearing


@dataclass
class Switches:
    """Everything that can be told to do something else."""

    mode: str = AUTO
    charge_kw: float = 5.0
    discharge_kw: float = 5.0
    car_on: bool = False
    car_amps: int = 16
    plugged: bool = True
    pool: bool = False
    hot_water: bool = False
    ac: str = "off"
    ac_target: float = 24.0
    cloud: float | None = None  # overrides the weather when set
    meters: bool = True  # off makes every power sensor unavailable
    dark: bool = False  # on means the panels make nothing, as at night


@dataclass
class House:
    """The house right now. Call `step` to move time forward."""

    latitude: float
    longitude: float
    switches: Switches = field(default_factory=Switches)
    soc: float = 55.0
    car_soc: float = 48.0
    indoor: float = 24.0
    tank: float = 0.5  # hot water left to heat today, 0 is hot
    # Last step
    north: float = 0.0
    west: float = 0.0
    load: float = 0.5
    battery: float = 0.0  # positive charges
    grid: float = 0.0  # positive buys
    outdoor: float = 20.0
    car: float = 0.0
    pool: float = 0.0
    water: float = 0.0
    ac: float = 0.0
    dishes: float = 0.0

    capacity: float = 13.5
    limit: float = 5.0
    floor: float = 5.0
    one_way: float = 0.95
    volts: float = 230.0
    car_kwh: float = 60.0
    car_limit: float = 80.0
    export_kw: float | None = None  # the most the inverter may sell, if limited

    @property
    def pv(self) -> float:
        """Both groups of panels together."""
        return self.north + self.west

    def clouds(self, when: datetime) -> float:
        """Cloud cover 0..1. The same day always has the same weather."""
        if self.switches.cloud is not None:
            return self.switches.cloud
        day = Random(when.toordinal())
        base = day.choice((0.0, 0.05, 0.1, 0.2, 0.35, 0.8))
        return min(max(base + 0.25 * base * sin(when.hour * day.uniform(0.5, 2)), 0), 1)

    def temperature(self, when: datetime) -> float:
        """Outdoor temperature: warmest mid-afternoon, different each day."""
        day = Random(when.toordinal() * 7)
        summer = cos((when.timetuple().tm_yday - 15) / 365 * 2 * pi)
        middle = 18 + day.uniform(-3, 5) + 5 * summer * (1 if self.latitude < 0 else -1)
        hour = when.hour + when.minute / 60
        return middle + 6 * cos((hour - 15) / 24 * 2 * pi)

    def panels(self, when: datetime, bearing: float, kwp: float) -> float:
        """Output of one group of panels tilted at 22 degrees."""
        height, azimuth = sun(when, self.latitude, self.longitude)
        if height <= 0 or self.switches.dark:
            return 0.0
        h, tilt = radians(height), radians(22)
        facing = cos(radians(azimuth - bearing))
        direct = max(sin(h) * cos(tilt) + cos(h) * sin(tilt) * facing, 0.0)
        strength = 0.95 * exp(-0.15 / max(sin(h), 0.05))
        cloud = self.clouds(when)
        light = direct * strength * (1 - 0.85 * cloud) + 0.1 * sin(h) * (1 + cloud)
        return kwp * light * 0.86

    def base_load(self, when: datetime) -> float:
        """What the house uses besides the things that can be switched."""
        usual = BASE[when.hour]
        if when.weekday() >= 5 and 9 <= when.hour < 17:
            usual += 0.4
        wobble = Random(int(when.timestamp() // 300)).uniform(0.85, 1.2)
        return usual * wobble

    def step(self, when: datetime, seconds: float) -> None:
        """Move the house to `when`, which is `seconds` after the last step."""
        s, hours = self.switches, seconds / 3600
        self.outdoor = self.temperature(when)
        sunny = 0 if self.latitude < 0 else 180
        self.north = self.panels(when, sunny, 5.0)
        self.west = self.panels(when, 270, 5.0)

        on = s.car_on and s.plugged and self.car_soc < self.car_limit
        self.car = min(max(s.car_amps, 6), 32) * self.volts / 1000 if on else 0.0
        self.car_soc += self.car * 0.9 * hours / self.car_kwh * 100
        self.pool = 1.1 if s.pool else 0.0
        # Full power while there is water to heat, then only the 0.25 kW it loses.
        heat = min(2.4, self.tank * 5 / (hours or 1 / 3600) + 0.25)
        self.water = heat if s.hot_water else 0.0
        self.tank = min(max(self.tank + (0.25 - self.water) * hours / 5, 0.0), 1.0)
        minute = when.hour * 60 + when.minute
        self.dishes = 1.1 if 13 * 60 <= minute < 13 * 60 + 50 else 0.0
        self._climate(hours)
        self.load = (
            self.base_load(when)
            + self.car
            + self.pool
            + self.water
            + self.ac
            + self.dishes
        )
        self._battery(hours)
        self.grid = self.load + self.battery - self.pv
        self._keep_to_export_limit()

    def _keep_to_export_limit(self) -> None:
        """Turn the panels down, as an inverter at its export limit does."""
        if self.export_kw is None:
            return
        cut = min(-self.grid - self.export_kw, self.pv)
        if cut > 0:
            keep = 1 - cut / self.pv
            self.north *= keep
            self.west *= keep
            self.grid += cut

    def _climate(self, hours: float) -> None:
        s = self.switches
        gap = {"cool": self.indoor - s.ac_target, "heat": s.ac_target - self.indoor}
        self.ac = (
            min(max(gap.get(s.ac, 0.0) + 0.6, 0.0), 1.0) * 2.5 if s.ac in gap else 0
        )
        pushed = self.ac * (-1.6 if s.ac == "cool" else 1.6)
        gain = (self.outdoor - self.indoor) / 14 + 0.12 * self.pv + pushed
        self.indoor += gain * hours

    def _battery(self, hours: float) -> None:
        s, spare = self.switches, self.pv - self.load
        if s.mode == CHARGE:
            wanted = s.charge_kw
        elif s.mode == EXPORT:
            wanted = -s.discharge_kw
        elif s.mode == HOLD:
            wanted = max(spare, 0.0)
        else:
            wanted = spare
        wanted = min(max(wanted, -self.limit), self.limit)
        # A step that takes no time (the first one) still has a full or empty battery.
        span = hours or 1 / 3600
        room = (100 - self.soc) / 100 * self.capacity / self.one_way / span
        left = (self.soc - self.floor) / 100 * self.capacity * self.one_way / span
        wanted = min(max(wanted, -max(left, 0.0)), max(room, 0.0))
        self.battery = wanted
        stored = wanted * self.one_way if wanted > 0 else wanted / self.one_way
        self.soc += stored * hours / self.capacity * 100


def habits(house: House, when: datetime, seconds: float) -> None:
    """What people did before they had HECS: timers and bad luck."""
    s = house.switches
    s.pool = 18 <= when.hour < 22
    s.hot_water = 17 <= when.hour < 20
    s.plugged = when.hour >= 18 or when.hour < 7
    if when.hour == 12:
        used = 14 * seconds / 3600  # driving, which stops at 20 percent
        house.car_soc = max(house.car_soc - used, min(house.car_soc, 20))
    s.car_on, s.car_amps = s.plugged, 32
    if house.indoor > 26.5:
        s.ac = "cool"
    elif house.indoor < 18.5:
        s.ac = "heat"
    elif (s.ac == "cool" and house.indoor < 24) or (
        house.indoor > 22 and s.ac == "heat"
    ):
        s.ac = "off"
