# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What people read follows the Unslop copy rules that apply to HECS.

The rules come from unslop by Damir Sokolovsky (https://github.com/heydamir/unslop),
CC BY 4.0. Home Assistant draws the cards, so only the words and icons are ours.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO = Path(__file__).parents[2]
HECS = REPO / "custom_components" / "hecs"
DOCS = [*sorted((REPO / "docs").rglob("*.md")), REPO / "README.md"]
EMOJI = re.compile("[\U0001f300-\U0001faff☀-➿⬜⭐]")
HYPE = re.compile(
    r"\b(supercharge|seamless|unlock|magic|revolutioni[sz]e|game.?changing)\b", re.I
)


def _words(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [w for value in node.values() for w in _words(value)]
    return [node] if isinstance(node, str) else []


def _names(node: Any, path: str = "") -> list[tuple[str, str]]:
    if isinstance(node, dict):
        return [p for k, v in node.items() for p in _names(v, f"{path}/{k}")]
    return [(path, node)] if isinstance(node, str) else []


STRINGS = json.loads((HECS / "translations" / "en.json").read_text(encoding="utf-8"))


def test_no_emoji_as_icons() -> None:
    """Status is said in words or with Home Assistant's own icons, never emoji."""
    sources = [p.read_text(encoding="utf-8") for p in HECS.glob("*.py")]
    for text in [*sources, *_words(STRINGS)]:
        assert not EMOJI.search(text), EMOJI.findall(text)


def test_plain_words() -> None:
    """No exclamation marks and no hype words in anything shown."""
    for text in _words(STRINGS):
        assert "!" not in text, text
        assert not HYPE.search(text), text


def test_docs_read_plainly() -> None:
    """The guides follow the same rules: no emoji, no exclamation marks, no hype."""
    for doc in DOCS:
        for n, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            prose = re.sub(r"!\[|<!--|!=", "", line)
            assert not EMOJI.search(line), (doc.name, n, line)
            assert "!" not in prose, (doc.name, n, line)
            assert not HYPE.search(line), (doc.name, n, line)


def test_short_labels_have_no_full_stop() -> None:
    """Names, titles, menu items and choices end without a period."""
    for path, text in _names(STRINGS):
        last = path.rsplit("/", 2)
        short = last[-1] in {"name", "title"} or "menu_options" in path
        short = short or (len(last) > 1 and last[-2] in {"state", "options"})
        if short and "data_description" not in path:
            assert not text.endswith("."), (path, text)
