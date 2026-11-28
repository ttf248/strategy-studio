from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from strategy_studio.domains.dca.exit import DcaExitTracker
from strategy_studio.domains.dca.engine import DcaSettings, calculate_dca_details, compare_dca
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule


def tracker(**kwargs):
    return DcaExitTracker(fee_rate_bps=kwargs.get("fee_rate_bps", 0), minimum_fee=kwargs.get("minimum_fee", 0),
        slippage_bps=kwargs.get("slippage_bps", 0), keep_details=kwargs.get("keep_details", True))


def quote(engine, day, price, *, invested=1000, units=100, cash=0):
    return engine.observe(date.fromisoformat(day), invested=Decimal(str(invested)), units=Decimal(str(units)),
        price=Decimal(str(price)), cash=Decimal(str(cash)))


def test_bear_market_rebounds_have_multiple_profitable_windows_and_can_end_in_loss():
    engine = tracker()
    for day, price in [("2026-01-05", 10), ("2026-01-06", 8), ("2026-01-07", 10.5),
        ("2026-01-09", 11), ("2026-01-12", 9), ("2026-01-14", 10.1), ("2026-01-16", 9)]:
        quote(engine, day, price)
    summary = engine.summary(date(2026, 1, 16))
    assert summary["profitable_window_count"] == summary["rebound_window_count"] == 2
    assert summary["profitable_exit_days"] == 7
    assert summary["longest_profitable_window_days"] == 5
    assert summary["first_profitable_exit"]["date"] == summary["first_rebound_exit"]["date"] == "2026-01-07"
    assert summary["first_rebound_exit"]["net_profit"] == 50
    assert summary["best_exit"]["date"] == "2026-01-09"
    assert summary["best_exit"]["net_return_pct"] == 10
    assert summary["ended_in_loss_after_profit"] is True
    windows = engine.details(date(2026, 1, 16))
    assert [(w["start_date"], w["end_date"], w["days"], w["closed_on"]) for w in windows] == [
        ("2026-01-07", "2026-01-11", 5, "2026-01-12"), ("2026-01-14", "2026-01-15", 2, "2026-01-16")]
    assert windows[0]["last_profitable_date"] == "2026-01-09"  # 周末不伪造成可成交日。
    assert summary == engine.summary(date(2026, 1, 16))


def test_gross_profit_is_not_a_profitable_exit_after_fees_and_slippage():
    engine = tracker(fee_rate_bps=10, minimum_fee=5, slippage_bps=10)
    first = quote(engine, "2026-01-05", 10.04)
    assert first["gross_profit"] == 4
    assert first["estimated_sell_fee"] == 5
    assert first["estimated_slippage_cost"] == 1
    assert first["net_profit"] == -2
    assert engine.summary(date(2026, 1, 5))["profitable_window_count"] == 0
    second = quote(engine, "2026-01-06", 10.2)
    assert second["estimated_exit_value"] == 1013.98
    assert second["net_profit"] == 13.98
    assert engine.summary(date(2026, 1, 6))["first_rebound_exit"] == second


def test_no_funding_and_cash_without_shares_do_not_invent_sell_fees():
    engine = tracker(minimum_fee=5)
    assert quote(engine, "2026-01-05", 10, invested=0, units=0) is None
    assert engine.summary(date(2026, 1, 5))["latest_exit"] is None
    point = quote(engine, "2026-01-06", 10, invested=500, units=0, cash=500)
    assert point["estimated_sell_fee"] == point["net_profit"] == 0
    assert engine.details(date(2026, 1, 6)) == []


def test_flat_closes_a_window_and_ongoing_windows_include_the_last_observation():
    engine = tracker()
    quote(engine, "2026-01-05", 11)
    quote(engine, "2026-01-06", 10)
    quote(engine, "2026-01-07", 12)
    summary = engine.summary(date(2026, 1, 7))
    assert summary["profitable_window_count"] == 2
    assert summary["rebound_window_count"] == 0
    assert summary["profitable_exit_days"] == 2
    assert summary["ended_in_loss_after_profit"] is False
    assert engine.details(date(2026, 1, 7))[-1]["ongoing"] is True
    assert engine.details(date(2026, 1, 7))[-1]["days"] == 1


@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_all_algorithms_share_summary_and_details_and_use_only_capital_up_to_the_exit_day(mode):
    start = date(2026, 1, 5)
    days = [start + timedelta(days=i) for i in range(45) if (start + timedelta(days=i)).weekday() < 5]
    target = [(start - timedelta(days=3), 10), *[(day, (8, 9, 12, 11, 7)[i % 5]) for i, day in enumerate(days)]]
    reference = [(start + timedelta(days=i), 10) for i in range(-400, 45)]
    config = DcaSettings(start, days[-1], investment_mode=mode, base_amount=1000, base_quantity=100,
        fee_rate_bps=3, minimum_fee=5, slippage_bps=10)
    rule = BuyOrderRule("US", 1, 1, None, "test", "")
    options = dict(order_rule=rule, trading_volumes={day: 100000 for day in days},
        corporate_actions=[(days[12], "dividend", .1), (days[20], "split", 2)])
    all_results = compare_dca(target, reference, config, **options)
    for row in all_results["strategies"]:
        detail = calculate_dca_details(target, reference, config, row["strategy"], **options)
        assert row == detail["result"]
        summary = row["exit_analysis"]
        assert summary["profitable_window_count"] == len(detail["account_history"]["exit_windows"])
        assert summary["first_profitable_exit"] is not None
        for point in detail["equity_curve"]:
            exit_quote = point["exit_estimate"]
            if not point["invested_amount"]:
                assert exit_quote is None
                continue
            assert exit_quote["invested_amount"] == point["invested_amount"]
            assert exit_quote["net_profit"] == pytest.approx(round(exit_quote["estimated_exit_value"] - point["invested_amount"], 2))
            if mode == "ideal_amount":
                assert exit_quote["estimated_sell_fee"] == exit_quote["estimated_slippage_cost"] == 0
        first = summary["first_profitable_exit"]
        truncated = calculate_dca_details(target, reference, replace(config, end_date=date.fromisoformat(first["date"])), row["strategy"], **options)
        assert truncated["result"]["exit_analysis"]["latest_exit"] == first
        assert first["invested_amount"] < row["invested_amount"]
