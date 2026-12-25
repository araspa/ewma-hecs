# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: the guides quote the program's own names, figures and rules."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from custom_components.hecs.core import battery_control, loads
from custom_components.hecs.core.caution import Caution
from custom_components.hecs.foresight import Foresight

ROOT = Path(__file__).parents[2]
HECS = ROOT / "custom_components/hecs"


def _flat(name: str) -> str:
    """The text of a file with every run of white space made one space."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def _quotes(name: str, *words: str) -> None:
    text = _flat(name)
    assert [word for word in words if word not in text] == []


def _program(name: str, *words: str) -> None:
    text = (HECS / name).read_text(encoding="utf-8")
    assert [word for word in words if word not in text] == []


# ==== 1
def test_lead_68_a_load_status_is_quoted_as_the_program_writes_it() -> None:
    """The troubleshooting guide names the three statuses a waiting load can show."""
    said = (
        "There is enough spare solar power to run it now",
        "Power is cheap now",
        "Off. No spare sun or cheap power right now",
    )
    _program("coordinator.py", *said)
    _quotes("docs/troubleshooting.md", *said)
    assert "Spare sun can run it for free now" not in _flat("docs/troubleshooting.md")


# ==== 2
def test_planner_11_the_careful_figure_moves_all_three_days() -> None:
    """The plan scales a poor, an expected and a good day, and the guides say so."""
    caution = SimpleNamespace(hit_rate=0.8, plan_on=Caution(blend=0.9).plan_on)
    days = [(0.3, 10.0, 1.0), (0.4, 20.0, 1.0), (0.3, 30.0, 1.0)]
    planned = Foresight.scenarios(SimpleNamespace(caution=caution), days)
    # Halfway is 15, the careful figure 0.9 * 10 + 0.1 * 20 = 11.
    assert [round(sun * 3) for _, sun, _ in planned] == [22, 44, 66]
    _quotes("docs/forecasts.md", "all three days", "four days in five")
    assert "plans on a figure the real sun beats" not in _flat("README.md")


# ==== 3
def test_requests_troubleshooting_quotes_the_program() -> None:
    """Names the troubleshooting guide sends an owner to are the program's own."""
    _program("translations/en.json", "Power you sell", "Your house and Watch only")
    _program("const.py", '"grid_export"')
    _program("inverters.py", "stopped before the end")
    _program("ai_comparison.py", "The chosen AI task cannot be used now.")
    _program("core/ai_usage.py", "The saved AI request count could not be read")
    _quotes(
        "docs/troubleshooting.md",
        "*grid export*",
        "**Power you sell**",
        "**Your house and Watch only**",
        "*Warm up to* must be above *too cold* and no higher than *too hot*",
        "stopped before the end",
        "The chosen AI task cannot be used now.",
        "The saved AI request count could not be read",
        "does not sell from the battery until it reports again",
    )
    assert "tiers, demand charges" not in _flat("docs/troubleshooting.md")


# ==== 4
def test_requests_safety_states_the_program_figures() -> None:
    """The waits and tries in the safety guide are the ones in the program."""
    assert loads.STOP_TRIES == 5
    assert battery_control.RENEW_EVERY_S == 600
    _program("core/curtail.py", "ZERO_SHARE = 0.05")
    _quotes(
        "docs/safety.md",
        "HECS does not sell from the battery on an old battery level",
        "the battery level has reported in the last six hours",
        "for up to 12 hours",
        "half an hour",
        "every ten minutes. After three tries it tells you",
        "5 % or less of your own value: HECS takes it for its own 0",
        "puts your value back in the old one",
        "asks five times, a minute apart, and then every ten minutes",
    )


# ==== 5
def test_requests_dashboard_names_what_the_card_shows() -> None:
    """Labels of the power flow card are quoted as the card writes them."""
    _program("power-flow.js", "Check meter", "House usage now")
    _quotes(
        "docs/dashboard.md",
        "**House usage now**",
        "**Check meter**",
        "wrong clock",
        "Solar and Grid open the path",
    )


# ==== 6
def test_requests_energy_and_automations_match_the_program() -> None:
    """Peak boundaries, watched cars and the charge actions are told as they work."""
    _quotes("docs/energy-model.md", "45 minutes off a whole hour")
    _quotes("docs/energy-model.md", "A car HECS only watches stays in house use")
    _quotes(
        "docs/automations.md",
        "A restart of Home Assistant or a reload of HECS ends the charge",
        "no more than the goal needs",
        "**Charge up to**",
        "If a chosen phone cannot be reached",
    )
    _program("translations/en.json", "Charge up to")


# ==== 7
def test_requests_power_plans_say_what_is_counted() -> None:
    """Demand charges, special prices, holidays and repeated names are explained."""
    _quotes(
        "docs/power-plans.md",
        "shows no best case when it has a demand charge",
        "count at the price you paid",
        "*Name (2)*",
        "Public holidays count as weekend if you have Workday",
        "It cannot count a controlled load",
        "first half hour of the month",
        "from midnight to midnight",
    )


# ==== 8
def test_requests_chargers_say_what_a_power_sensor_and_a_plug_do() -> None:
    """The car guide states the two minutes, the status words and the size rule."""
    _program("readings.py", '"preparing"', '"paused"', '"finishing"', '"completed"')
    _quotes(
        "docs/chargers.md",
        "With a charging power sensor, HECS measures it afterwards",
        "Without one the size you typed stays in use",
        "The same two minutes cover a plug sensor that stops reporting",
        "you pull the cable out",
        "Preparing, Paused, Finishing and Completed",
    )


# ==== 9
def test_requests_privacy_says_what_leaves_the_home() -> None:
    """The privacy guide lists what a bill and a diagnostics file keep back."""
    _program("second_opinion.py", "at least")
    _quotes(
        "docs/privacy.md",
        '"at least" before the solar energy',
        "a date of birth, a pension, a concession or a medical need",
        "a postcode on its own",
        "only numbers and plain words such as on or off are kept",
    )


# ==== 10
def test_requests_ai_comparison_says_which_days_and_requests_count() -> None:
    """Days that judge no forecast, and requests after a change, are explained."""
    _quotes(
        "docs/ai-comparison.md",
        "held back for more than half an hour is not scored",
        "could not tell a car or flexible load apart",
        "only requests made since the change",
    )


# ==== 11
def test_requests_setup_guides_match_the_forms() -> None:
    """Inverter, wizard and project guides use the names on the screens."""
    _program("translations/en.json", "Plan and reason", "all of them together")
    _quotes("docs/inverters.md", "Your actions must reach the end")
    _quotes("docs/inverters.md", "is not written again")
    _quotes("docs/connect.md", "Type the size of all your batteries together")
    _quotes("docs/wizard.md", "HECS needs both", "press Submit again")
    _quotes("CONTRIBUTING.md", "**Plan and reason**")
    _quotes(".github/ISSUE_TEMPLATE/bug.yml", '"Plan and reason" sensor')
