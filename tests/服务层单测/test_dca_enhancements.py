"""定投引擎增强单测：止盈落袋、红利再投资、无风险利率、本金上限与一次性投入对照。"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from strategy_studio.api.routes.dca import market_router as router
from strategy_studio.domains.dca.engine import DcaSettings, calculate_dca_details, compare_dca
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("US", 1, 1, None, "test", "")
CN_RULE = BuyOrderRule("CN", 100, 100, 1_000_000, "test", "")


def _trading_days(n: int, start: date = date(2024, 1, 2)) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def test_target_return_take_profit_harvests_and_restarts_cycle():
    days = _trading_days(25)
    # 前10天稳步在10元建仓，第12天涨到13元触发+20%止盈，随后跌回8元继续定投。
    prices = [10.0] * 10 + [11.5, 13.0, 13.0] + [8.0] * 12
    target = list(zip(days, prices))
    base_settings = DcaSettings(
        days[0], days[-1], investment_mode="ideal_amount", base_amount=1000,
        frequency="weekly", weekdays=(1,),
    )
    tp_settings = DcaSettings(
        days[0], days[-1], investment_mode="ideal_amount", base_amount=1000,
        frequency="weekly", weekdays=(1,),
        take_profit_mode="target_return", take_profit_pct=20.0, take_profit_sell_ratio_pct=100.0,
    )
    plain = calculate_dca_details(target, [], base_settings, "fixed", order_rule=RULE)
    harvest = calculate_dca_details(target, [], tp_settings, "fixed", order_rule=RULE)
    assert harvest["result"]["take_profit_count"] >= 1
    assert harvest["result"]["harvested_cash"] > 0
    assert harvest["result"]["realized_profit"] > 0
    assert len(harvest["take_profit_events"]) == harvest["result"]["take_profit_count"]
    # 高点落袋后再跌回8元，止盈方案期末资产显著高于死拿。
    assert harvest["result"]["final_value"] > plain["result"]["final_value"]


def test_partial_take_profit_keeps_remaining_units_and_scales_cost():
    days = _trading_days(15)
    prices = [10.0] * 4 + [13.0] * 11
    target = list(zip(days, prices))
    settings = DcaSettings(
        days[0], days[-1], investment_mode="ideal_amount", base_amount=1000,
        frequency="monthly", month_day=2,
        take_profit_mode="target_return", take_profit_pct=20.0, take_profit_sell_ratio_pct=50.0,
    )
    detail = calculate_dca_details(target, [], settings, "fixed", order_rule=RULE)
    assert detail["result"]["take_profit_count"] >= 1
    first_event = detail["take_profit_events"][0]
    assert first_event["units_sold"] == pytest.approx(50.0, abs=1e-4)
    assert detail["result"]["units"] > 0


def test_trailing_stop_lets_winner_run_then_harvests_on_pullback():
    days = _trading_days(20)
    # 建仓价10 -> 涨到12.5(触发+20%武装) -> 继续涨到15(新高) -> 跌到13.5(回撤10% >= 8% 止盈)
    prices = [10.0] * 5 + [11.0, 12.5, 14.0, 15.0, 14.5, 13.5] + [10.0] * 9
    target = list(zip(days, prices))
    settings = DcaSettings(
        days[0], days[-1], investment_mode="ideal_amount", base_amount=1000,
        frequency="monthly", month_day=2,
        take_profit_mode="trailing_stop", take_profit_pct=20.0, trailing_drawdown_pct=8.0,
    )
    detail = calculate_dca_details(target, [], settings, "fixed", order_rule=RULE)
    assert detail["result"]["take_profit_count"] == 1
    event = detail["take_profit_events"][0]
    assert event["date"] == days[10].isoformat()
    assert event["price"] == pytest.approx(13.5)
    assert event["realized_profit"] > 300.0


def test_reinvest_dividends_compounds_units_in_rising_market():
    days = _trading_days(20)
    prices = [10.0 + i * 0.5 for i in range(20)]
    target = list(zip(days, prices))
    actions = [(days[5], "dividend", 1.0)]
    no_drip = calculate_dca_details(
        target, [],
        DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=1000, frequency="monthly", month_day=2, reinvest_dividends=False),
        "fixed", order_rule=RULE, corporate_actions=actions,
    )
    with_drip = calculate_dca_details(
        target, [],
        DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=1000, frequency="monthly", month_day=2, reinvest_dividends=True),
        "fixed", order_rule=RULE, corporate_actions=actions,
    )
    assert with_drip["result"]["units"] > no_drip["result"]["units"]
    assert with_drip["result"]["final_value"] > no_drip["result"]["final_value"]
    assert with_drip["result"]["cash_balance"] == pytest.approx(0.0, abs=0.01)


def test_risk_free_rate_reduces_sharpe_and_sortino():
    days = _trading_days(80)
    prices = [100.0 + i * 0.3 + ((-1) ** i) * 1.2 for i in range(80)]
    target = list(zip(days, prices))
    rf0 = compare_dca(target, [], DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=1000, risk_free_rate_pct=0.0), order_rule=RULE)
    rf5 = compare_dca(target, [], DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=1000, risk_free_rate_pct=5.0), order_rule=RULE)
    f0 = next(r for r in rf0["strategies"] if r["strategy"] == "fixed")["risk_metrics"]
    f5 = next(r for r in rf5["strategies"] if r["strategy"] == "fixed")["risk_metrics"]
    assert f0["sharpe_ratio"] > f5["sharpe_ratio"]
    assert f0["sortino_ratio"] > f5["sortino_ratio"]


def test_max_total_investment_caps_contributions_and_marks_reason():
    days = _trading_days(30)
    target = [(day, 10.0) for day in days]
    detail = calculate_dca_details(
        target, [],
        DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=1000,
                    frequency="weekly", weekdays=(1, 3, 5), max_total_investment=2500),
        "fixed", order_rule=RULE,
    )
    assert detail["result"]["invested_amount"] == pytest.approx(2500.0)
    assert detail["result"]["execution_reasons"].get("capital_cap", 0) >= 1
    assert any(t["reason_code"] == "capital_cap" for t in detail["transactions"])


def test_lump_sum_benchmark_and_daily_cost_curve_populated():
    days = _trading_days(40)
    # 先跌后涨微笑曲线：定投回撤更小且收益高于首日满仓。
    prices = [100.0 - i * 2.0 for i in range(20)] + [62.0 + i * 2.0 for i in range(20)]
    target = list(zip(days, prices))
    settings = DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=1000, frequency="weekly", weekdays=(1,))
    comp = compare_dca(target, [], settings, order_rule=RULE)
    ls = comp["lump_sum_benchmark"]
    assert ls is not None
    fixed = next(r for r in comp["strategies"] if r["strategy"] == "fixed")
    assert ls["invested_amount"] == pytest.approx(fixed["invested_amount"])
    assert ls["max_loss_pct"] > fixed["account_metrics"]["max_loss_pct"]
    assert ls["principal_loss_saved_pp"] > 0
    assert ls["excess_dca_return_pp"] > 0
    detail = calculate_dca_details(target, [], settings, "fixed", order_rule=RULE)
    assert all(p["average_cost"] is not None and p["break_even_price"] is not None for p in detail["equity_curve"] if p["units"] > 0)


def test_api_accepts_and_validates_new_dca_parameters():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    with patch("strategy_studio.api.routes.dca.get_dca_comparison", return_value={"strategies": []}) as mock_fn:
        ok = client.post("/api/market-data/dca-comparison", json={
            "symbol": "SPY", "start_date": "2024-01-02", "end_date": "2024-12-31",
            "reinvest_dividends": True, "risk_free_rate_pct": 3.5, "max_total_investment": 50000,
            "take_profit_mode": "trailing_stop", "take_profit_pct": 25.0,
            "trailing_drawdown_pct": 6.0, "take_profit_sell_ratio_pct": 80.0,
        })
    assert ok.status_code == 200
    passed = mock_fn.call_args.kwargs["settings"]
    assert passed.reinvest_dividends is True
    assert passed.risk_free_rate_pct == 3.5
    assert passed.max_total_investment == 50000
    assert passed.take_profit_mode == "trailing_stop"
    assert passed.take_profit_sell_ratio_pct == 80.0

    bad = client.post("/api/market-data/dca-comparison", json={
        "symbol": "SPY", "start_date": "2024-01-02", "end_date": "2024-12-31",
        "risk_free_rate_pct": 25.0,
    })
    assert bad.status_code == 422
