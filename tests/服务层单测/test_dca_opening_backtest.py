from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from strategy_studio.api.routes.dca import market_router as router
from strategy_studio.domains.dca.engine import (
    DcaOpeningInput,
    DcaSettings,
    calculate_dca_details,
    compare_dca,
)
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("US", 1, 1, None, "test", "https://example.com")


def _build_v_shape_rows():
    # 先跌后涨的真实 V 形价格序列：起点前 100 -> 探底 70 -> 反弹至 115（中途 105 左右补仓策略先回本，旧仓需涨回 125 才回本）
    start = date(2024, 1, 1)
    prices = [
        100.0, 96.0, 90.0, 82.0, 75.0, 70.0, 72.0, 78.0, 85.0, 92.0,
        98.0, 102.0, 108.0, 112.0, 118.0, 122.0, 126.0, 128.0,
    ]
    rows = []
    day = start
    for price in prices:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        rows.append((day, price))
        day += timedelta(days=1)
    return rows


def test_historical_backtest_with_amount_and_return_opening_recovers_faster_than_hold():
    rows = _build_v_shape_rows()
    # 起点锚定价 100，假设已有持仓 8000 元、当前浮亏 -20%（折算成本 10000 元、80 股，原成本均价 125）
    opening = DcaOpeningInput(holding_amount=Decimal("8000"), holding_return_pct=Decimal("-20"))
    settings = DcaSettings(
        start_date=rows[1][0],
        end_date=rows[-1][0],
        investment_mode="ideal_amount",
        base_amount=2000,
        weekdays=(1, 2, 3, 4, 5),
    )
    payload = compare_dca(rows, rows, settings, order_rule=RULE, opening_input=opening)
    assert payload["opening_position"]["cost"] == 10000.0
    assert payload["opening_position"]["units"] == 80.0
    assert payload["opening_position"]["profit"] == -2000.0
    hold = payload["hold_only_benchmark"]
    assert hold["initial_underwater"] is True
    assert hold["recovered"] is True
    assert hold["recovery_date"] == rows[16][0].isoformat()  # 价格涨至 126 > 125 才回本

    fixed = next(row for row in payload["strategies"] if row["strategy"] == "fixed")
    assert fixed["status"] == "ok"
    rec = fixed["recovery_summary"]
    assert rec["initial_underwater"] is True
    assert rec["recovered"] is True
    assert rec["recovery_days"] < hold["recovery_days"]
    assert rec["recovery_days_saved_vs_hold"] > 0
    assert rec["excess_profit_vs_hold"] > 0
    assert fixed["risk_metrics"] is not None
    assert fixed["performance_summary"] is not None


def test_historical_backtest_with_cost_and_units_opening_and_details():
    rows = _build_v_shape_rows()
    opening = DcaOpeningInput(cost=Decimal("10000"), units=Decimal("80"))
    settings = DcaSettings(
        start_date=rows[1][0],
        end_date=rows[-1][0],
        investment_mode="ideal_amount",
        base_amount=1000,
        weekdays=(1, 3, 5),
    )
    detail = calculate_dca_details(rows, rows, settings, "fixed", order_rule=RULE, opening_input=opening)
    assert detail["opening_position"]["cost"] == 10000.0
    assert detail["opening_position"]["units"] == 80.0
    assert detail["result"]["recovery_summary"]["recovered"] is True
    assert len(detail["equity_curve"]) == len(rows) - 1
    assert "total_profit" in detail["equity_curve"][-1]


def test_opening_api_validation_and_passthrough():
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    base = {"symbol": "SPY", "start_date": "2024-01-02", "end_date": "2024-06-01"}

    with patch("strategy_studio.api.routes.dca.get_dca_comparison", return_value={"strategies": []}) as mock_cmp:
        resp = client.post("/api/market-data/dca-comparison", json={**base, "opening_amount": 50000, "opening_return_pct": -15})
        assert resp.status_code == 200
        passed = mock_cmp.call_args.kwargs["opening_input"]
        assert passed == DcaOpeningInput(holding_amount=Decimal("50000"), holding_return_pct=Decimal("-15"))

    for bad in (
        {"opening_amount": 50000},
        {"opening_return_pct": -15},
        {"opening_cost": 10000},
        {"opening_amount": 50000, "opening_return_pct": -100},
        {"opening_amount": 50000, "opening_return_pct": -10, "opening_cost": 10000, "opening_units": 100},
    ):
        assert client.post("/api/market-data/dca-comparison", json={**base, **bad}).status_code == 422
