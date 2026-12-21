# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks that a tag, the manifest and the changelog agree, then builds hecs.zip."""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent.parent
SOURCE = ROOT / "custom_components" / "hecs"


def notes(version: str) -> str:
    """The changelog section for one version."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(
        rf"^## \[?{re.escape(version)}\]?(?=[ \t\n])[^\n]*\n(.*?)(?=^## |\Z)",
        text,
        re.M | re.S,
    )
    return match.group(1).strip() if match else ""


def main(tag: str) -> int:
    """Build the release files. Returns the exit code."""
    version = json.loads((SOURCE / "manifest.json").read_text(encoding="utf-8"))[
        "version"
    ]
    if tag != f"v{version}":
        print(f"The tag is {tag} but manifest.json says {version}")
        return 1
    text = notes(version)
    if not text:
        print(f"CHANGELOG.md has no section for {version}")
        return 1
    footer = (ROOT / ".github/release-licence.md").read_text(encoding="utf-8").strip()
    if not text.endswith(footer):
        text = f"{text}\n\n{footer}"
    (ROOT / "release-notes.md").write_text(text + "\n", encoding="utf-8")
    target = ROOT / json.loads((ROOT / "hacs.json").read_text())["filename"]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(SOURCE.rglob("*")):
            # HACS unpacks this straight into custom_components/hecs.
            if path.is_file() and "__pycache__" not in path.parts:
                archive.write(path, path.relative_to(SOURCE).as_posix())
        # The licence and its notice travel with every copy.
        for name in ("LICENSE", "NOTICE"):
            archive.write(ROOT / name, name)
    print(f"Built {target.name} for {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
