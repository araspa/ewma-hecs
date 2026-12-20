# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The guides must use the names that people see on the screen."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
GUIDES = [*ROOT.glob("*.md"), *(ROOT / "docs").glob("*.md")]
STRINGS = json.loads(
    (ROOT / "custom_components/hecs/translations/en.json").read_text(encoding="utf-8")
)
DOMAINS = "binary_sensor|button|image|number|select|sensor|switch|time"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _known() -> set[str]:
    """Return the end of every entity id HECS can make, without the device name."""
    return {
        f"{domain}.{_slug(entity['name'])}"
        for domain, entities in STRINGS["entity"].items()
        for entity in entities.values()
        if "name" in entity
    }


def test_entity_ids_in_the_guides_exist() -> None:
    known = _known()
    wrong = [
        f"{guide.name}: {domain}.{device}_{name}"
        for guide in GUIDES
        for domain, device, name in re.findall(
            rf"\b({DOMAINS})\.(hecs|my_car)_([a-z0-9_]+)",
            guide.read_text(encoding="utf-8"),
        )
        if f"{domain}.{name}" not in known
    ]
    assert not wrong


def test_links_between_the_guides_work() -> None:
    wrong = []
    for guide in GUIDES:
        text = guide.read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)\s]+)\)|(?:src|srcset)=\"([^\"]+)\"", text):
            link = next(part for part in target if part)
            if "://" in link or link.startswith(("mailto:", "#")):
                continue
            path = link.split("#")[0]
            if not (guide.parent / path).exists():
                wrong.append(f"{guide.name}: {link}")
    assert not wrong


def test_anchors_in_the_guides_work() -> None:
    def anchors(path: Path) -> set[str]:
        heads = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
        return {
            re.sub(r"[^\w\- ]", "", head.lower()).strip().replace(" ", "-")
            for head in heads
        }

    wrong = []
    for guide in GUIDES:
        text = guide.read_text(encoding="utf-8")
        for path, anchor in re.findall(r"\]\(([^)#\s:]*)#([^)\s]+)\)", text):
            target = guide.parent / path if path else guide
            if target.exists() and anchor not in anchors(target):
                wrong.append(f"{guide.name}: {path}#{anchor}")
    assert not wrong
