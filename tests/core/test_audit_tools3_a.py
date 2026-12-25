# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The privacy check reads all a push publishes, and a release reads price dates."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from scripts import build_release, privacy_check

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


# --- lead-225
def test_lead_225_branch_and_tag_names_are_read(repo, tmp_path: Path) -> None:
    """A push publishes the names of branches and tags, so they are searched."""
    save(repo)
    own = [re.compile("zorblax", re.I)]
    # Control: ordinary names are fine.
    repo("branch", "fix/solar")
    repo("tag", "v1")
    assert list(privacy_check.in_history(own)) == []

    repo("branch", "zorblax-house")
    repo("tag", "Zorblax-v2")
    repo("tag", "-a", "zorblax-v3", "-m", f"built on {HOST}")
    repo("branch", f"box-{HOST}")
    found = list(privacy_check.in_history(own))

    word = "private word number 1"
    branches = [item for item in found if item.startswith("branch name ")]
    assert sorted(item.split(": ", 1)[1] for item in branches) == [
        f"{ADDRESS} (192...)",
        word,
    ]
    tags = [item for item in found if item.startswith("tag name ")]
    assert [item.split(": ", 1)[1] for item in tags] == [word, word]
    # The log of a public project is public: a finding never repeats the name.
    assert not [item for item in found if "zorblax" in item.lower() or HOST in item]
    assert [item for item in found if item.endswith(f"{ADDRESS} (192...)")]


# --- tariffs-i4
def release_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old: str, new: str):
    """Build a release of a copy of the plan templates with one stamp changed."""
    real = build_release.ROOT
    for name in (".github/release-licence.md", "hacs.json", "LICENSE", "NOTICE"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes((real / name).read_bytes())
    source = tmp_path / "custom_components" / "hecs"
    source.mkdir(parents=True)
    (source / "manifest.json").write_text('{"version": "1.0.0"}', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("## 1.0.0\nText\n", encoding="utf-8")
    (source / "const.py").write_bytes((build_release.SOURCE / "const.py").read_bytes())
    plans = (build_release.SOURCE / "plans.py").read_text(encoding="utf-8")
    # The last day of the shipped prices is moved far ahead, so that this test does
    # not age with them.
    plans, moved = re.subn(
        r"(_SYNERGY_VALID_TO = )date\(\d+, \d+, \d+\)", r"\1date(2999, 6, 30)", plans
    )
    assert moved == 1
    assert old in plans
    (source / "plans.py").write_text(plans.replace(old, new), encoding="utf-8")
    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    monkeypatch.setattr(build_release, "SOURCE", source)
    return build_release.main("v1.0.0")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("date(2999, 6, 30)", "date(2020, 6, 30)"),
        ("price_pages=_SYNERGY_PAGES,", "price_pages=(),"),
        ("checked_on=_SYNERGY_CHECKED,", "checked_on=None,"),
    ],
    ids=["past-its-last-day", "no-source-page", "no-day-read"],
)
def test_tariffs_i4_no_release_with_prices_to_read_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    old: str,
    new: str,
) -> None:
    """A release is refused while a priced template is overdue or has no source."""
    assert release_with(tmp_path, monkeypatch, old, new) == 1
    assert not (tmp_path / "hecs.zip").exists()
    assert "synergy_a1" in capsys.readouterr().out


def test_tariffs_i4_current_prices_are_released(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Control: stamped prices that are still current do not hold up a release."""
    assert release_with(tmp_path, monkeypatch, "PERTH", "PERTH") == 0
    assert (tmp_path / "hecs.zip").exists()
