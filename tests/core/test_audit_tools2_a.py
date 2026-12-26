# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The privacy check and the release builder, held to what they promise."""

from __future__ import annotations

import os
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import build_release, privacy_check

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
    # The made-up address a settings box offers stays allowed, only in that text.
    box = '"host": "For example 10.0.0.20.",'
    english = "custom_components/hecs/translations/en.json"
    assert list(privacy_check.look(box, english, [])) == []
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


# --- gapdev-03
def test_gapdev_03_a_file_is_searched_or_named(repo, tmp_path: Path) -> None:
    """No file is passed over in silence, now or in an earlier commit."""
    (tmp_path / "ha.log").write_bytes(f"host {HOST}\r\n".encode("utf-16"))
    (tmp_path / "home.db").write_bytes(b"SQLite\0" + HOST.encode())
    (tmp_path / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0")
    save(repo)
    now = list(privacy_check.in_files([]))
    assert f"ha.log:1: {ADDRESS} (192...)" in now
    assert "home.db: not searched, it is not text" in now
    assert not [item for item in now if "icon.png" in item]
    (tmp_path / "ha.log").unlink()
    (tmp_path / "home.db").unlink()
    save(repo)
    past = [item.split(" ", 2)[2] for item in privacy_check.in_history([])]
    assert f"ha.log: {ADDRESS} (192...)" in past
    assert "home.db: not searched, it is not text" in past
    assert not [item for item in past if "icon.png" in item]


# --- gapdev-04
def test_gapdev_04_history_keeps_every_line_and_name(repo, tmp_path: Path) -> None:
    """What was ever committed is searched, also after it is deleted."""
    (tmp_path / "n.md").write_text(f"++ write to {EMAIL}\n", encoding="utf-8")
    (tmp_path / "o.txt").write_text(f"page\x0cbreak {HOST}\n", encoding="utf-8")
    (tmp_path / f"z-{HOST}.txt").write_text("x\n", encoding="utf-8")
    save(repo)
    for name in ("n.md", "o.txt", f"z-{HOST}.txt"):
        (tmp_path / name).unlink()
    save(repo, "Tidy\n\n+++ notes\nring " + "555@" + "phone.net")
    found = [item.split(" ", 2)[2] for item in privacy_check.in_history([])]
    assert "n.md: email address (jan...)" in found
    assert f"o.txt: {ADDRESS} (192...)" in found
    assert f"file name: {ADDRESS} (192...)" in found
    assert "message or author: email address (555...)" in found
    assert privacy_check.main() == 1


# --- release-04
def test_release_04_tags_merges_and_marked_lines_are_read(
    repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything a push publishes is read, and a mark never hides a listed word."""
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    save(repo)
    repo("checkout", "-q", "-b", "side")
    (tmp_path / "b.txt").write_text("b\n", encoding="utf-8")
    save(repo)
    repo("checkout", "-q", "main")
    save(repo)
    repo("merge", "-q", "--no-ff", "--no-commit", "side")
    (tmp_path / "merged.txt").write_text(f"host {HOST}\n", encoding="utf-8")
    save(repo, "Merge side")
    (tmp_path / "merged.txt").unlink()
    save(repo)
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", EMAIL)
    repo("tag", "-a", "v1", "-m", f"built on {HOST}")
    found = [item.split(" ", 2) for item in privacy_check.in_history([])]
    said = [rest for first, _, rest in found if first == "commit"]
    assert f"merged.txt: {ADDRESS} (192...)" in said
    tagged = [rest for first, _, rest in found if first == "tag"]
    assert f"{ADDRESS} (192...)" in tagged
    assert "email address (jan...)" in tagged

    own = [privacy_check.re.compile("Zorblax")]
    mark = "  # privacy" + ": ok"
    assert kinds(f"Zorblax at {HOST}{mark}", own) == ["private word number 1"]
    for six in ("fd12" + ":3456::1", "fe80" + "::1c2d:3e4f"):
        assert kinds(f"host {six}.") == [ADDRESS]
    assert kinds("the range fc00" + "::/7 and ::1 at 12:34:56") == []
    assert kinds("latitude" + ": -12." + "34") == ["map coordinates"]
    assert kinds("flat: 0." + "25") == []


# --- release-05
def test_release_05_the_zip_holds_only_what_git_holds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stray file never ships, and the same source gives the same bytes."""
    real = build_release.ROOT
    for name in (".github/release-licence.md", "hacs.json", "LICENSE", "NOTICE"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_bytes((real / name).read_bytes())
    source = tmp_path / "custom_components" / "hecs"
    source.mkdir(parents=True)
    (source / "manifest.json").write_text('{"version": "1.0.0"}', encoding="utf-8")
    (source / "const.py").write_text("A = 1\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("## 1.0.0\nText\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "name@example.com")
    monkeypatch.setattr(privacy_check, "ROOT", tmp_path)
    for args in (("init", "-q"), ("add", "-A"), ("commit", "-q", "-m", "One")):
        privacy_check.git(*args)
    for name in (".env", "secrets.yaml", "notes.txt"):
        (source / name).write_text("stray\n", encoding="utf-8")
    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    monkeypatch.setattr(build_release, "SOURCE", source)

    assert build_release.main("v1.0.0") == 0
    with ZipFile(tmp_path / "hecs.zip") as archive:
        assert sorted(archive.namelist()) == [
            "LICENSE",
            "NOTICE",
            "const.py",
            "manifest.json",
        ]
        assert archive.read("const.py") == (source / "const.py").read_bytes()
    first = (tmp_path / "hecs.zip").read_bytes()
    os.utime(source / "const.py", (1_600_000_000, 1_600_000_000))
    assert build_release.main("v1.0.0") == 0
    assert (tmp_path / "hecs.zip").read_bytes() == first
