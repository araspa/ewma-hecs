# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What a test leaves behind in memory: the log of a failure, not that of a success."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from . import conftest

LOG = ("Captured log call", "a long debug text")


def _through_the_hook(outcome: Any, reportchars: str) -> list[tuple[str, str]]:
    """The captured text that is left in a report once it went through our hook."""
    config = SimpleNamespace(getoption=lambda name: {"reportchars": reportchars}[name])
    report = pytest.TestReport(
        nodeid="test_x",
        location=("test_x.py", 1, "test_x"),
        keywords={},
        outcome=outcome,
        longrepr=None,
        when="call",
        sections=[LOG],
    )
    hook = conftest.pytest_runtest_makereport(SimpleNamespace(config=config))  # type: ignore[arg-type]
    next(hook)
    with pytest.raises(StopIteration) as done:
        hook.send(report)
    assert done.value.value is report
    return report.sections


@pytest.mark.parametrize(
    ("outcome", "reportchars", "kept"),
    [
        ("passed", "fE", []),
        ("failed", "fE", [LOG]),
        ("skipped", "fE", [LOG]),
        ("passed", "P", [LOG]),  # somebody asked for the output of passed tests
    ],
)
def test_lead_338_only_a_failure_keeps_its_log(
    outcome: str, reportchars: str, kept: list[tuple[str, str]]
) -> None:
    """The text of thousands of passed tests filled 9 GB in one process."""
    assert _through_the_hook(outcome, reportchars) == kept
