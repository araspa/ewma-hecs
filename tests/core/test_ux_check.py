# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The UX coverage check finds every gap it promises to find."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).parent.parent.parent


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ux_check", ROOT / "dev/ux_check.py")
    if spec is None or spec.loader is None:
        raise ImportError("dev/ux_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ux = _load()


def _copy(tmp: Path) -> Path:
    """The parts of the repo the check reads, in a folder of its own."""
    shutil.copytree(ROOT / "custom_components/hecs", tmp / "custom_components/hecs")
    for name in ("docs", "dev/screen-review"):
        skip = shutil.ignore_patterns("*.png")
        shutil.copytree(ROOT / name, tmp / name, ignore=skip)
    (tmp / "tests").mkdir()
    (tmp / "tests/test_a.py").write_text("def test_it():\n    pass\n")
    return tmp


def _all_verified(tmp: Path) -> dict[str, Any]:
    index = tmp / "dev/screen-review/coverage.json"
    index.unlink(missing_ok=True)
    ux.add_missing(tmp, index)
    data = json.loads(index.read_text())
    for entry in data["items"]:
        entry["status"] = "verified"
        entry["evidence"] = ["tests/test_a.py::test_it"]
        if entry["kind"] == "visual":
            entry["evidence"] = [ux.RENDERED]
    code = (tmp / ux.OVERVIEW).read_bytes().replace(b"\r\n", b"\n")
    fixture = {
        "fingerprint": hashlib.sha256(code).hexdigest(),
        "checks": dict.fromkeys(ux.REQUIRED, True),
    }
    (tmp / ux.RENDERED).write_text(json.dumps(fixture))
    index.write_text(json.dumps(data))
    return data


def _save(tmp: Path, data: dict[str, Any]) -> None:
    (tmp / "dev/screen-review/coverage.json").write_text(json.dumps(data))


def _gaps(tmp: Path) -> list[str]:
    gaps, _ = ux.check(tmp, tmp / "dev/screen-review/coverage.json")
    return gaps


def test_a_complete_index_has_no_gaps(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    _all_verified(tmp)
    assert _gaps(tmp) == []


def test_every_kind_of_gap_is_found(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    data = _all_verified(tmp)
    items = data["items"]
    gone = items.pop(0)["id"]
    items.append(dict(items[0]))
    items[1]["status"] = "pending"
    items[2]["status"] = "maybe"
    items[3]["evidence"] = []
    items[4]["evidence"] = ["tests/test_a.py::test_missing"]
    items[5]["evidence"] = ["docs/no-such-picture.png"]
    items[6]["evidence"] = ["docs/faq.md"]
    items[7]["evidence"] = ["tests/test_a.py::test_it", "docs/faq.md#no-such-part"]
    items.append({"id": "doc:old", "status": "verified", "evidence": ["docs/faq.md"]})
    _save(tmp, data)
    gaps = _gaps(tmp)
    assert f"{gone}: in the code, but not in the index" in gaps
    assert f"{items[0]['id']}: listed twice" in gaps
    assert f"{items[1]['id']}: pending" in gaps
    assert f"{items[2]['id']}: unknown status 'maybe'" in gaps
    assert f"{items[3]['id']}: verified without evidence" in gaps
    assert any(g.startswith(f"{items[4]['id']}: evidence") for g in gaps)
    assert any(g.startswith(f"{items[5]['id']}: evidence") for g in gaps)
    assert f"{items[6]['id']}: verified with no test or screenshot" in gaps
    assert f"{items[7]['id']}: evidence docs/faq.md#no-such-part does not exist" in gaps
    assert "doc:old: in the index, but the code no longer has it" in gaps


def test_a_finder_that_finds_nothing_is_a_gap(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    _all_verified(tmp)
    (tmp / "custom_components/hecs/services.yaml").write_text("# nothing\n")
    assert "finder found no action: the finder is broken" in _gaps(tmp)


def test_an_empty_or_unreadable_index_is_a_gap(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    index = tmp / "dev/screen-review/coverage.json"
    index.parent.mkdir(exist_ok=True)
    index.write_text('{"items": []}')
    assert "the index lists nothing" in _gaps(tmp)
    index.write_text("not json")
    assert _gaps(tmp)[0].startswith("cannot read")


def test_shared_options_match_the_wizard() -> None:
    """Compare the displayed titles, prompts, choices, units and help text."""
    strings = ux._strings(ROOT)
    settings, wizard = strings["options"]["step"], strings["config"]["step"]
    shared = settings.keys() & wizard.keys()
    assert shared
    screens = ux.discover(ROOT)["screen"]
    for key in shared:
        assert settings[key] == wizard[key], key
        assert f"options:{key}" in screens
        assert f"wizard:{key}" in screens


def test_required_browser_evidence_is_current_and_complete(tmp_path: Path) -> None:
    """Removing a single check must fail even if the index says verified."""
    tmp = _copy(tmp_path)
    _all_verified(tmp)
    results = tmp / ux.RENDERED
    original = json.loads(results.read_text())
    for failed in ({}, {"now": False}, {"now": "skipped"}, {"now": 1}):
        checks = dict(original["checks"])
        del checks["now"]
        checks.update(failed)
        results.write_text(json.dumps({**original, "checks": checks}))
        by_kind: dict[str, dict[str, int]] = {}
        gaps, counts = ux.check(
            tmp, tmp / "dev/screen-review/coverage.json", by_kind=by_kind
        )
        assert any("visual:now: browser check missing" in g for g in gaps)
        assert counts["unverified"] == 1
        assert by_kind["visual"]["verified"] == len(ux.REQUIRED) - 1
        assert sum(counts.values()) == sum(
            sum(row.values()) for row in by_kind.values()
        )
    results.write_text(json.dumps({**original, "checks": {}}))
    assert any("no browser checks" in g for g in _gaps(tmp))
    results.write_text(json.dumps(original))
    card = tmp / ux.OVERVIEW
    card.write_bytes(card.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert not _gaps(tmp)
    card.write_bytes(card.read_bytes() + b"\n// changed chart\n")
    assert any("stale render evidence" in g for g in _gaps(tmp))
    results.unlink()
    assert any("cannot read render evidence" in g for g in _gaps(tmp))


def test_removing_both_code_and_index_entries_needs_review(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    data = _all_verified(tmp)
    target = tmp / "docs/faq.md"
    target.unlink()
    data["items"] = [item for item in data["items"] if item["id"] != "doc:faq"]
    _save(tmp, data)
    assert any("scope changed" in g for g in _gaps(tmp))


def test_unexpected_browser_results_and_missing_sources(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    data = _all_verified(tmp)
    unexpected = tmp / ux.RENDERED
    results = json.loads(unexpected.read_text())
    results["checks"]["extra"] = True
    unexpected.write_text(json.dumps(results))
    assert any("visual:extra" in g for g in _gaps(tmp))
    item = next(row for row in data["items"] if row["id"] == "visual:cars")
    item["evidence"] = ["tests/test_a.py::test_it"]
    _save(tmp, data)
    assert any("visual:cars: no matching browser evidence" in g for g in _gaps(tmp))
    (tmp / ux.OVERVIEW).unlink()
    assert "finder found no visual: the finder is broken" in _gaps(tmp)


def test_record_requires_a_complete_matching_run(tmp_path: Path) -> None:
    tmp = _copy(tmp_path)
    data = _all_verified(tmp)
    for entry in data["items"]:
        if entry["kind"] == "visual":
            entry["status"] = "unverified"
    _save(tmp, data)
    index = tmp / "dev/screen-review/coverage.json"
    before = index.read_bytes()
    evidence = tmp / ux.RENDERED
    contents = evidence.read_bytes()
    evidence.unlink()
    gaps, _ = ux.check(tmp, index, record_rendered=True)
    assert any("cannot read render evidence" in g for g in gaps)
    assert index.read_bytes() == before
    evidence.write_bytes(contents)
    assert len(_gaps(tmp)) == len(ux.REQUIRED)
    gaps, _ = ux.check(tmp, index, record_rendered=True)
    assert not gaps
    assert not _gaps(tmp)
    assert index.read_bytes() != before
