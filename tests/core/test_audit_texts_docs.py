# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the guides must say what the program does."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.savings import cost_gap

ROOT = Path(__file__).parents[2]
HECS = ROOT / "custom_components/hecs"


def _doc(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _flat(name: str) -> str:
    """The text of a guide with every run of white space made one space."""
    return " ".join(_doc(name).split())


def _row(name: str, start: str) -> str:
    return next(line for line in _doc(name).splitlines() if line.startswith(start))


# ---- money-04
class _Prices:
    live = False
    limited = False

    def __init__(self, dear: float, other: float) -> None:
        self.dear, self.other = dear, other

    def import_rate(self, when: datetime) -> float:
        return self.dear if 15 <= when.hour < 21 else self.other


def _gap(dear: float, other: float) -> float:
    prices = _Prices(dear, other)
    start = int(datetime(2026, 1, 5, tzinfo=UTC).timestamp())
    rows = [
        HourRow(
            ts=start + 3600 * hour,
            grid_in=1.0,
            cost=dear if 15 <= hour < 21 else other,
        )
        for hour in range(24)
    ]
    return cost_gap(rows, prices, lambda ts: datetime.fromtimestamp(ts, UTC))


def test_money_04_missed_is_what_the_guides_say() -> None:
    """The guides call "Missed this month" money paid above the cheapest price."""
    # 1 kWh every hour: 6 at 0.50 and 18 at 0.20 is 6.60; all at 0.20 is 4.80.
    assert _gap(0.50, 0.20) == pytest.approx(1.80)
    assert _gap(0.30, 0.30) == pytest.approx(0.0)
    for name in ("README.md", "docs/dashboard.md", "docs/how-it-learns.md"):
        assert "cheapest price of" in _flat(name), name
    assert "cheapest price of each day" in _flat("docs/faq.md")
    for name, claim in (
        ("README.md", "perfect month"),
        ("docs/dashboard.md", "what perfect forecasts would still"),
        ("docs/how-it-learns.md", "a perfect month would have been"),
        ("docs/faq.md", "how much a perfect forecast would"),
    ):
        assert claim not in _flat(name), name


# ---- learn-10
def test_learn_10_air_conditioning_stays_in_learned_use() -> None:
    """The guide does not say air conditioning is taken out when it stays in."""
    # That it does stay in is proved by running a house, in test_audit_testq3_a.py:
    # test_lead_73_air_conditioning_stays_in_learned_use.
    text = _flat("docs/how-it-learns.md")
    assert "air conditioning that HECS knows about are taken out" not in text
    assert "Air conditioning stays in" in text


# ---- control-16
def test_control_16_the_actions_guide_lists_every_action() -> None:
    """Every action HECS offers has a heading, and the count is right."""
    names = re.findall(
        r"^(\w+):", (HECS / "services.yaml").read_text(encoding="utf-8"), re.M
    )
    assert len(names) == 13
    text = _doc("docs/automations.md")
    assert [n for n in names if f"### `hecs.{n}`" not in text] == []
    assert "HECS has thirteen actions." in text


# ---- hardware-14
def test_hardware_14_the_reason_for_no_export_limit_is_true() -> None:
    """A guide does not say HECS cannot write to an inverter that it writes to."""
    assert "| Hold |" in _row("docs/inverters.md", "| Fronius GEN24, hold only")
    row = _row("docs/inverters.md", "| Fronius (built in) |")
    assert "cannot write" not in row
    assert "No. It has no export limit" in row


# ---- hardware-15
def test_hardware_15_openevse_offers_what_the_guide_names() -> None:
    """The charger table names what Home Assistant's OpenEVSE really offers."""
    spec = find_spec("homeassistant")
    assert spec is not None
    assert spec.origin is not None
    openevse = Path(spec.origin).parent / "components/openevse"
    entities = json.loads((openevse / "strings.json").read_text("utf-8"))["entity"]
    assert not (openevse / "services.yaml").exists()
    row = _row("docs/chargers.md", "| **OpenEVSE**")
    assert "actions" not in row
    assert entities["select"]["override_state"]["name"] in row
    assert entities["switch"]["manual_override"]["name"] in row


# ---- setup-08
def test_setup_08_the_setup_advice_clears_the_message() -> None:
    """The advice for a price or period error fits the check the form makes."""
    text = _flat("docs/troubleshooting.md")
    assert "not in cents or pence" not in text
    assert "32 in cents or pence, or 0.32 in dollars, pounds or euros" in text
    assert "Two periods start at the same time" not in text
    assert "A period starts and ends at the same time" in text


# ---- setup-11
def test_setup_11_removal_names_the_dashboard_that_stays() -> None:
    """The removal steps tell the owner to delete the HECS tab or dashboard."""
    steps = " ".join(_doc("docs/install.md").split("## Remove")[1].split())
    assert "delete the **HECS** tab" in steps


# ---- inventory-03
def test_inventory_03_guides_use_the_sensor_names_on_screen() -> None:
    """No guide calls a sensor by a name that is no longer on the screen."""
    old = (
        "What is happening and why",
        "Trust in the forecasts",
        "Saved today",
        "Saved this month",
        "Battery size used",
        "Cheapest plan**",
        "Sun lost to the selling limit today",
        "in the battery** reading",
    )
    guides = [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]
    found = [
        f"{guide.name}: {name}"
        for guide in guides
        for name in old
        if name in " ".join(guide.read_text(encoding="utf-8").split())
    ]
    assert found == []


# ---- inventory-04
def test_inventory_04_guides_use_the_field_names_on_the_forms() -> None:
    """The guides name the fields as the setup forms label them."""
    old = {
        "docs/loads.md": (
            "What switches it",
            "| **Power** |",
            "Minutes a day",
            "Done sensor",
            "**From** and **to**",
        ),
        "docs/chargers.md": (
            "Switch that starts and stops charging",
            "Start and stop actions",
            "**Charge current** |",
            "**Battery level** |",
            "**Battery size** |",
            "**Target**",
            "lowest amps**",
            "highest amps**",
        ),
        "docs/wizard.md": (
            "**Wear cost**",
            "**Remove this period**",
            "**Appliance finished**",
            "**Fastest charge and discharge**",
        ),
        "docs/inverters.md": ("**Fastest charge and discharge",),
        "docs/power-plans.md": ("**Flat price** |", "**My own plan** |"),
    }
    found = [
        f"{name}: {label}"
        for name, labels in old.items()
        for label in labels
        if label in _doc(name)
    ]
    assert found == []


# ---- inventory-09
def test_inventory_09_the_energy_guide_names_no_old_release() -> None:
    """The energy model guide does not claim to belong to an old release."""
    assert "This guide accompanies 2." not in _doc("docs/energy-model.md")


# ---- release-06
def test_release_06_guides_give_the_real_age_limits() -> None:
    """The guides give the age at which HECS stops using each reading."""
    # The hour itself is proved in test_audit_testq3_a.py:
    # test_lead_73_an_indoor_temperature_counts_for_one_hour.
    safety = _doc("docs/safety.md")
    assert "A reading does not change for 15 minutes" not in safety
    assert "An indoor temperature has not been reported for one hour" in safety
    trouble = _flat("docs/troubleshooting.md")
    assert "has not changed for six hours, so HECS does not act" not in trouble
    assert "an indoor temperature that has not been reported for one hour" in trouble
    assert "or has not changed for 15 minutes" not in trouble


# ---- lead-15
def test_lead_15_victoria_owners_are_told_which_hours_to_change() -> None:
    """The free midday guide tells Victorian owners what differs from the template."""
    part = _doc("docs/power-plans.md").split("free midday power\n")[1]
    part = " ".join(part.split("\n## ")[0].split())
    assert "change the hours for South Australia" in part
    assert "14:00 to 16:00" in part
    assert "start the peak at 16:00" in part
