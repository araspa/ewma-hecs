# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Power plan templates for the set-up wizard.

Templates marked `checked` include prices. Other templates supply the hours
and ask for prices. Confirm all rates before use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .const import (
    CONF_BASE_RATE,
    CONF_EXPORT_RATE,
    CONF_PLAN_NAME,
    CONF_PLAN_TYPE,
    CONF_SUPPLY,
    CONF_WINDOWS,
    PLAN_FLAT,
    PLAN_LIVE,
    PLAN_TOU,
)

PERTH = "Australia/Perth"  # Synergy sells to homes in the south-west of WA
DARWIN = "Australia/Darwin"  # the Northern Territory


@dataclass(frozen=True)
class Period:
    """A price period. A rate of None is asked for."""

    name: str
    start: str
    end: str
    rate: float | None = None
    days: str = "all"
    direction: str = "import"

    def draft(self) -> dict[str, Any]:
        """The same shape as the options use."""
        return {
            "name": self.name,
            "rate": self.rate,
            "start": self.start,
            "end": self.end,
            "days": self.days,
            "months": [],
            "direction": self.direction,
        }


@dataclass(frozen=True)
class Template:
    """A plan to start from. Prices are in whole currency units."""

    key: str
    name: str
    kind: str = PLAN_TOU
    base: float | None = None
    export: float | None = None
    supply: float | None = None
    periods: tuple[Period, ...] = field(default=())
    checked: bool = False
    # The Home Assistant integration that brings this company's prices, if any.
    source: str | None = None
    # Where the plan is sold, as a time zone. Checked plans for the house's own
    # zone are added to the plan comparison by themselves.
    zone: str | None = None
    # For checked prices: the day they were compared with the company's own pages,
    # the last day before new ones are expected, and those pages.
    checked_on: date | None = None
    valid_to: date | None = None
    price_pages: tuple[str, ...] = ()

    def options(self) -> dict[str, Any]:
        """The plan in the same shape as the options use."""
        return {
            CONF_PLAN_TYPE: self.kind,
            CONF_PLAN_NAME: self.name,
            CONF_BASE_RATE: self.base,
            CONF_EXPORT_RATE: self.export,
            CONF_SUPPLY: self.supply,
            CONF_WINDOWS: [p.draft() for p in self.periods],
        }


_SYNERGY_EXPORT = Period("Evening buyback", "15:00", "21:00", 0.10, direction="export")
_SYNERGY_DAY = (
    Period("Super off-peak", "09:00", "15:00", 0.08852),
    Period("Peak", "15:00", "21:00", 0.553253),
)
_SYNERGY_CHECKED = date(2026, 12, 24)
# Synergy gives no end date. Its last price changes were on a 1 July.
_SYNERGY_VALID_TO = date(2027, 6, 30)
_SYNERGY_PAGES = (
    "https://www.synergy.net.au/pricechanges",
    "https://www.synergy.net.au/~/media/Files/PDF-Library/"
    "Standard_Electricity_Prices_Charges_brochure.pdf",
    "https://www.synergy.net.au/Your-home/Manage-account/"
    "Solar-connections-and-upgrades/Distributed-Energy-Buyback-Scheme",
)

TEMPLATES: dict[str, Template] = {
    t.key: t
    for t in (
        Template("flat", "My plan", PLAN_FLAT),
        Template("own", "My plan"),
        Template(
            "peak_offpeak",
            "Peak and off-peak",
            periods=(
                Period("Peak", "15:00", "21:00"),
                Period("Off-peak", "22:00", "07:00"),
            ),
        ),
        Template(
            "free_midday",
            "Free midday power",
            periods=(
                Period("Free power", "11:00", "14:00", 0.0),
                Period("Peak", "15:00", "21:00"),
            ),
        ),
        Template("live", "Live prices", PLAN_LIVE),
        Template(
            "synergy_ev",
            "Synergy EV Add-On",
            base=0.243431,
            export=0.02,
            supply=1.327806,
            periods=(
                *_SYNERGY_DAY,
                Period("Overnight", "23:00", "06:00", 0.199172),
                _SYNERGY_EXPORT,
            ),
            checked=True,
            zone=PERTH,
            checked_on=_SYNERGY_CHECKED,
            valid_to=_SYNERGY_VALID_TO,
            price_pages=_SYNERGY_PAGES,
        ),
        Template(
            "synergy_midday",
            "Synergy Midday Saver",
            base=0.243431,
            export=0.02,
            supply=1.327806,
            periods=(*_SYNERGY_DAY, _SYNERGY_EXPORT),
            checked=True,
            zone=PERTH,
            checked_on=_SYNERGY_CHECKED,
            valid_to=_SYNERGY_VALID_TO,
            price_pages=_SYNERGY_PAGES,
        ),
        Template(
            "synergy_a1",
            "Synergy Home Plan (A1)",
            base=0.332621,
            export=0.02,
            supply=1.192419,
            periods=(_SYNERGY_EXPORT,),
            checked=True,
            zone=PERTH,
            checked_on=_SYNERGY_CHECKED,
            valid_to=_SYNERGY_VALID_TO,
            price_pages=_SYNERGY_PAGES,
        ),
        Template(
            "amber",
            "Amber Electric",
            PLAN_LIVE,
            source="amberelectric",
        ),
        Template(
            "octopus_agile",
            "Agile Octopus",
            PLAN_LIVE,
            source="octopus_energy",
        ),
        Template(
            "octopus_go",
            "Octopus Go",
            periods=(Period("Off-peak", "00:30", "05:30"),),
        ),
        Template(
            "octopus_intelligent_go",
            "Intelligent Octopus Go",
            periods=(Period("Off-peak", "23:30", "05:30"),),
        ),
        Template(
            "octopus_cosy",
            "Cosy Octopus",
            periods=(
                Period("Cosy morning", "04:00", "07:00"),
                Period("Cosy afternoon", "13:00", "16:00"),
                Period("Cosy evening", "22:00", "00:00"),
                Period("Peak", "16:00", "19:00"),
            ),
        ),
        Template(
            "octopus_flux",
            "Octopus Flux",
            periods=(
                Period("Cheap", "02:00", "05:00"),
                Period("Peak", "16:00", "19:00"),
                Period("Cheap export", "02:00", "05:00", direction="export"),
                Period("Peak export", "16:00", "19:00", direction="export"),
            ),
        ),
        Template("tibber", "Tibber", PLAN_LIVE, source="tibber"),
        Template("nordpool", "Nord Pool spot price", PLAN_LIVE, source="nordpool"),
    )
}


def company_plans(time_zone: str, taken: set[str]) -> list[dict[str, Any]]:
    """Checked plans sold where the house is, that it is not already compared on."""
    # A home may still use the old name of the Perth zone.
    if time_zone == "Australia/West":
        time_zone = PERTH
    return [
        t.options()
        for t in TEMPLATES.values()
        if t.checked and t.zone == time_zone and t.name not in taken
    ]
