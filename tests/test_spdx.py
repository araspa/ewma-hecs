# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Every Python file carries the licence line, and the licence files ship."""

from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINE = "# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0"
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
    assert "Required Notice:" in notice
    assert "github.com/araspa/ewma-hecs" in notice
