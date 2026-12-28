# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The numbers and names the guides state are the ones the code has."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(name: str) -> str:
    """A file of the project, with its line breaks turned into spaces."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def section(name: str, heading: str) -> str:
    """The text under one heading of a guide, up to the next heading."""
    text = (ROOT / name).read_text(encoding="utf-8")
    found = re.search(rf"^#+ {re.escape(heading)}\n(.*?)(?=^#+ |\Z)", text, re.M | re.S)
    assert found, f"{name} has no heading {heading}"
    return " ".join(found.group(1).split())


def seconds(name: str) -> int:
    """A time in seconds, as price_feed.py sets it."""
    source = (ROOT / "custom_components/hecs/price_feed.py").read_text("utf-8")
    found = re.search(rf"^{name}\b[^=\n]*= (\d+)", source, re.M)
    assert found
    return int(found.group(1))


def test_guides_say_when_silent_amber_prices_are_dropped() -> None:
    """Both guides give the time after which Amber's old prices are not used."""
    minutes = f"{seconds('AMBER_GONE_S') // 60} minutes"
    amber = section("docs/power-plans.md", "Amber Electric")
    assert f"fresh prices come from Amber's integration for {minutes}" in amber
    assert f"give no price for {minutes}" in amber
    assert minutes in section("docs/troubleshooting.md", "The price is out of date")


def test_text_c5_troubleshooting_has_the_two_health_messages() -> None:
    """A message under Health that HECS can show has its place in the guide."""
    code = read("custom_components/hecs/devices.py")
    guide = read("docs/troubleshooting.md")
    assert "Could not reach the charger" in code
    assert "could not reach the charger" in guide
    assert '"set its temperature"' in code
    assert "Could not set its temperature" in guide
    assert "Could not reset the charger current" in code
    assert "could not reset the charger current" in guide


def test_text_c7_actions_guide_gives_both_plan_lengths() -> None:
    """The plan is 36 hours, and 48 in one case."""
    short = re.search(
        r"HORIZON_HOURS\b[^=]*= (\d+)", read("custom_components/hecs/const.py")
    )
    assert short
    guide = section("docs/automations.md", "`hecs.best_time`")
    assert f"{short.group(1)} hours ahead" in guide
    assert "48" in guide


def test_text_c3_faq_names_the_synergy_plans_for_wa() -> None:
    """Outside the published plans, WA has as many templates as the guide says."""
    plans = read("custom_components/hecs/plans.py")
    assert plans.count("price_pages=_SYNERGY_PAGES") == 3
    answer = read("docs/faq.md").split("**Can it find my plan for me?**")[1]
    assert "three Synergy plans" in answer.split("**Can it start")[0]


def test_text_d2_dashboard_guide_names_the_card_labels() -> None:
    """The labels the guide explains are the ones the card shows."""
    card = read("custom_components/hecs/power-flow.js")
    guide = read("docs/dashboard.md")
    assert "Check plug" in card
    assert "**Check plug**" in guide
    for label in ("Location unknown", "Plug unknown", "Power unknown"):
        assert label in card
        assert f"**{label}**" in guide


def test_text_d3_wizard_guide_quotes_the_second_submit() -> None:
    """The guide tells what the form says about a price read from a bill."""
    words = "press Submit again"
    assert words in read("custom_components/hecs/translations/en.json")
    assert words in read("docs/wizard.md")


def test_text_d6_developer_guide_names_both_page_checks() -> None:
    """The switches the developer guide gives exist in the tools."""
    guide = read("dev/README.md")
    assert "--previous" in read("dev/mobile_check.py")
    assert "--previous old.js" in guide
    assert "HECS_SAVE_PAGES" in read("tests/ha/test_dashboard_tab_follows_home.py")
    assert "HECS_SAVE_PAGES" in guide


def test_text_release_steps_say_old_plan_prices_stop_a_release() -> None:
    """A release stops on due prices, and the steps say where to look."""
    assert "def stale_prices" in read("scripts/build_release.py")
    steps = section("CONTRIBUTING.md", "Make a release")
    assert "git tag" in steps
    assert "custom_components/hecs/plans.py" in steps
