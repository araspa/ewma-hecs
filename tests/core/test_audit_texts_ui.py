# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Audit: messages and guides must say what the screen and the program do."""

from __future__ import annotations

import json
import re
from pathlib import Path

from custom_components.hecs.core.bill import rate_lines

ROOT = Path(__file__).parents[2]
HECS = ROOT / "custom_components/hecs"
STRINGS = json.loads((HECS / "translations/en.json").read_text(encoding="utf-8"))
MENU = STRINGS["options"]["step"]["init"]["menu_options"]


def _flat(name: str) -> str:
    """The text of a file with every run of white space made one space."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


def _between(name: str, start: str, end: str) -> str:
    return _flat(name).split(start, 1)[1].split(end, 1)[0]


# ---- entities-11
def test_entities_11_the_kettle_check_names_the_sensor_on_screen() -> None:
    """A guide that says to watch a sensor uses the name the sensor has."""
    assert STRINGS["entity"]["sensor"]["house_power"]["name"] == "House usage now"
    text = _flat("docs/troubleshooting.md")
    assert "watch **House usage now**" in text
    assert "watch **House power**" not in text


# ---- setup-07 and inventory-02
def test_setup_07_menu_names_in_messages_and_guides_exist() -> None:
    """A message or guide that names a settings menu item uses a real one."""
    labels = tuple(MENU.values())
    wrong = []
    for key, issue in STRINGS["issues"].items():
        for after in issue["description"].split("choose Configure, then ")[1:]:
            if not after.startswith(labels):
                wrong.append(f"{key}: {after[:30]}")
    guides = [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]
    for guide in guides:
        text = " ".join(guide.read_text(encoding="utf-8").split())
        named = re.findall(r"\*\*Configure > ([^*]+)\*\*", text)
        named += re.findall(r"\*\*Configure\*\*, then \*\*([^*]+)\*\*", text)
        named += re.findall(r"\*\*Configure\*\*, choose \*\*([^*]+)\*\*", text)
        wrong += [f"{guide.name}: {name}" for name in named if name not in labels]
    assert wrong == []
    # Cars and loads are their own entries, never a part of the settings menu.
    assert "Under **Configure**, open the load" not in _flat("docs/loads.md")
    assert "open the load under **Configure**" not in _flat("docs/loads.md")
    # The flip box is on the page after the battery page, and only for one sensor.
    text = STRINGS["issues"]["battery_sign"]["description"]
    assert MENU["battery"] in text
    assert STRINGS["options"]["step"]["check"]["data"]["battery_flip"] in text
    assert "two battery sensors" in text


# ---- ai-09
def test_ai_09_the_voice_list_names_the_review_note_and_costs() -> None:
    """The privacy page lists the review text a voice answer carries."""
    code = (HECS / "assist.py").read_text(encoding="utf-8")
    assert '"ai_note": review.get("ai_note")' in code
    voice = _between("docs/privacy.md", "**Questions by voice", "**Messages,")
    assert "note and tip" in voice
    night = _between("docs/privacy.md", "| Each night,", "| Each evening,")
    assert "with no planning" in night
    assert "running short" in night


# ---- security-04 and release-02
def test_security_04_the_security_page_says_what_the_ai_gets_and_changes() -> None:
    """The security page does not say the AI answer changes nothing when it can."""
    text = _flat("SECURITY.md")
    assert "only shown and scored" not in text
    for words in ("hour by hour", "calendar", "bill", "only if you turn that on"):
        assert words in text, words
    assert "(docs/privacy.md)" in text


# ---- security-05
def test_security_05_the_voice_list_says_whether_each_car_is_home() -> None:
    """The privacy page says a voice answer tells where each car is."""
    code = (HECS / "assist.py").read_text(encoding="utf-8")
    assert '"at_home": car.state.home' in code
    voice = _between("docs/privacy.md", "**Questions by voice", "**Messages,")
    assert "at home" in voice
    assert "plugged in" in voice


# ---- release-03
def test_release_03_bill_lines_are_named_as_text_the_ai_gets() -> None:
    """No page promises numbers only while a bill line can carry a name."""
    # Made-up lines: a name, and an address with no street word, each by a price.
    bill = (
        "Samantha Sample 28.5 c/kWh peak 07:00 - 22:00\n"
        "Unit 4 Example Towers, 1.10 per day"
    )
    assert rate_lines(bill) == bill
    readme = _between("README.md", "### Privacy", "## What it will not do")
    assert "gets only numbers" not in readme
    assert "bill" in readme
    assert "name or an address" in readme
    privacy = _flat("docs/privacy.md")
    assert "Apart from the calendar, there are no names" not in privacy
    assert "Apart from the calendar and a pasted bill," in privacy
    assert "no street word" in privacy
