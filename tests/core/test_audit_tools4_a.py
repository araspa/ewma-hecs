# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The privacy check and the screen review check keep their own rules."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from scripts import privacy_check

ROOT = Path(__file__).parent.parent.parent
WORD = "zorblax"  # stands for a word on the owner's private list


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
