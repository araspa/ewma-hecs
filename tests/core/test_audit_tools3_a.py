# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The privacy check reads all a push publishes, and a release reads price dates."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from scripts import privacy_check

# Every private-looking string is put together here, so that none stands in the file.
EXAMPLE = ".".join(("10", "0", "0", "20"))
HOST = ".".join(("192", "168", "44", "7"))
ADDRESS = "private network address"
EN_JSON = "custom_components/hecs/translations/en.json"


def said(line: str, name: str) -> list[str]:
    """What the check says about one line of one file, without the masked text."""
    return [what.split(" (")[0] for what in privacy_check.look(line, name, [])]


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


# --- lead-219
def test_lead_219_the_example_address_is_allowed_only_in_its_own_text() -> None:
    """Only the settings box of the English texts may offer the made-up address."""
    offered = f'          "host": "For example {EXAMPLE}.",'
    # Control: the text as it ships.
    assert said(offered, EN_JSON) == []

    # The same words anywhere else are a real line about a network.
    told = f"For example {EXAMPLE} is my inverter."
    for name in ("docs/setup.md", "notes.md", "message or author", ""):
        assert said(told, name) == [ADDRESS], name
        assert said(offered, name) == [ADDRESS], name
    # In the file of the settings box, another text is not the example either.
    assert said(told, EN_JSON) == [ADDRESS]


# --- lead-224
def test_lead_224_picture_metadata_is_found_in_the_history(
    repo, tmp_path: Path
) -> None:
    """A picture that once carried hidden metadata is still pushed with it."""
    plain = b"\x89PNG\r\n\x1a\n\0\0\0"
    (tmp_path / "shot.png").write_bytes(plain + b"tEXtAuthor\0someone")
    (tmp_path / "icon.png").write_bytes(plain)
    save(repo)
    hidden = "shot.png: the image carries hidden metadata"
    # Control: while the picture is there, the file search names it.
    assert hidden in list(privacy_check.in_files([]))

    (tmp_path / "shot.png").write_bytes(plain + b"clean")
    save(repo)
    assert list(privacy_check.in_files([])) == []
    past = [item.split(" ", 2)[2] for item in privacy_check.in_history([])]
    assert past == [hidden]
