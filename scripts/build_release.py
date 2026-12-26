# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks tag, manifest, changelog and price dates, then builds hecs.zip."""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
import types
import zipfile
from datetime import date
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


def stale_prices(today: date) -> list[str]:
    """Plan templates whose prices must be read again from the company's pages."""
    if not (SOURCE / "plans.py").is_file():
        return []
    # The templates alone: importing the integration would need Home Assistant.
    alone = types.ModuleType("hecs_templates")
    alone.__path__ = [str(SOURCE)]
    sys.modules[alone.__name__] = alone
    try:
        templates = importlib.import_module("hecs_templates.plans").TEMPLATES
    finally:
        for name in [n for n in sys.modules if n.split(".")[0] == alone.__name__]:
            del sys.modules[name]
    found = []
    for key, plan in templates.items():
        if not plan.checked:
            continue
        if not (plan.checked_on and plan.valid_to and plan.price_pages):
            found.append(f"{key}: the prices lack a day read, a last day or a page")
        elif today > plan.valid_to:
            found.append(f"{key}: the prices were due to change after {plan.valid_to}")
    return found


def packed() -> list[Path]:
    """The integration's files. In a checkout, only the ones Git holds."""
    every = sorted(
        path
        for path in SOURCE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    if not (SOURCE.parent.parent / ".git").exists():
        print("Not a Git checkout: packing every file in the integration folder")
        return every
    listed = subprocess.run(
        ["git", "-C", str(SOURCE), "ls-files", "-z"], capture_output=True, check=True
    )
    held = {SOURCE / name for name in listed.stdout.decode().split("\0") if name}
    return [path for path in every if path in held]


def add(archive: zipfile.ZipFile, path: Path, name: str) -> None:
    """One file, with a fixed date so that the same source gives the same bytes."""
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = 0o100644 << 16
    archive.writestr(info, path.read_bytes())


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
    stale = stale_prices(date.today())
    if stale:
        print("Read these prices again, then update their stamp in plans.py:")
        print("\n".join(stale))
        return 1
    footer = (ROOT / ".github/release-licence.md").read_text(encoding="utf-8").strip()
    if not text.endswith(footer):
        text = f"{text}\n\n{footer}"
    (ROOT / "release-notes.md").write_text(text + "\n", encoding="utf-8")
    target = ROOT / json.loads((ROOT / "hacs.json").read_text())["filename"]
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in packed():
            # HACS unpacks this straight into custom_components/hecs.
            add(archive, path, path.relative_to(SOURCE).as_posix())
        # The licence and its notice travel with every copy.
        for name in ("LICENSE", "NOTICE"):
            add(archive, ROOT / name, name)
    print(f"Built {target.name} for {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
