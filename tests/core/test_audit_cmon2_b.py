# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The price of one hour in the night that the clocks go back."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.hecs.core.ledger import HourRow
from custom_components.hecs.core.savings import bill, hour_rates
from custom_components.hecs.core.tariff import Tariff

SYDNEY = ZoneInfo("Australia/Sydney")
# On 5 April 2026 the clocks go from 03:00 back to 02:00, which is 16:00 UTC.
TURN = datetime(2026, 4, 4, 16, tzinfo=UTC)
HOUR = timedelta(hours=1)


def live(*prices: tuple[int, float, float]) -> Tariff:
    """A live plan: (hours after the change, price to buy, price to sell)."""
    return Tariff(
        "Live",
        9.0,
        live=True,
        dynamic_import=[
            (TURN + n * HOUR, TURN + (n + 1) * HOUR, buy) for n, buy, _ in prices
        ],
        dynamic_export=[
            (TURN + n * HOUR, TURN + (n + 1) * HOUR, sell) for n, _, sell in prices
        ],
    )


@pytest.mark.parametrize(
    ("hour", "buy", "sell"),
    [
        pytest.param(-2, 0.80, 0.08, id="control-01:00"),
        pytest.param(-1, 0.50, 0.05, id="first-02:00"),
        pytest.param(0, 0.20, 0.02, id="control-second-02:00"),
    ],
)
def test_platform_02_an_hour_is_one_hour_long_when_the_clocks_go_back(
    hour: int, buy: float, sell: float
) -> None:
    """The price of an hour holds nothing of the hour after it."""
    plan = live((-2, 0.80, 0.08), (-1, 0.50, 0.05), (0, 0.20, 0.02), (1, 0.10, 0.01))
    when = (TURN + hour * HOUR).astimezone(SYDNEY)
    assert when.hour == (1 if hour == -2 else 2)
    assert hour_rates(plan, when) == pytest.approx((buy, sell))


def test_platform_02_a_bill_prices_the_first_two_oclock_hour_by_itself() -> None:
    """What solar and battery saved in that hour is worth the price of that hour."""
    plan = live((-1, 0.50, 0.05), (0, 0.20, 0.02))
    row = HourRow(ts=int((TURN - HOUR).timestamp()), load=2.0, seconds=3600)
    found = bill([row], plan, lambda ts: datetime.fromtimestamp(ts, SYDNEY))
    # 2 kWh at 0.50. With half of the next hour it would be 2 x 0.35 = 0.70.
    assert found.saved_total == pytest.approx(1.0)
