# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The screen review check counts real tests, and it sees every part."""

from __future__ import annotations

import importlib.util
import json
import shutil
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parent.parent.parent


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ux_check", ROOT / "dev/ux_check.py")
    if spec is None or spec.loader is None:
        raise ImportError("dev/ux_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ux = _load()

# What pytest never runs, though the text "def name(" is in the file.
NOT_A_TEST = """\
# def test_gone():
#     pass

NOTE = "def test_quoted():"


def helper():
    def test_inside():
        pass


class Box:
    def test_in_a_plain_class(self):
        pass


def test_real():
    pass


async def test_waits():
    pass


class TestGroup:
    def test_method(self):
        pass
"""


def test_gapdev_05_only_a_test_that_exists_counts_as_proof(tmp_path: Path) -> None:
    """Evidence written as path::name counts only for a test that pytest collects."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text(NOT_A_TEST, encoding="utf-8")
    (tmp_path / "tests/common.py").write_text("def test_it():\n    pass\n", "utf-8")
    (tmp_path / "custom_components").mkdir()
    (tmp_path / "custom_components/link.py").write_text(
        "def test_the_link():\n    pass\n", "utf-8"
    )
    refused = [
        "tests/test_a.py::test_gone",  # commented out
        "tests/test_a.py::test_quoted",  # words in a string
        "tests/test_a.py::helper",  # not named as a test
        "tests/test_a.py::test_inside",  # inside another function
        "tests/test_a.py::test_in_a_plain_class",
        "tests/common.py::test_it",  # pytest does not collect this file
        "custom_components/link.py::test_the_link",  # product code
    ]
    assert [r for r in refused if ux._evidence_exists(tmp_path, r)] == []
    # Control: real tests still count.
    real = ["test_real", "test_waits", "test_method"]
    assert all(ux._evidence_exists(tmp_path, f"tests/test_a.py::{n}") for n in real)


def test_gapdev_06_every_alert_is_listed_for_review() -> None:
    """A message is found however its key is written, so it cannot skip review."""
    alerts = set(ux.discover(ROOT)["alert"])
    # Control: keys written out in the call were always found.
    assert {"alert:morning", "alert:plug", "alert:full"} <= alerts
    # The key is in a local name (spare sun), or sent past _say (the phone alerts).
    hidden = {"sun", "sun_lost", "always_on", "cheap_start", "cheap_end"}
    hidden |= {"stale", "problem_inverter"}
    assert {f"alert:{key}" for key in hidden} - alerts == set()


def _tree(tmp_path: Path, alerts: str) -> list[str]:
    """A copy of what the check reads, with alerts.py replaced."""
    shutil.copytree(
        ROOT / "custom_components/hecs", tmp_path / "custom_components/hecs"
    )
    (tmp_path / "custom_components/hecs/alerts.py").write_text(alerts, "utf-8")
    index = tmp_path / "coverage.json"
    index.write_text('{"items": []}', encoding="utf-8")
    gaps, _ = ux.check(tmp_path, index)
    return [g for g in gaps if g.startswith("cannot discover")]


def test_gapdev_06_a_message_the_finder_cannot_name_is_a_gap(tmp_path: Path) -> None:
    """A send whose key the finder cannot read is reported, never skipped."""
    alerts = (
        "class Alerts:\n"
        "    def morning(self, now):\n"
        '        self._say(now, "morning", "Hello.", None)\n\n'
        "    def other(self, now, key):\n"
        '        self._say(now, key, "Hello.", None)\n'
    )
    assert _tree(tmp_path, alerts) == [
        "cannot discover surfaces: alerts.py line 6: cannot name the message"
    ]


def test_cards_06_the_review_index_lists_every_part_of_the_product() -> None:
    """The index names every part, and each open one says why it is open."""
    index = ROOT / "docs/ux-review/coverage.json"
    rows = json.loads(index.read_text(encoding="utf-8"))["items"]
    gaps, counts = ux.check(ROOT, index)
    # Control: the check reads this index and counts its parts.
    assert counts["verified"] > 250
    explained = {f"{r['id']}: unverified" for r in rows if r["notes"].strip()}
    # The browser run is recorded apart, and goes stale when overview.js changes.
    left = [
        g
        for g in gaps
        if g not in explained and "render evidence" not in g and "browser" not in g
    ]
    assert left == []
