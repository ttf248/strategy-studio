from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from strategy_studio.domains.dca.performance import DcaPerformanceTracker
from strategy_studio.domains.dca.engine import DcaSettings, calculate_dca_details, compare_dca
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule


def track(rows):
    tracker = DcaPerformanceTracker()
    for i, (invested, profit, nav) in enumerate(rows):
        tracker.observe(date(2026, 1, 5) + timedelta(days=i), invested=Decimal(str(invested)),
                        value=Decimal(str(invested)) + Decimal(str(profit)), nav=Decimal(str(nav)))
    return tracker.summary()


def test_rate_and_amount_extrema_have_independent_dates_and_matching_snapshots():
    summary = track([(0, 0, 1), (100, 50, 1.5), (1000, 100, 1.6), (1000, -10, 1.4), (100, -5, 1.3)])
    assert summary["highest_return"] == dict(date="2026-01-06", return_pct=50, profit=50, invested_amount=100)
    assert summary["highest_profit"] == dict(date="2026-01-07", return_pct=10, profit=100, invested_amount=1000)
    assert summary["lowest_return"] == dict(date="2026-01-09", return_pct=-5, profit=-5, invested_amount=100)
    assert summary["lowest_profit"] == dict(date="2026-01-08", return_pct=-1, profit=-10, invested_amount=1000)


@pytest.mark.parametrize("profits", [(1, 1, 2), (-2, -2, -1), (0, 0, 0)])
def test_ties_keep_earliest_day_and_do_not_clamp_positive_minimum_or_negative_maximum(profits):
    summary = track([(100, profit, 1) for profit in profits])
    assert summary["highest_profit"]["profit"] == max(profits)
    assert summary["lowest_profit"]["profit"] == min(profits)
    assert summary["lowest_return"]["date"] == "2026-01-05"
    assert summary["max_drawdown"] is None


def test_empty_and_single_funded_day():
    assert track([(0, 0, 1)]) is None
    summary = track([(100, 2, 1.02)])
    assert summary["highest_return"] == summary["lowest_return"] == summary["highest_profit"] == summary["lowest_profit"]


def test_max_drawdown_uses_nav_peak_and_first_recovery_after_trough():
    summary = track([(100, 0, 1), (100, 100, 2), (1000, 50, 1), (1000, 200, 2),
                     (1000, 100, 1.5), (1000, 200, 2)])
    assert summary["max_drawdown"] == dict(drawdown_pct=50, peak_date="2026-01-06",
                                           trough_date="2026-01-07", recovery_date="2026-01-08")


def test_deeper_trough_replaces_event_and_equal_drawdown_keeps_first():
    summary = track([(100, 0, 1), (100, -20, .8), (100, -50, .5), (100, 0, 1), (100, -50, .5)])
    assert summary["max_drawdown"] == dict(drawdown_pct=50, peak_date="2026-01-05",
                                           trough_date="2026-01-07", recovery_date="2026-01-08")
    assert track([(100, 0, 1), (100, -20, .8)])["max_drawdown"]["recovery_date"] is None


def test_initial_buy_cost_drawdown_has_first_funded_date():
    summary = track([(0, 0, 1), (100, -1, .99)])
    assert summary["max_drawdown"] == dict(drawdown_pct=1, peak_date="2026-01-06",
                                           trough_date="2026-01-06", recovery_date=None)


def test_checkpoint_snapshot_cannot_be_repaired_or_replaced_by_future_prices():
    tracker = DcaPerformanceTracker()
    for day, nav in ((5, "1"), (6, ".7")):
        tracker.observe(date(2026, 1, day), invested=Decimal(100), value=Decimal(100) * Decimal(nav), nav=Decimal(nav))
    snapshot = tracker.summary()
    tracker.observe(date(2026, 1, 7), invested=Decimal(100), value=Decimal(200), nav=Decimal(2))
    assert snapshot["max_drawdown"]["recovery_date"] is None
    assert snapshot["highest_return"]["date"] == "2026-01-05"
    assert tracker.summary()["max_drawdown"]["recovery_date"] == "2026-01-07"


@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_comparison_without_curves_matches_details_and_daily_ledger(mode):
    days = [date(2026, 1, d) for d in (6, 7, 8, 9, 12, 14)]
    prices = list(zip(days, (10, 10, 5, 10, 5, 12)))
    settings = DcaSettings(days[1], days[-1], investment_mode=mode, base_amount=100, base_quantity=10)
    rule = BuyOrderRule("US", 1, 1, None, "test", "")
    comparison = compare_dca(prices, [], settings, order_rule=rule)
    assert comparison["curves"] == []
    data = calculate_dca_details(prices, [], settings, "fixed", order_rule=rule)
    summary = data["result"]["performance_summary"]
    assert comparison["strategies"][0]["performance_summary"] == summary
    funded = [point for point in data["equity_curve"] if point["invested_amount"] > 0]
    for field, value, choose in [("highest_return", "return_pct", max), ("lowest_return", "return_pct", min),
                                  ("highest_profit", "profit", max), ("lowest_profit", "profit", min)]:
        point = choose(funded, key=lambda p: p[value])
        assert summary[field] == {key: point[key] for key in ("date", "return_pct", "profit", "invested_amount")}
    assert summary["max_drawdown"]["drawdown_pct"] == pytest.approx(data["result"]["max_drawdown_pct"])
    empty = compare_dca(prices, [], replace(settings, start_date=days[2], end_date=days[2]), order_rule=rule)
    assert empty["strategies"][0]["performance_summary"] is None
    unavailable = compare_dca([], [], settings, order_rule=rule)
    assert all(row["performance_summary"] is None for row in unavailable["strategies"])
