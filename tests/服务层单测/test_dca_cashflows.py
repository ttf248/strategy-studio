from datetime import date, timedelta
from math import fsum
from unittest.mock import patch

import pytest

from strategy_studio.domains.dca.cashflows import calculate_xirr


@pytest.mark.parametrize("rate", [0, .083, -.35, 2, 1e-7])
def test_irregular_contributions_recover_known_annual_rate(rate):
    end = date(2026, 1, 1)
    contributions = [(date(2024, 1, 1), 1000), (date(2024, 7, 17), 500), (date(2025, 2, 1), 700)]
    final = fsum(amount * (1 + rate) ** ((end - day).days / 365) for day, amount in contributions)
    actual, reason = calculate_xirr(contributions, end, final)
    assert reason is None
    assert actual == pytest.approx(rate * 100, abs=1e-9)


def test_terminal_contribution_has_no_holding_period_and_cash_remains_in_terminal_value():
    end = date(2026, 1, 1)
    assert calculate_xirr([(date(2025, 1, 1), 1000), (end, 500)], end, 1600)[0] == pytest.approx(10)
    assert calculate_xirr([(end, 1000)], end, 1100) == (None, "现金流没有时间跨度，无法计算年化。")
    assert calculate_xirr([(date(2025, 1, 1), 1000)], end, 0) == (None, "期末市值无效，无法计算年化。")


def test_long_cashflow_stops_when_bisection_reaches_representable_precision():
    end = date(2026, 1, 1)
    contributions = [(end - timedelta(days=index + 1), 100.0) for index in range(2000)]
    final = fsum(amount * 1.1234 ** ((end - day).days / 365) for day, amount in contributions)
    with patch("strategy_studio.domains.dca.cashflows.fsum", wraps=fsum) as sums:
        actual, reason = calculate_xirr(contributions, end, final)
    assert reason is None
    assert actual == pytest.approx(12.34, abs=1e-10)
    assert sums.call_count < 70, "浮点区间已收敛后不应继续重复整段现金流求和"
