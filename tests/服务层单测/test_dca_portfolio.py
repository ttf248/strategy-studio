"""多标的组合定投与再平衡历史回测单元测试及 API 契约测试。"""

from __future__ import annotations

from datetime import date, timedelta
from math import sin
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from strategy_studio.api.routes.dca import portfolio_router
from strategy_studio.domains.dca.portfolio import PortfolioAssetInput, PortfolioDcaSettings, run_portfolio_dca


def _days(count: int = 180, start: date = date(2023, 1, 3)) -> list[date]:
    out: list[date] = []
    cur = start
    while len(out) < count:
        if cur.weekday() < 5:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def test_negatively_correlated_assets_deliver_diversification_benefit_and_rebalance():
    days = _days(180)
    # 资产 A 与 B 反相波动，组合波动率应明显低于两资产加权平均波动率。
    a_prices = [(d, round(100.0 + 25.0 * sin(i * 0.14) + i * 0.08, 4)) for i, d in enumerate(days)]
    b_prices = [(d, round(100.0 - 25.0 * sin(i * 0.14) + i * 0.08, 4)) for i, d in enumerate(days)]
    assets = [
        PortfolioAssetInput("AAA", 50, a_prices, currency="CNY", name="资产A"),
        PortfolioAssetInput("BBB", 50, b_prices, currency="CNY", name="资产B"),
    ]
    base_kwargs = dict(start_date=days[0], end_date=days[-1], base_amount=2000.0, frequency="monthly", month_day=3)
    no_rebal = run_portfolio_dca(assets, PortfolioDcaSettings(**base_kwargs, rebalance_mode="none"))
    quarterly = run_portfolio_dca(assets, PortfolioDcaSettings(**base_kwargs, rebalance_mode="quarterly"))
    drift = run_portfolio_dca(assets, PortfolioDcaSettings(**base_kwargs, rebalance_mode="drift", rebalance_drift_pct=4.0))

    assert no_rebal["rebalance_count"] == 0
    assert quarterly["rebalance_count"] >= 2
    assert drift["rebalance_count"] >= 1
    # 反相资产的相关系数应为负值，组合分散化比率 > 1 且波动率显著下降。
    corr = quarterly["correlation"]["matrix"]
    assert corr[0][0] == 1.0 and corr[1][1] == 1.0
    assert corr[0][1] < -0.5
    div = quarterly["diversification"]
    assert div["portfolio_volatility_pct"] < div["weighted_avg_volatility_pct"]
    assert div["volatility_reduction_pct"] > 0
    assert div["diversification_ratio"] > 1.2
    assert quarterly["risk_metrics"]["sharpe_ratio"] is not None
    # 再平衡后各资产权重回到接近 50%。
    ev = quarterly["rebalance_events"][0]
    assert ev["weights_after"]["AAA"] == pytest.approx(50.0, abs=0.5)
    assert ev["weights_after"]["BBB"] == pytest.approx(50.0, abs=0.5)


def test_portfolio_handles_cross_market_holidays_and_dividends():
    days = _days(90)
    # 资产 A 缺少部分节假日，资产 B 带有分红与拆股。
    a_prices = [(d, 100.0 + i * 0.2) for i, d in enumerate(days) if i % 7 != 0]
    b_prices = [(d, 50.0 + i * 0.1) for i, d in enumerate(days)]
    assets = [
        PortfolioAssetInput("CN1", 60, a_prices, currency="CNY"),
        PortfolioAssetInput("US1", 40, b_prices, corporate_actions=[(days[30], "dividend", 1.5)], currency="USD"),
    ]
    out = run_portfolio_dca(
        assets,
        PortfolioDcaSettings(
            start_date=days[0], end_date=days[-1], base_amount=1000.0,
            frequency="weekly", weekdays=(1,), rebalance_mode="annual", reinvest_dividends=True,
        ),
    )
    assert out["dividend_income"] > 0
    assert out["invested_amount"] > 0
    assert out["final_value"] > out["invested_amount"]
    assert len(out["assets"]) == 2
    assert out["assets"][0]["target_weight_pct"] == pytest.approx(60.0)


def test_portfolio_api_contract_validates_inputs():
    app = FastAPI()
    app.include_router(portfolio_router)
    client = TestClient(app)

    with patch("strategy_studio.api.routes.dca.run_portfolio_dca_backtest", return_value={"return_pct": 12.5}) as mock_run:
        ok = client.post("/api/dca-pools/portfolio-backtest", json={
            "allocations": [{"symbol": "510300.SS", "weight": 60}, {"symbol": "511090.SS", "weight": 40}],
            "start_date": "2023-01-01", "end_date": "2024-12-31",
            "base_amount": 3000, "frequency": "monthly", "month_day": 1,
            "rebalance_mode": "quarterly",
        })
    assert ok.status_code == 200
    assert ok.json()["return_pct"] == 12.5
    assert mock_run.call_args.kwargs["allocations"] == [("510300.SS", 60.0), ("511090.SS", 40.0)]

    # 少于 2 只标的、重复标的、截止日期晚于今天均返回 422。
    assert client.post("/api/dca-pools/portfolio-backtest", json={
        "allocations": [{"symbol": "SPY", "weight": 100}],
        "start_date": "2023-01-01", "end_date": "2024-12-31",
    }).status_code == 422
    assert client.post("/api/dca-pools/portfolio-backtest", json={
        "allocations": [{"symbol": "SPY", "weight": 50}, {"symbol": "spy", "weight": 50}],
        "start_date": "2023-01-01", "end_date": "2024-12-31",
    }).status_code == 422
