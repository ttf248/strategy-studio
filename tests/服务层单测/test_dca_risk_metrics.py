from datetime import date, timedelta
from decimal import Decimal
from math import isclose, sqrt

from strategy_studio.domains.dca.engine import DcaSettings, compare_dca
from strategy_studio.domains.dca.risk import DcaRiskTracker, SQRT_252
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("US", 1, 1, None, "test", "https://example.com")


def test_risk_tracker_exact_volatility_sharpe_sortino_calmar_and_ulcer():
    tracker = DcaRiskTracker(risk_free_rate_pct=0.0, keep_tail=True)
    # 构造 6 个连续交易日净值：1.0 -> 1.02 (+2%) -> 0.969 (-5%) -> 0.99807 (+3%) -> 0.9581472 (-4%) -> 1.05396192 (+10%)
    start = date(2025, 1, 1)
    returns = [0.02, -0.05, 0.03, -0.04, 0.10]
    nav = Decimal("1.0")
    tracker.observe(start, invested=Decimal("1000"), nav=nav)
    for idx, r in enumerate(returns, start=1):
        nav = nav * (Decimal("1") + Decimal(str(r)))
        tracker.observe(start + timedelta(days=idx), invested=Decimal("1000"), nav=nav)

    snap = tracker.snapshot()
    assert snap is not None
    assert snap["trading_days"] == 5
    mean_r = sum(returns) / 5
    std_r = sqrt(sum((r - mean_r) ** 2 for r in returns) / 4)
    down_r = sqrt(sum(min(0.0, r) ** 2 for r in returns) / 5)

    assert isclose(snap["annualized_volatility_pct"], std_r * SQRT_252 * 100, rel_tol=1e-4)
    assert isclose(snap["downside_volatility_pct"], down_r * SQRT_252 * 100, rel_tol=1e-4)
    assert isclose(snap["sharpe_ratio"], mean_r / std_r * SQRT_252, rel_tol=1e-4)
    assert isclose(snap["sortino_ratio"], mean_r / down_r * SQRT_252, rel_tol=1e-4)
    assert snap["positive_day_ratio_pct"] == 60.0
    assert isclose(snap["max_daily_gain_pct"], 10.0, abs_tol=1e-4)
    assert isclose(snap["max_daily_loss_pct"], -5.0, abs_tol=1e-4)
    # 5% 左尾在 5 个样本里取最差 1 天（-5%）
    assert isclose(snap["var_95_pct"], 5.0, abs_tol=1e-4)
    assert isclose(snap["cvar_95_pct"], 5.0, abs_tol=1e-4)
    assert snap["cvar_95_pct"] >= snap["var_95_pct"]
    assert snap["ulcer_index"] > 0
    assert snap["calmar_ratio"] is not None and snap["calmar_ratio"] > 0
    # 峰值在 day 1 (1.02)，最终在 day 5 (1.0539...) 修复 -> 4 天
    assert snap["max_drawdown_recovery_days"] == 4


def test_risk_tracker_flat_nav_and_empty_state():
    empty = DcaRiskTracker()
    assert empty.snapshot() is None

    flat = DcaRiskTracker()
    for i in range(10):
        flat.observe(date(2025, 1, 1) + timedelta(days=i), invested=Decimal("1000"), nav=Decimal("1.0"))
    snap = flat.snapshot()
    assert snap is not None
    assert snap["annualized_volatility_pct"] == 0.0
    assert snap["downside_volatility_pct"] == 0.0
    assert snap["sharpe_ratio"] is None
    assert snap["sortino_ratio"] is None
    assert snap["calmar_ratio"] is None
    assert snap["ulcer_index"] == 0.0
    assert snap["var_95_pct"] == 0.0
    assert snap["cvar_95_pct"] == 0.0


def test_compare_dca_outputs_risk_metrics_for_all_strategies():
    start = date(2024, 1, 2)
    rows = []
    price = 100.0
    for i in range(40):
        day = start + timedelta(days=i)
        if day.weekday() >= 5:
            continue
        price = price * (1.015 if i % 3 != 0 else 0.98)
        rows.append((day, round(price, 4)))
    settings = DcaSettings(
        start_date=rows[0][0],
        end_date=rows[-1][0],
        investment_mode="ideal_amount",
        base_amount=1000,
        weekdays=(1, 3, 5),
    )
    payload = compare_dca(rows, rows, settings, order_rule=RULE)
    fixed = next(row for row in payload["strategies"] if row["strategy"] == "fixed")
    assert fixed["status"] == "ok"
    rm = fixed["risk_metrics"]
    assert rm is not None
    assert rm["trading_days"] > 10
    assert rm["annualized_volatility_pct"] > 0
    assert rm["downside_volatility_pct"] > 0
    assert rm["var_95_pct"] is not None
    assert rm["cvar_95_pct"] is not None and rm["cvar_95_pct"] >= rm["var_95_pct"]
    assert rm["ulcer_index"] >= 0
