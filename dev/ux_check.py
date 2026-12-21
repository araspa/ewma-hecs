# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Check that the UX review covers every part of HECS a person can meet.

It finds every screen, message, entity, action, dashboard part, voice answer, alert
and docs page in the code, then compares them with docs/ux-review/coverage.json.

    python dev/ux_check.py              # check, and exit 1 on any gap
    python dev/ux_check.py --add-missing  # add newly found parts as "pending"

A gap is any of these: a kind of part that finds nothing (the finder is broken), a
part in the code that the index does not list, an index entry the code no longer
has, an id listed twice, an unknown status, a "verified" entry without evidence or
with evidence that does not exist, a "verified" entry whose only evidence is a guide
(it needs a test or a screenshot), and any entry that is not yet "verified".
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

STATUSES = ("pending", "in progress", "unverified", "failed", "blocked", "verified")


def _strings(root: Path) -> dict[str, Any]:
    path = root / "custom_components/hecs/translations/en.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _source(root: Path, name: str) -> str:
    return (root / "custom_components/hecs" / name).read_text(encoding="utf-8")


def discover(root: Path) -> dict[str, dict[str, str]]:
    """Every part a person can meet, by kind, then id to where it was found."""
    s = _strings(root)
    found: dict[str, dict[str, str]] = {}

    def add(kind: str, item_id: str, where: str) -> None:
        found.setdefault(kind, {})[item_id] = where

    en = "translations/en.json"
    for step in s["config"]["step"]:
        add("screen", f"wizard:{step}", f"{en} config.step.{step}")
    for step in sorted(set(s["options"]["step"]) - set(s["config"]["step"])):
        add("screen", f"options:{step}", f"{en} options.step.{step}")
    for kind, sub in s["config_subentries"].items():
        for step in sub["step"]:
            add("screen", f"sub:{kind}:{step}", f"{en} config_subentries.{kind}")
    for block in [s["config"], s["options"], *s["config_subentries"].values()]:
        for key in block.get("error", {}):
            add("message", f"error:{key}", f"{en} error.{key}")
        for key in block.get("abort", {}):
            add("message", f"abort:{key}", f"{en} abort.{key}")
    for key in s["issues"]:
        add("repair", f"issue:{key}", f"{en} issues.{key}")
    for platform, entities in s["entity"].items():
        for key in entities:
            add("entity", f"entity:{platform}.{key}", f"{en} entity.{platform}")

    services = _source(root, "services.yaml")
    for name in re.findall(r"^([a-z_]+):", services, re.MULTILINE):
        add("action", f"action:{name}", "services.yaml")

    dash = _source(root, "dashboard.py")
    for title in re.findall(r'tiles\(\s*"([^"]+)"', dash):
        add("dashboard", f"dash:{_slug(title)}", "dashboard.py build()")
    for title in re.findall(r'report\(\s*"([^"]+)"', dash):
        add("dashboard", f"dash:{_slug(title)}", "dashboard.py build()")
    for title in re.findall(
        r'tiles\(\s*"[^"]+" if hub.watch_only else "([^"]+)"', dash
    ):
        add("dashboard", f"dash:{_slug(title)}", "dashboard.py build()")
    if '"heading": "Plan"' in dash:
        add("dashboard", "dash:plan", "dashboard.py build()")
    for name, marker in (
        ("car", "tiles(car.name"),
        ("load", "tiles(load.name"),
        ("appliance", "tiles(name,"),
    ):
        if marker in dash:
            add("dashboard", f"dash:{name}", "dashboard.py build()")
    card = dash.split("def control_card", 1)[1].split("\ndef build", 1)[0]
    for title in re.findall(r'entities\(\s*"([^"]+)"', card):
        add("card", f"card:{_slug(title)}", "dashboard.py control_card()")
    for title in re.findall(r'"title": "([^"]+)"', card):
        add("card", f"card:{_slug(title)}", "dashboard.py control_card()")
    for title in re.findall(
        r'entities\(\s*"[^"]+" if hub.watch_only else "([^"]+)"', card
    ):
        add("card", f"card:{_slug(title)}", "dashboard.py control_card()")
    if '"type": "markdown"' in card:
        add("card", "card:summary", "dashboard.py control_card()")
    for name, marker in (("car", "entities(car.name"), ("load", "entities(load.name")):
        if marker in card:
            add("card", f"card:{name}", "dashboard.py control_card()")

    assist = _source(root, "assist.py").split("ANSWERS", 1)[1]
    for key in re.findall(r'^    "([a-z_]+)": \(', assist, re.MULTILINE):
        add("voice", f"voice:{key}", "assist.py ANSWERS")

    alerts = _source(root, "alerts.py")
    for key in re.findall(r'_say\(\s*(?:now|dt_util\.now\(\)),\s*f?"([a-z_]+)', alerts):
        add("alert", f"alert:{key.strip('_')}", "alerts.py")
    # Keys kept in const.py, such as PUSH_REPORT = "night", count the same.
    const = dict(
        re.findall(
            r'^(PUSH_[A-Z_]+): Final = "([a-z_]+)"', _source(root, "const.py"), re.M
        )
    )
    for name in re.findall(
        r'_say\(\s*(?:now|dt_util\.now\(\)),\s*f?"?\{?(PUSH_[A-Z_]+)', alerts
    ):
        if name in const:
            add("alert", f"alert:{const[name]}", "alerts.py")

    for page in sorted((root / "docs").glob("*.md")):
        add("doc", f"doc:{page.stem}", f"docs/{page.name}")
    add("doc", "doc:readme", "README.md")
    return found


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")


PICTURES = (".png", ".jpg")


def _anchor(heading: str) -> str:
    """The #part GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _evidence_exists(root: Path, ref: str) -> bool:
    """A file in the repo, a heading in a guide, or a test that exists."""
    if "::" in ref:
        path, _, test = ref.partition("::")
        file = root / path
        return file.is_file() and f"def {test}(" in file.read_text(encoding="utf-8")
    path, _, part = ref.partition("#")
    file = root / path
    if not file.is_file():
        return False
    if not part:
        return True
    headings = re.findall(r"^#+ (.+)$", file.read_text(encoding="utf-8"), re.M)
    return part in {_anchor(h) for h in headings}


def _is_proof(ref: str) -> bool:
    """A test that runs, or a screenshot someone looked at. A guide alone is not."""
    return "::" in ref or ref.split("#", 1)[0].endswith(PICTURES)


def check(root: Path, index_path: Path) -> tuple[list[str], dict[str, int]]:
    """Every gap in words, and the count of entries by status."""
    gaps: list[str] = []
    found = discover(root)
    kinds = ("screen", "message", "repair", "entity", "action", "dashboard")
    kinds += ("card", "voice", "alert", "doc")
    gaps += [
        f"finder found no {k}: the finder is broken" for k in kinds if not found.get(k)
    ]
    every = {i: k for k, items in found.items() for i in items}
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        return [f"cannot read {index_path}: {err}"], {}
    entries = index.get("items", [])
    if not entries:
        gaps.append("the index lists nothing")
    seen: set[str] = set()
    counts = dict.fromkeys(STATUSES, 0)
    for entry in entries:
        item_id = entry.get("id", "")
        if item_id in seen:
            gaps.append(f"{item_id}: listed twice")
        seen.add(item_id)
        status = entry.get("status")
        if status not in STATUSES:
            gaps.append(f"{item_id}: unknown status {status!r}")
            continue
        counts[status] += 1
        if item_id not in every:
            gaps.append(f"{item_id}: in the index, but the code no longer has it")
        evidence = entry.get("evidence") or []
        if status == "verified":
            if not evidence:
                gaps.append(f"{item_id}: verified without evidence")
            elif not any(_is_proof(ref) for ref in evidence):
                gaps.append(f"{item_id}: verified with no test or screenshot")
            gaps += [
                f"{item_id}: evidence {ref} does not exist"
                for ref in evidence
                if not _evidence_exists(root, ref)
            ]
        else:
            gaps.append(f"{item_id}: {status}")
    gaps += [
        f"{item_id}: in the code, but not in the index"
        for item_id in sorted(set(every) - seen)
    ]
    return gaps, counts


def add_missing(root: Path, index_path: Path) -> int:
    """Add parts the index does not list yet, as pending. Returns how many."""
    index: dict[str, Any] = {"items": []}
    if index_path.exists():
        index = json.loads(index_path.read_text(encoding="utf-8"))
    have = {e["id"] for e in index["items"]}
    added = 0
    for kind, items in discover(root).items():
        for item_id, where in items.items():
            if item_id not in have:
                index["items"].append(
                    {
                        "id": item_id,
                        "kind": kind,
                        "source": where,
                        "status": "pending",
                        "evidence": [],
                        "notes": "",
                    }
                )
                added += 1
    index_path.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
    return added


def main() -> int:
    """Check the index, and say every gap."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path(__file__).parent.parent)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--add-missing", action="store_true")
    args = parser.parse_args()
    index = args.index or args.root / "docs/ux-review/coverage.json"
    if args.add_missing:
        print(f"added {add_missing(args.root, index)}")
    gaps, counts = check(args.root, index)
    total = sum(counts.values())
    print(f"{total} parts: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    for gap in gaps:
        print(f"GAP {gap}")
    print("complete" if not gaps else f"{len(gaps)} gaps")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
