# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The screen review check counts real tests, and it sees every part."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).parent.parent.parent


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ux_check", ROOT / "dev/ux_check.py")
    if spec is None or spec.loader is None:
        raise ImportError("dev/ux_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ux = _load()

# What pytest never runs, though the text "def name(" is in the file.
NOT_A_TEST = """\
# def test_gone():
#     pass

NOTE = "def test_quoted():"


def helper():
    def test_inside():
        pass


class Box:
    def test_in_a_plain_class(self):
        pass


def test_real():
    pass


async def test_waits():
    pass


class TestGroup:
    def test_method(self):
        pass
"""


def test_gapdev_05_only_a_test_that_exists_counts_as_proof(tmp_path: Path) -> None:
    """Evidence written as path::name counts only for a test that pytest collects."""
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_a.py").write_text(NOT_A_TEST, encoding="utf-8")
    (tmp_path / "tests/common.py").write_text("def test_it():\n    pass\n", "utf-8")
    (tmp_path / "custom_components").mkdir()
    (tmp_path / "custom_components/link.py").write_text(
        "def test_the_link():\n    pass\n", "utf-8"
    )
    refused = [
        "tests/test_a.py::test_gone",  # commented out
        "tests/test_a.py::test_quoted",  # words in a string
        "tests/test_a.py::helper",  # not named as a test
        "tests/test_a.py::test_inside",  # inside another function
        "tests/test_a.py::test_in_a_plain_class",
        "tests/common.py::test_it",  # pytest does not collect this file
        "custom_components/link.py::test_the_link",  # product code
    ]
    assert [r for r in refused if ux._evidence_exists(tmp_path, r)] == []
    # Control: real tests still count.
    real = ["test_real", "test_waits", "test_method"]
    assert all(ux._evidence_exists(tmp_path, f"tests/test_a.py::{n}") for n in real)
