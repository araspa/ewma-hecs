# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The UX coverage check finds every gap it promises to find."""

from __future__ import annotations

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
    shutil.copytree(ROOT / "docs", tmp / "docs", ignore=shutil.ignore_patterns("*.png"))
    (tmp / "tests").mkdir()
    (tmp / "tests/test_a.py").write_text("def test_it():\n    pass\n")
    return tmp


def _all_verified(tmp: Path) -> dict[str, Any]:
    index = tmp / "docs/ux-review/coverage.json"
    index.unlink(missing_ok=True)
    ux.add_missing(tmp, index)
    data = json.loads(index.read_text())
    for entry in data["items"]:
        entry["status"] = "verified"
        entry["evidence"] = ["tests/test_a.py::test_it"]
    index.write_text(json.dumps(data))
    return data


def _save(tmp: Path, data: dict[str, Any]) -> None:
    (tmp / "docs/ux-review/coverage.json").write_text(json.dumps(data))


def _gaps(tmp: Path) -> list[str]:
    gaps, _ = ux.check(tmp, tmp / "docs/ux-review/coverage.json")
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
    index = tmp / "docs/ux-review/coverage.json"
    index.parent.mkdir(exist_ok=True)
    index.write_text('{"items": []}')
    assert "the index lists nothing" in _gaps(tmp)
    index.write_text("not json")
    assert _gaps(tmp)[0].startswith("cannot read")
