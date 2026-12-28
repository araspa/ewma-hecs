# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Check that the UX review covers every part of HECS a person can meet.

It finds every screen, message, entity, action, dashboard part, voice answer, alert
and docs page in the code, then compares them with dev/screen-review/coverage.json.

    python dev/ux_check.py              # check, and exit 1 on any gap
    python dev/ux_check.py --add-missing  # add newly found parts as "pending"
    python dev/ux_check.py --record-rendered  # after inspecting the browser run

A gap is any of these: a kind of part that finds nothing (the finder is broken), a
part in the code that the index does not list, an index entry the code no longer
has, an id listed twice, an unknown status, a "verified" entry without evidence or
with evidence that does not exist, a "verified" entry whose only evidence is a guide
(it needs a test or a screenshot), and any entry that is not yet "verified".
Browser journeys require matching, successful results from the current card.
The other items link to test definitions and inspections. Run pytest separately
to verify those behaviours on the current revision.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

STATUSES = ("pending", "in progress", "unverified", "failed", "blocked", "verified")


RENDERED = "dev/screen-review/rendered.json"
OVERVIEW = "custom_components/hecs/overview.js"

# Keep the set of required journeys independent of discovery and the result
# file. Removing a feature and its row together still needs explicit review.
REQUIRED = {
    "now",
    "costs",
    "devices",
    "control",
    "cars",
    "control_card",
    "intervals",
    "sources",
    "degraded",
}


def _visual(root: Path) -> dict[str, str]:
    """Read the tab definitions and the remaining entry points in the shipped card."""
    if not (root / OVERVIEW).is_file():
        return {}
    code = _source(root, "overview.js")
    found: dict[str, str] = {}
    tabs = re.search(
        r'const tabs\s*=\s*page\s*===\s*"cars"\s*\?\s*\[([^\]]*)\]\s*:\s*\[([^\]]*)\]',
        code,
    )
    if tabs:
        for tab in re.findall(r'"([^"]+)"', tabs[2]):
            found[f"visual:{_slug(tab)}"] = f"overview.js Energy / {tab}"
        if '"Charging"' in tabs[1] and "this.charging()" in code:
            found["visual:cars"] = "overview.js Cars / Charging"
    for key, marker in (
        ("control_card", 'page === "control"'),
        ("intervals", "this.intervals()"),
        ("sources", '"hass-more-info"'),
        ("degraded", "this.ha.connected === false"),
    ):
        if marker in code:
            found[f"visual:{key}"] = f"overview.js {marker}"
    return found


def _render_errors(root: Path) -> dict[str, str]:
    """A result only counts for the script that ran and the specific journey."""
    try:
        js = (root / OVERVIEW).read_bytes().replace(b"\r\n", b"\n")
        result = json.loads((root / RENDERED).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        return dict.fromkeys(REQUIRED, f"cannot read render evidence ({err})")
    if (
        not isinstance(result, dict)
        or not js.strip()
        or result.get("fingerprint") != hashlib.sha256(js).hexdigest()
    ):
        return dict.fromkeys(REQUIRED, "stale render evidence for overview.js")
    checks = result.get("checks")
    if not isinstance(checks, dict) or not checks:
        return dict.fromkeys(REQUIRED, "no browser checks recorded")
    return {
        key: "unexpected browser check"
        if key not in REQUIRED
        else "browser check missing, failed or skipped"
        for key in REQUIRED | checks.keys()
        if key not in REQUIRED or checks.get(key) is not True
    }


def _scope(found: dict[str, dict[str, str]]) -> str:
    """A compact baseline of kind and stable id, independent of item order."""
    pairs = sorted((kind, key) for kind, items in found.items() for key in items)
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()


def _strings(root: Path) -> dict[str, Any]:
    path = root / "custom_components/hecs/translations/en.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _source(root: Path, name: str) -> str:
    return (root / "custom_components/hecs" / name).read_text(encoding="utf-8")


# The calls in alerts.py that send a message, and where each takes its key.
SENDS = {"self._say": 1, "self._tell": 0, "self.push.say": 1, "self.push.tell": 0}


def _key(node: ast.expr, named: dict[str, str]) -> str:
    """The fixed start of a message key, without the part that differs per car."""
    if isinstance(node, ast.JoinedStr) and node.values:
        node = node.values[0]
    if isinstance(node, ast.FormattedValue):
        node = node.value
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.strip("_")
    return named.get(node.id, "") if isinstance(node, ast.Name) else ""


def _alerts(root: Path) -> set[str]:
    """The key of every message alerts.py sends. One it cannot read is an error."""
    # Keys kept in const.py, such as PUSH_REPORT = "night", count the same.
    const = dict(
        re.findall(
            r'^(PUSH_[A-Z_]+): Final = "([a-z_]+)"', _source(root, "const.py"), re.M
        )
    )
    found: set[str] = set()
    for function in ast.walk(ast.parse(_source(root, "alerts.py"))):
        # _say and _tell only pass on the key their caller gave.
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if function.name in ("_say", "_tell"):
            continue
        named = dict(const)
        for node in ast.walk(function):
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                named[node.targets[0].id] = _key(node.value, const)
        for call in ast.walk(function):
            if not isinstance(call, ast.Call):
                continue
            at = SENDS.get(ast.unparse(call.func))
            if at is None:
                continue
            key = _key(call.args[at], named) if len(call.args) > at else ""
            if not key:
                raise ValueError(
                    f"alerts.py line {call.lineno}: cannot name the message"
                )
            found.add(key)
    return found


def _phone(root: Path) -> set[str]:
    """The key of every message push.py words that HECS can send.

    push.py's own (the weekly tip and the test), and each one another module
    names. Words that no module names yet reach nobody, so they are not listed.
    """
    const = dict(
        re.findall(
            r'^(PUSH_[A-Z_]+): Final = "([a-z_]+)"', _source(root, "const.py"), re.M
        )
    )
    worded: set[str] = set()
    for node in ast.parse(_source(root, "push.py")).body:
        if (
            isinstance(node, ast.AnnAssign)
            and ast.unparse(node.target) == "MESSAGES"
            and isinstance(node.value, ast.Dict)
        ):
            worded = {_key(key, const) for key in node.value.keys if key}
    if not worded or "" in worded:
        raise ValueError("push.py: cannot name the messages")
    found: set[str] = set()
    for path in (root / "custom_components/hecs").glob("*.py"):
        if path.name == "const.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        named = {
            const[node.id]
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and node.id in const
        }
        if path.name == "push.py":
            found |= named - worded
            continue
        found |= named
        # A key written out in the call counts the same.
        found |= {
            call.args[0].value
            for call in ast.walk(tree)
            if isinstance(call, ast.Call)
            and ast.unparse(call.func).endswith(("push.news", "push.tell"))
            and call.args
            and isinstance(call.args[0], ast.Constant)
        }
    return found


def discover(root: Path) -> dict[str, dict[str, str]]:
    """Every part a person can meet, by kind, then id to where it was found."""
    s = _strings(root)
    found: dict[str, dict[str, str]] = {}

    def add(kind: str, item_id: str, where: str) -> None:
        found.setdefault(kind, {})[item_id] = where

    en = "translations/en.json"
    for step in s["config"]["step"]:
        add("screen", f"wizard:{step}", f"{en} config.step.{step}")
    for step in s["options"]["step"]:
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

    found["visual"] = _visual(root)
    dash = _source(root, "dashboard.py")
    if '"/hecs-assets/home.js"' in dash:
        add("card", "card:home", "home.js")
        add("dashboard", "dash:placement", "navigation.js")
    if '"type": "custom:hecs-power-flow"' in dash:
        add("card", "card:power_flow", "dashboard.py power_flow_card()")
    if '"path": "energy-cars"' in dash and "def build_cars(" in dash:
        add("dashboard", "dash:cars", "dashboard.py build_cars()")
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

    alerts = _alerts(root)
    for key in sorted(alerts | _phone(root)):
        add("alert", f"alert:{key}", "alerts.py" if key in alerts else "push.py")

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


SKIPS = {"skip", "skipif", "skipIf", "skipUnless", "xfail"}


def _named(body: list[ast.stmt]) -> dict[str, ast.expr]:
    """The names a module or class gives to values, pytestmark among them."""
    found: dict[str, ast.expr] = {}
    for node in body:
        if isinstance(node, ast.Assign | ast.AnnAssign) and node.value is not None:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found |= {t.id: node.value for t in targets if isinstance(t, ast.Name)}
    return found


def _skips(mark: ast.expr, named: dict[str, ast.expr]) -> bool:
    """A mark, a list of marks or a name for one, that can keep a test from running."""
    if isinstance(mark, ast.Name) and mark.id in named:
        rest = {key: value for key, value in named.items() if key != mark.id}
        return _skips(named[mark.id], rest)
    if isinstance(mark, ast.List | ast.Tuple):
        return any(_skips(item, named) for item in mark.elts)
    if isinstance(mark, ast.Call):
        mark = mark.func
    return ast.unparse(mark).rsplit(".", 1)[-1] in SKIPS


def _gives_up(body: list[ast.stmt]) -> bool:
    """A call of pytest.skip or pytest.xfail that is always reached."""
    return any(
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and ast.unparse(node.value.func) in ("pytest.skip", "pytest.xfail")
        for node in body
    )


def _is_test(root: Path, path: str, name: str) -> bool:
    """A test pytest runs: in tests/test_*.py, at the top or in a Test class."""
    file = root / path
    if (
        Path(path).parts[:1] != ("tests",)
        or not file.match("test_*.py")
        or not name.startswith("test_")
        or not file.is_file()
    ):
        return False
    try:
        module = ast.parse(file.read_text(encoding="utf-8")).body
    except SyntaxError:
        return False
    if _gives_up(module):
        return False
    named = _named(module)
    # Where a test may stand, each with the marks that cover all of it.
    places: list[tuple[list[ast.expr], list[ast.stmt]]] = [([], module)]
    for node in module:
        if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            own = _named(node.body).get("pytestmark")
            marks = node.decorator_list + ([own] if own else [])
            places.append((marks, node.body))
    every = [named["pytestmark"]] if "pytestmark" in named else []
    return any(
        isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name == name
        and not _gives_up(node.body)
        and not any(_skips(m, named) for m in every + marks + node.decorator_list)
        for marks, body in places
        for node in body
    )


def _evidence_exists(root: Path, ref: str) -> bool:
    """A file in the repo, a heading in a guide, or a test that exists."""
    if "::" in ref:
        path, _, test = ref.partition("::")
        return _is_test(root, path, test)
    path, _, part = ref.partition("#")
    file = root / path
    if not file.is_file() or not file.stat().st_size:
        return False
    if not part:
        return True
    headings = re.findall(r"^#+ (.+)$", file.read_text(encoding="utf-8"), re.M)
    return part in {_anchor(h) for h in headings}


def _is_proof(ref: str) -> bool:
    """A test that runs, or a screenshot someone looked at. A guide alone is not."""
    return "::" in ref or ref.split("#", 1)[0].endswith(PICTURES)


def check(
    root: Path,
    index_path: Path,
    *,
    by_kind: dict[str, dict[str, int]] | None = None,
    record_rendered: bool = False,
) -> tuple[list[str], dict[str, int]]:
    """Report gaps. Count discovered items once, using the actual evidence status."""
    gaps: list[str] = []
    try:
        found = discover(root)
    except (OSError, ValueError, KeyError, IndexError) as err:
        return [f"cannot discover surfaces: {err}"], {}
    kinds = ("screen", "message", "repair", "entity", "action", "dashboard")
    kinds += ("card", "voice", "alert", "doc", "visual")
    gaps += [
        f"finder found no {k}: the finder is broken" for k in kinds if not found.get(k)
    ]
    every = {i: k for k, items in found.items() for i in items}
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        return [f"cannot read {index_path}: {err}"], {}
    if not isinstance(index, dict) or not isinstance(index.get("items"), list):
        return ["invalid coverage index"], {}
    entries = index["items"]
    if not entries:
        gaps.append("the index lists nothing")
    if index.get("scope_sha256") != _scope(found):
        gaps.append("scope changed since review: check added, removed and renamed ids")
    render_errors = _render_errors(root)
    for key in sorted(REQUIRED | render_errors.keys()):
        if f"visual:{key}" not in every:
            gaps.append(
                f"visual:{key}: missing entry point or unexpected browser check"
            )
    actual = dict.fromkeys(every, "unverified")
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            gaps.append("invalid entry or missing id")
            continue
        item_id = entry["id"]
        if item_id in seen:
            gaps.append(f"{item_id}: listed twice")
            if item_id in actual:
                actual[item_id] = "unverified"
            continue
        seen.add(item_id)
        if item_id not in every:
            gaps.append(f"{item_id}: in the index, but the code no longer has it")
            continue
        status = entry.get("status")
        if status not in STATUSES:
            gaps.append(f"{item_id}: unknown status {status!r}")
            continue
        if entry.get("kind") != every[item_id]:
            gaps.append(f"{item_id}: wrong kind")
            continue
        candidate = (
            record_rendered and every[item_id] == "visual" and status == "unverified"
        )
        if status != "verified" and not candidate:
            actual[item_id] = status
            gaps.append(f"{item_id}: {status}")
            continue
        start = len(gaps)
        evidence = entry.get("evidence")
        if (
            not isinstance(evidence, list)
            or not evidence
            or not all(isinstance(ref, str) for ref in evidence)
        ):
            gaps.append(f"{item_id}: verified without evidence")
            continue
        if every[item_id] == "visual":
            key = item_id.removeprefix("visual:")
            if RENDERED not in evidence or key not in REQUIRED:
                gaps.append(f"{item_id}: no matching browser evidence")
            elif key in render_errors:
                gaps.append(f"{item_id}: {render_errors[key]}")
        elif not any(_is_proof(ref) for ref in evidence):
            gaps.append(f"{item_id}: verified with no test or screenshot")
        gaps.extend(
            f"{item_id}: evidence {ref} does not exist"
            for ref in evidence
            if not _evidence_exists(root, ref)
        )
        if len(gaps) == start:
            actual[item_id] = "verified"
            if candidate:
                entry["status"] = "verified"
    gaps += [
        f"{item_id}: in the code, but not in the index"
        for item_id in sorted(set(every) - seen)
    ]
    counts = dict.fromkeys(STATUSES, 0)
    for item_id, status in actual.items():
        counts[status] += 1
        if by_kind is not None:
            by_kind.setdefault(every[item_id], dict.fromkeys(STATUSES, 0))[status] += 1
    # Only persist reviewed visual rows when the entire inventory reconciles.
    # Never certify missing, blocked, pending or failed work from a partial run.
    if record_rendered and not gaps:
        index_path.write_text(
            json.dumps(index, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
    return gaps, counts


def add_missing(root: Path, index_path: Path) -> int:
    """Add parts the index does not list yet, as pending. Returns how many."""
    index: dict[str, Any] = {"items": [], "scope_sha256": _scope(discover(root))}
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
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--add-missing", action="store_true")
    commands.add_argument(
        "--record-rendered",
        action="store_true",
        help="After review, record successful visual checks for the current overview.js",
    )
    args = parser.parse_args()
    index = args.index or args.root / "dev/screen-review/coverage.json"
    if args.add_missing:
        print(f"added {add_missing(args.root, index)}")
    by_kind: dict[str, dict[str, int]] = {}
    gaps, counts = check(
        args.root, index, by_kind=by_kind, record_rendered=args.record_rendered
    )
    for kind, row in sorted(by_kind.items()):
        print(f"{kind}  {row['verified']}/{sum(row.values())} verified")
    total = sum(counts.values())
    print(f"{total} parts: " + ", ".join(f"{n} {s}" for s, n in counts.items()))
    for gap in gaps:
        print(f"GAP {gap}")
    print("complete" if not gaps else f"{len(gaps)} gaps")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main())
