# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The privacy check and the screen review check keep their own rules."""

from __future__ import annotations

import importlib.util
import re
import shutil
from pathlib import Path
from types import ModuleType

import pytest

from scripts import privacy_check

ROOT = Path(__file__).parent.parent.parent
WORD = "zorblax"  # stands for a word on the owner's private list


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ux_check", ROOT / "dev/ux_check.py")
    if spec is None or spec.loader is None:
        raise ImportError("dev/ux_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ux = _load()


def _address() -> str:
    """A made-up email address, built here so no file holds one."""
    return "@".join(("jan", "mail.test"))


def test_lead_235_a_private_file_name_is_not_repeated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finding in a file never repeats a part of its path that is private."""
    account = " ".join(("At", "my", "house the display was different."))
    files = {
        f"docs/notes-{WORD}.md": f"{account}\n{_address()}\n".encode(),
        f"docs/{WORD}-list.md": f"{_address()}\n".encode(),
        f"{WORD}/blob.dat": b"\0\1\2",
        f"{WORD}/photo.png": b"\x89PNG\0tEXt",
        "docs/plain.txt": f"{_address()}\n".encode(),
    }
    for name, raw in files.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes(raw)
    monkeypatch.setattr(privacy_check, "ROOT", tmp_path)
    monkeypatch.setattr(privacy_check, "git", lambda *args: "\0".join(files))
    found = list(privacy_check.in_files([re.compile(WORD)]))
    # Three findings for the first file, two for the next three, one for the last.
    assert [line for line in found if WORD in line] == []
    assert len(set(found)) == 10  # two hidden names never read as one
    assert any(line.startswith("docs/(hidden)") for line in found)  # folder kept
    # Control: an ordinary path is printed in full.
    assert any(line.startswith("docs/plain.txt:1: email address") for line in found)


def test_lead_235_a_private_path_in_history_is_not_repeated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A finding in a commit never repeats a part of its path that is private."""
    path, other = f"docs/notes-{WORD}.txt", f"{WORD}/blob.dat"
    log = "\n".join(
        (
            "commit " + "c" * 40,
            f"diff --git a/{path} b/{path}",
            f"+++ b/{path}",
            "@@ -0,0 +1 @@",
            f"+{_address()}",
            f"diff --git a/{other} b/{other}",
            f"Binary files /dev/null and b/{other} differ",
            "diff --git a/docs/plain.txt b/docs/plain.txt",
            "+++ b/docs/plain.txt",
            "@@ -0,0 +1 @@",
            f"+{_address()}",
        )
    )
    monkeypatch.setattr(
        privacy_check, "git", lambda *args: "" if "for-each-ref" in args else log
    )
    monkeypatch.setattr(
        privacy_check, "git_bytes", lambda *args, **kw: b"0 blob 3\n\0\1\2\n"
    )
    found = list(privacy_check.in_history([re.compile(WORD)]))
    assert [line for line in found if WORD in line] == []
    start = "commit " + "c" * 40
    assert f"{start} docs/(hidden): email address (jan...)" in found
    assert f"{start} (hidden)/blob.dat: not searched, it is not text" in found
    # Control: an ordinary path is printed in full.
    assert f"{start} docs/plain.txt: email address (jan...)" in found


def test_lead_236_every_message_the_phone_can_get_is_listed(tmp_path: Path) -> None:
    """A message push.py words is listed for review as soon as HECS can send it."""
    alerts = set(ux.discover(ROOT)["alert"])
    # Control: the messages alerts.py sends were always listed.
    assert {"alert:sun_lost", "alert:stale", "alert:night"} <= alerts
    # Read by hand from care.py, guard.py and insight.py, then push.py's own two.
    sent = {"car_ready", "charger_no_power", "car_limit_back", "car_limit_failed"}
    sent |= {"hot_water", "pool", "stepped_aside", "self_test", "storm_watch"}
    sent |= {"storm_seen", "source_silent", "negative_price", "replay"}
    sent |= {"advice", "test"}
    assert {f"alert:{key}" for key in sent} - alerts == set()
    # Words that nothing sends cannot be met, until a module sends them. HECS words
    # no such message now, so two are made up in a copy.
    made_up = {"alert:made_up_first", "alert:made_up_second"}
    copy = tmp_path / "custom_components/hecs"
    shutil.copytree(ROOT / "custom_components/hecs", copy)
    with (copy / "const.py").open("a", encoding="utf-8") as const:
        const.write('PUSH_MADE_UP: Final = "made_up_first"\n')
    words = (copy / "push.py").read_text(encoding="utf-8")
    table = "MESSAGES: dict[str, Kind] = {\n"
    assert table in words
    added = '    PUSH_MADE_UP: None,\n    "made_up_second": None,\n'
    (copy / "push.py").write_text(words.replace(table, table + added), "utf-8")
    assert not made_up & set(ux.discover(tmp_path)["alert"])
    (copy / "later.py").write_text(
        "def warn(push):\n"
        "    push.news(PUSH_MADE_UP)\n"
        '    push.tell("made_up_second")\n',
        encoding="utf-8",
    )
    assert made_up <= set(ux.discover(tmp_path)["alert"])


# Each name is a test that pytest can collect but does not run, or may not.
SKIPPED = """\
import unittest

import pytest
from pytest import mark

later = pytest.mark.skip(reason="not yet")


@pytest.mark.skip
def test_skip():
    pass


@pytest.mark.skipif(True, reason="never here")
async def test_skipif():
    pass


@mark.xfail(run=False)
def test_xfail():
    pass


@later
def test_alias():
    pass


@unittest.skip("not yet")
def test_unittest():
    pass


def test_gives_up():
    pytest.skip("not yet")


@pytest.mark.skip
class TestWholeClass:
    def test_in_skipped_class(self):
        pass


class TestMarked:
    pytestmark = [pytest.mark.skip]

    def test_in_marked_class(self):
        pass


@pytest.mark.parametrize("n", [1, pytest.param(2, marks=pytest.mark.skip)])
def test_one_case_skipped(n):
    pass


@pytest.mark.usefixtures("tmp_path")
def test_runs(reader=None):
    reader.skip(1)
"""


def test_lead_237_a_skipped_test_is_no_proof(tmp_path: Path) -> None:
    """Only a test that runs counts as evidence in the screen review."""
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_a.py").write_text(SKIPPED, encoding="utf-8")
    body = "def test_it():\n    pass\n"
    for name, head in (
        ("test_one.py", "pytestmark = pytest.mark.skip\n"),
        ("test_many.py", "pytestmark = [pytest.mark.asyncio, pytest.mark.skip]\n"),
        ("test_module.py", 'pytest.skip("off", allow_module_level=True)\n'),
        ("test_fine.py", "pytestmark = pytest.mark.asyncio\n"),
    ):
        (tests / name).write_text(f"import pytest\n{head}\n{body}", encoding="utf-8")
    refused = [
        f"tests/test_a.py::{name}"
        for name in (
            "test_skip",
            "test_skipif",
            "test_xfail",
            "test_alias",
            "test_unittest",
            "test_gives_up",
            "test_in_skipped_class",
            "test_in_marked_class",
        )
    ]
    refused += [f"tests/{n}.py::test_it" for n in ("test_one", "test_many")]
    refused += ["tests/test_module.py::test_it"]
    assert [r for r in refused if ux._evidence_exists(tmp_path, r)] == []
    # Control: tests that run still count.
    real = [
        "tests/test_a.py::test_runs",
        "tests/test_a.py::test_one_case_skipped",
        "tests/test_fine.py::test_it",
    ]
    assert [r for r in real if not ux._evidence_exists(tmp_path, r)] == []
