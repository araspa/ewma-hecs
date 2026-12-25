# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Every Python file carries the licence line, and the licence files ship."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import build_release

ROOT = Path(__file__).resolve().parents[1]
LINE = "# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0"
REPOSITORY = "https://github.com/araspa/ewma-hecs"
REQUIRED = f"Required Notice: Copyright (c) 2026 the HECS author ({REPOSITORY})"
FOLDERS = ("custom_components", "scripts", "dev", "tests")
LICENSE_SHA256 = "c0ea4a896d2c8c394b29f9427589996db826cd501c512279ff0ed3ef48fabbe5"


def _python_files() -> list[Path]:
    return [
        path
        for folder in FOLDERS
        for path in sorted((ROOT / folder).rglob("*.py"))
        if "__pycache__" not in path.parts
    ]


def test_every_python_file_has_the_licence_line() -> None:
    """The line sits in the first two lines, after a shebang if there is one."""
    missing = [
        str(path.relative_to(ROOT))
        for path in _python_files()
        if LINE not in path.read_text(encoding="utf-8").splitlines()[:2]
    ]
    assert not missing, missing


def test_the_licence_is_the_published_text() -> None:
    """LICENSE is the PolyForm Noncommercial 1.0.0 text, byte for byte."""
    text = (ROOT / "LICENSE").read_bytes()
    assert hashlib.sha256(text).hexdigest() == LICENSE_SHA256


def test_the_notice_names_the_project() -> None:
    """NOTICE carries the Required Notice line the licence asks for."""
    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert notice.splitlines()[0] == REQUIRED


def test_ai_policy_matches_the_public_notices() -> None:
    policy = json.loads((ROOT / "AI_POLICY.json").read_text(encoding="utf-8"))
    assert policy["repository"] == REPOSITORY
    assert policy["policy"] == f"{REPOSITORY}/blob/main/AI_POLICY.md"
    offer = policy["license_offer"]
    assert offer["spdx_id"] == LINE.rsplit(maxsplit=1)[-1]
    assert offer["from_version"] == "1.0.0"
    assert offer["url"] in (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert offer["sole_current_public_license"] is True
    assert policy["author_request"]["binding_license_term"] is False
    for name in ("README.md", "NOTICE", "AI_POLICY.md", ".github/release-licence.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "v1.0.0" in text
        assert "only public licence" in text
        assert "permitted by law" in text
    for name in ("README.md", "NOTICE", "AGENTS.md", ".github/copilot-instructions.md"):
        assert "AI_POLICY.md" in (ROOT / name).read_text(encoding="utf-8")


def test_release_includes_licence_attribution_and_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(build_release, "ROOT", tmp_path)
    # Overdue prices stop a release, not this test: that refusal has its own tests.
    monkeypatch.setattr(build_release, "stale_prices", lambda today: [])
    footer = Path(".github/release-licence.md")
    (tmp_path / footer.parent).mkdir()
    for path in (footer, Path("hacs.json"), Path("LICENSE"), Path("NOTICE")):
        (tmp_path / path).write_bytes((ROOT / path).read_bytes())
    manifest = build_release.SOURCE / "manifest.json"
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    changelog = tmp_path / "CHANGELOG.md"
    output = tmp_path / "release-notes.md"
    # A nearby version and the policy alone cannot stand in for release notes.
    changelog.write_text(f"## {version}0\nOther changes\n", encoding="utf-8")
    assert build_release.main(f"v{version}") == 1
    assert not output.exists()
    changelog.write_bytes((ROOT / "CHANGELOG.md").read_bytes())
    assert build_release.main(f"v{version}") == 0
    notes = output.read_text(encoding="utf-8")
    assert notes.startswith(build_release.notes(version))
    assert notes.count("### Licence and AI use") == 1
    assert f"{REPOSITORY}/blob/main/AI_POLICY.md" in notes
    assert f"{REPOSITORY}/blob/main/NOTICE" in notes
    filename = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))["filename"]
    with ZipFile(tmp_path / filename) as archive:
        for asset in ("overview.js", "power-flow.js", "home.js", "navigation.js"):
            assert archive.read(asset) == (build_release.SOURCE / asset).read_bytes()
        for name in ("LICENSE", "NOTICE"):
            assert archive.read(name) == (ROOT / name).read_bytes()
        assert f"# {REQUIRED}" in archive.read("__init__.py").decode().splitlines()
    changelog.write_text(f"## {version}\n{notes}", encoding="utf-8")
    assert build_release.main(f"v{version}") == 0
    assert output.read_text(encoding="utf-8") == notes
