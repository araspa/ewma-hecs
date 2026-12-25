# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The privacy check and the release builder, held to what they promise."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts import privacy_check

# Every private-looking string is put together here, so that none stands in the file.
HOST = ".".join(("192", "168", "44", "7"))
EMAIL = "jane.doe" + "@" + "mailhost.com"
ADDRESS = "private network address"


def kinds(line: str, own: list | None = None) -> list[str]:
    """What the check says about one line, without the masked text."""
    found = privacy_check.look(line, "notes.md", own or [])
    return [what.split(" (")[0] for what in found]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A throwaway project that the check reads instead of this one."""
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "name@example.com")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(privacy_check, "ROOT", tmp_path)
    privacy_check.git("init", "-q", "-b", "main")
    return privacy_check.git


def save(repo, message: str = "Change") -> None:
    """Commit everything in the throwaway project."""
    repo("add", "-A")
    repo("commit", "-q", "--allow-empty", "-m", message)


# --- gapdev-12
def test_gapdev_12_a_full_stop_or_a_label_does_not_hide_a_detail() -> None:
    """A private address or a place is reported wherever it stands in a line."""
    pair = ", ".join(("-12." + "3456", "123." + "4567"))
    mac = ":".join(("a4", "5e", "60", "c1", "0f", "22"))
    assert kinds(f"The box is at {HOST}.") == [ADDRESS]
    assert kinds(f"address {HOST}/24") == [ADDRESS]
    assert kinds(f"Home is at {pair}.") == ["map coordinates"]
    assert kinds(f"MAC:{mac}") == ["hardware address"]
    assert kinds(f"{mac}: seen") == ["hardware address"]
    # Controls: a whole range, a longer number and a longer key are not a home.
    network = ".".join(("192", "168", "0", "0"))
    assert kinds(f"The range {network}/16 is private.") == []
    assert kinds(f"version {HOST}.5") == []
    assert kinds("key " + ":".join(["aa"] * 8)) == []
    # The made-up address a settings box offers stays allowed, only in those words.
    assert kinds("For example 10.0.0.20.") == []
    assert kinds("The box is at 10.0.0.20.") == [ADDRESS]
    assert kinds(f"For example {HOST}.") == [ADDRESS]


# --- gapdev-01
def test_gapdev_01_capitals_do_not_decide_what_is_private() -> None:
    """A car number and an email address are reported however they are written."""
    vin = "abcdefgh" + "123456789"
    assert kinds(f"sensor.{vin}_battery") == ["VIN"]
    assert kinds(EMAIL.upper()) == ["email address"]
    assert kinds(f"car {vin.upper()}") == ["VIN"]
    assert kinds(EMAIL) == ["email address"]


# --- gapdev-02
def test_gapdev_02_the_first_word_of_a_marked_list_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A word list saved with a byte order mark loses none of its words."""
    listed = tmp_path / "words.txt"
    listed.write_bytes(b"\xef\xbb\xbfZorblax\r\nQuimby\r\n")
    monkeypatch.setenv("HECS_PRIVATE_WORDS", str(listed))
    own = privacy_check.words()
    assert kinds("Zorblax lives here", own) == ["private word number 1"]
    assert kinds("Quimby too", own) == ["private word number 2"]
