# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Phone messages that are promised, and the look back while sales are stopped."""

from __future__ import annotations

import ast
import inspect
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from custom_components.hecs.core.battery import BatterySpec
from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.planner import Limits
from custom_components.hecs.core.replay import replay
from custom_components.hecs.core.tariff import Tariff

ROOT = Path(__file__).parents[2]
SOURCE = ROOT / "custom_components/hecs"


def read(path: Path) -> str:
    """One file of the project."""
    return path.read_text(encoding="utf-8")


def test_lead_247_every_message_has_a_sender() -> None:
    """HECS words and promises only the phone messages that something sends."""
    names = dict(
        re.findall(r'^(PUSH_\w+): Final = "(\w+)"', read(SOURCE / "const.py"), re.M)
    )
    table = next(
        node.value
        for node in ast.parse(read(SOURCE / "push.py")).body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "MESSAGES"
    )
    assert isinstance(table, ast.Dict)
    worded = {names[key.id] for key in table.keys if isinstance(key, ast.Name)}
    assert len(worded) == len(table.keys)  # every kind could be named
    sent: set[str] = set()
    for path in SOURCE.rglob("*.py"):
        if path.name in ("const.py", "push.py"):
            continue
        for node in ast.walk(ast.parse(read(path))):
            if isinstance(node, ast.Name) and node.id in names:
                sent.add(names[node.id])
            elif (
                isinstance(node, ast.Call)
                and ast.unparse(node.func).endswith(("push.news", "push.tell"))
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                sent.add(str(node.args[0].value))

    topics = read(ROOT / "docs/wizard.md").split("| Topic | What it covers |")[1]
    rows = {
        line.split("|")[1].strip(" *"): line
        for line in topics.splitlines()
        if line.startswith("| **")
    }
    urgent = read(ROOT / "docs/automations.md").split("**Urgent ones do not wait.**")[1]
    urgent = " ".join(urgent.split("\n- ")[0].split())
    # Controls: the scan finds a sender, and the guides were found.
    assert "car_ready" in sent
    assert "Running low" in rows["Battery"]
    assert "storm watch" in urgent

    promised = [
        phrase
        for phrase, text in (
            ("demand peak", rows["Money"]),
            ("goal at risk", rows["Battery"]),
            ("filling slowly", rows["Battery"]),
            ("demand peak", urgent),
        )
        if phrase in text
    ]
    assert (sorted(worded - sent), promised) == ([], [])


@pytest.mark.parametrize(
    ("stops", "planned"), [(False, 0.50), (True, 0.0)], ids=["paid", "stopped"]
)
def test_lead_248_the_replay_counts_no_loss_for_stopped_sales(
    stops: bool, planned: float
) -> None:
    """The planned day of a look back pays nothing for a sale that HECS stops."""
    first = int(datetime(2026, 6, 9, tzinfo=UTC).timestamp())
    # A full battery, no use and 5 kWh of sun at noon at a selling price of -0.10.
    # The real house sold it and paid 5 x 0.10 = 0.50.
    rows = [
        HourRow(
            ts=first + hour * 3600,
            pv=5.0 if hour == 12 else 0.0,
            grid_out=5.0 if hour == 12 else 0.0,
            soc=100.0,
            seconds=3600.0,
            price_in=0.30,
            price_out=-0.10 if hour == 12 else 0.0,
        )
        for hour in range(24)
    ]
    # A version with no way to say that sales are stopped is asked without it.
    known = "sales_stop" in inspect.signature(replay).parameters
    result = replay(
        rows,
        Tariff("Live", 0.30, live=True),
        lambda ts: datetime.fromtimestamp(ts, UTC),
        BatterySpec(capacity=10.0, max_charge=5.0, max_discharge=5.0),
        Limits(),
        min_days=1,
        **({"sales_stop": stops} if known else {}),
    )
    assert result is not None
    assert result.actual == pytest.approx(0.50)  # what the meters say stays
    assert result.planned == pytest.approx(planned)
