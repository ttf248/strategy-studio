from __future__ import annotations

'回测报告指标与明细组装，不负责队列或数据库写入。'

from datetime import datetime
import math
from pathlib import Path
import pandas as pd

def _to_jsonable(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if hasattr(value, "item"):
        return _to_jsonable(value.item())
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if pd.isna(value):
        return None
    return value

def _finite_float(value: object, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number

def _finite_int(value: object, default: int = 0) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return int(number)

def _number_metric(metrics: dict[str, object], *keys: str, default: float = 0.0) -> float:
    for key in keys:
        value = metrics.get(key)
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if pd.notna(number):
            return number
    return default

def _optional_number_metric(metrics: dict[str, object], *keys: str) -> float | None:
    for key in keys:
        value = metrics.get(key)
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if pd.notna(number):
            return number
    return None

def _merge_missing_metric(target: dict[str, object], key: str, value: object) -> None:
    if key in target or value is None:
        return
    if isinstance(value, float) and not pd.notna(value):
        return
    target[key] = value

def _normalize_validation_metric_aliases(
    validation_summary: dict[str, object],
    derived_metrics: dict[str, object] | None = None,
) -> dict[str, object]:
    """补齐报告长期消费的 validation 别名，不覆盖策略已经显式输出的值。"""

    payload = dict(validation_summary)
    for key, value in (derived_metrics or {}).items():
        _merge_missing_metric(payload, key, value)

    _merge_missing_metric(payload, "AnnualVolatilityPct", payload.get("VolatilityPct"))
    _merge_missing_metric(payload, "VolatilityPct", payload.get("AnnualVolatilityPct"))
    _merge_missing_metric(payload, "TradeCount", payload.get("ClosedTrades"))
    _merge_missing_metric(payload, "AvgHoldBars", payload.get("AverageHoldBars"))
    _merge_missing_metric(payload, "AverageHoldBars", payload.get("AvgHoldBars"))
    _merge_missing_metric(payload, "DrawdownDurationBars", payload.get("MaxDrawdownBars"))
    _merge_missing_metric(payload, "DrawdownDurationDays", payload.get("MaxDrawdownDays"))
    return payload

def _build_standard_report_metrics(
    *,
    optimization_summary: dict[str, object],
    validation_summary: dict[str, object],
    artifacts: dict[str, object],
) -> dict[str, object]:
    """把策略原始 summary 归一成报告稳定分组，旧字段继续保留。"""

    validation_summary = _normalize_validation_metric_aliases(validation_summary)
    net_return = _number_metric(validation_summary, "NetReturnPct", "ReturnPct")
    annual_return = _number_metric(validation_summary, "AnnualReturnPct")
    benchmark_return = _number_metric(validation_summary, "BuyHoldReturnPct", "BenchmarkReturnPct")
    max_drawdown = _number_metric(validation_summary, "MaxDrawdownPct")
    volatility = _number_metric(validation_summary, "AnnualVolatilityPct", "VolatilityPct")
    closed_trades = int(_number_metric(validation_summary, "ClosedTrades", default=0.0))
    fee = _number_metric(validation_summary, "TransactionCost", "Commission", default=0.0)
    slippage = _number_metric(validation_summary, "SlippageCost", default=0.0)
    total_capital = _number_metric(validation_summary, "TotalCapital", default=200000.0)
    final_equity = validation_summary.get("FinalEquity")
    final_equity_val = float(final_equity) if final_equity is not None else None
    net_pnl_val = round(final_equity_val - total_capital, 2) if final_equity_val is not None else None
    original_currency = str(artifacts.get("report_currency") or artifacts.get("market_data_currency") or "")
    drawdown_duration_bars = _optional_number_metric(validation_summary, "DrawdownDurationBars", "MaxDrawdownBars")
    return {
        "optimization": _to_jsonable(optimization_summary),
        "validation": _to_jsonable(validation_summary),
        "performance": {
            "cumulative_return_pct": net_return,
            "annual_return_pct": annual_return,
            "benchmark_return_pct": benchmark_return,
            "excess_return_pct": net_return - benchmark_return,
            "original_currency_return_pct": net_return,
            "cny_return_pct": None,
            "original_currency": original_currency,
            "converted_currency": "CNY" if original_currency and original_currency.upper() != "CNY" else original_currency,
            "total_capital": total_capital,
            "final_equity": final_equity_val,
            "net_pnl": net_pnl_val,
        },
        "risk": {
            "max_drawdown_pct": max_drawdown,
            "max_drawdown_amount": round(total_capital * max_drawdown / 100, 2),
            "annual_volatility_pct": volatility,
            "downside_volatility_pct": None,
            "drawdown_duration_bars": drawdown_duration_bars,
            "drawdown_duration_days": _optional_number_metric(validation_summary, "DrawdownDurationDays", "MaxDrawdownDays"),
        },
        "risk_adjusted": {
            "sharpe_ratio": _number_metric(validation_summary, "SharpeRatio", "Sharpe", default=0.0),
            "sortino_ratio": _number_metric(validation_summary, "SortinoRatio", "Sortino", default=0.0),
            "calmar_ratio": _number_metric(validation_summary, "CalmarRatio", "Calmar", default=0.0),
        },
        "trade_quality": {
            "win_rate_pct": _number_metric(validation_summary, "WinRatePct"),
            "profit_loss_ratio": _number_metric(validation_summary, "ProfitLossRatio", "ProfitFactor"),
            "average_hold_bars": _number_metric(validation_summary, "AvgHoldBars", "AverageHoldBars"),
            "turnover_pct": _number_metric(validation_summary, "TurnoverPct"),
            "trade_count": closed_trades,
            "transaction_cost": fee,
            "slippage_cost": slippage,
            "average_win_amount": _number_metric(validation_summary, "AvgWinAmount", "AverageWinAmount"),
            "average_loss_amount": _number_metric(validation_summary, "AvgLossAmount", "AverageLossAmount"),
            "gross_profit": _number_metric(validation_summary, "GrossProfit"),
            "gross_loss": _number_metric(validation_summary, "GrossLoss"),
            "profit_factor": _number_metric(validation_summary, "ProfitFactor"),
        },
        "capital": {
            "total_capital": total_capital,
            "final_equity": final_equity_val,
            "net_pnl": net_pnl_val,
            "position_sizing_kind": str(validation_summary.get("PositionSizingKind") or "full"),
            "risk_per_trade_pct": validation_summary.get("RiskPerTradePct"),
        },
        "explainability": {
            "indicator_specs": [],
            "uses_fx": False,
            "uses_rates": False,
            "macro_series_used": [],
            "sample_split": {
                "validation_start": artifacts.get("validation_start") or "",
                "validation_end": artifacts.get("validation_end") or "",
                "in_sample_window": artifacts.get("in_sample_window") or {},
            },
            "parameter_search_summary": {
                "best_score": _number_metric(optimization_summary, "Score", "RobustScore"),
                "walk_forward_window_count": int(_number_metric(optimization_summary, "WalkForwardWindowCount", default=0.0)),
            },
            "signal": {
                "signal_key": artifacts.get("signal_key") or "",
                "display_name": artifacts.get("signal_display_name") or "",
                "entry_event_types": artifacts.get("entry_event_types") or [],
                "exit_event_types": artifacts.get("exit_event_types") or [],
                "event_count": artifacts.get("signal_event_count") or 0,
            },
        },
        # 子任务 1：窗口级"持仓期峰值 / 谷值"过程指标，挂在 ``extra``
        # 分组避免污染主分组。前端窗口表 / 解读表 / 数据访问层
        # （``data_access.get_report_window_context``）都从这里读。
        "extra": {
            "price_basis": validation_summary.get("PriceBasis"),
            "execution_timing": validation_summary.get("ExecutionTiming"),
            "accounting_model": validation_summary.get("AccountingModel"),
            "peak_equity_in_window": validation_summary.get("PeakEquityInWindow"),
            "trough_equity_in_window": validation_summary.get("TroughEquityInWindow"),
            "peak_return_pct_in_window": validation_summary.get("PeakReturnPctInWindow"),
            "trough_return_pct_in_window": validation_summary.get("TroughReturnPctInWindow"),
            "peak_bar_time_in_window": validation_summary.get("PeakBarTimeInWindow"),
            "trough_bar_time_in_window": validation_summary.get("TroughBarTimeInWindow"),
        },
    }

def _build_equity_rows(run_result: dict[str, object]) -> list[dict[str, object]]:
    curve = run_result["equity_curve"].copy().reset_index()
    if curve.empty:
        return []
    date_column = curve.columns[0]
    curve.rename(columns={date_column: "curve_time"}, inplace=True)
    curve["curve_time"] = pd.to_datetime(curve["curve_time"])
    capital = float(run_result["summary"].get("TotalCapital", 200000.0))
    curve["return_pct"] = (curve["Equity"] / capital - 1) * 100
    curve["drawdown_pct"] = curve["DrawdownPct"] * 100
    return [
        {
            "curve_time": row["curve_time"].to_pydatetime(),
            "equity": float(row["Equity"]),
            "drawdown_pct": float(row["drawdown_pct"]),
            "return_pct": float(row["return_pct"]),
        }
        for row in curve.to_dict(orient="records")
    ]

def _build_trade_rows(run_result: dict[str, object]) -> list[dict[str, object]]:
    """构建交易明细行，包含逐笔盈亏与累计指标。

    每笔交易的 pnl 取自策略引擎的 PnL 列；累计指标按时间顺序滚动求和，
    用于前端交易明细表展示"当前交易后总体盈亏"和"累计收益率"。

    返回的每行包含：
    - 本笔盈亏字段（pnl、cumulative_pnl、cumulative_return_pct）
    - "本次交易后"的回撤和滚动夏普（drawdown_at_trade_pct、rolling_sharpe_at_trade），
      直接读自 equity_curve 在该 ExitTime 时刻的值，便于报告里展示"每笔平仓后
      的最大回撤"和"截至该笔的滚动夏普"走势。
    """
    trades = run_result["trades"].copy()
    if trades.empty:
        return []
    trade_time_column = "ExitTime" if "ExitTime" in trades.columns else trades.columns[0]
    capital = float(run_result["summary"].get("TotalCapital", 200000.0))

    drawdown_at, sharpe_at = _build_per_trade_lookups(run_result)

    # 按时间排序后计算累计指标，然后再转为原始顺序的行列表
    records = trades.to_dict(orient="records")
    indexed = []
    for idx, row in enumerate(records):
        trade_time = pd.to_datetime(row.get(trade_time_column))
        indexed.append((idx, trade_time, row))
    indexed.sort(key=lambda t: t[1])

    cum_pnl = 0.0
    rows_by_index: dict[int, dict[str, object]] = {}
    for seq, (idx, trade_time, row) in enumerate(indexed):
        size = _finite_int(row.get("Size", row.get("Quantity", 0)), default=0)
        exit_price = _finite_float(row.get("ExitPrice", row.get("Price", row.get("Close", 0.0))), default=0.0)
        amount = abs(size) * exit_price
        fee = _finite_float(row.get("Commission", 0.0), default=0.0)
        slippage_cost = _finite_float(row.get("SlippageCost", 0.0), default=0.0)
        pnl_raw = row.get("PnL")
        pnl_val: float | None = None
        if pnl_raw is not None:
            try:
                pnl_candidate = float(pnl_raw)
                if math.isfinite(pnl_candidate):
                    pnl_val = pnl_candidate
            except (TypeError, ValueError):
                pass
        cum_pnl = cum_pnl + (pnl_val if pnl_val is not None else 0.0)
        cum_return = (cum_pnl / capital * 100) if capital > 0 else 0.0
        trade_time_norm = _normalize_trade_time(trade_time)
        dd_fraction = drawdown_at.get(trade_time_norm)
        rolling_sharpe = sharpe_at.get(trade_time_norm)
        rows_by_index[idx] = {
            "trade_time": trade_time.to_pydatetime(),
            "side": "sell" if size >= 0 else "buy",
            "price": exit_price,
            "quantity": abs(size),
            "amount": amount,
            "fee": fee,
            "slippage_cost": slippage_cost,
            "trade_type": str(row.get("Tag", row.get("TradeType", "closed_trade"))),
            "note": str(row.get("PnL", "")),
            "pnl": pnl_val,
            "cumulative_pnl": round(cum_pnl, 2),
            "cumulative_return_pct": round(cum_return, 4),
            "drawdown_at_trade_pct": round(dd_fraction * 100, 4) if dd_fraction is not None else None,
            "rolling_sharpe_at_trade": round(rolling_sharpe, 4) if rolling_sharpe is not None else None,
            # 子任务 1：透传"持仓期峰值 / 谷值"过程指标。这 7 字段由
            # ``run_signal_event_backtest`` 在 _sell 时写入 trade_rows，
            # 命名采用驼峰式（与引擎一致），DB 落库时通过 ORM 列透传。
            "peak_equity_in_position": _finite_float(row.get("PeakEquityInPosition"), default=0.0),
            "trough_equity_in_position": _finite_float(row.get("TroughEquityInPosition"), default=0.0),
            "peak_return_pct_in_position": _finite_float(row.get("PeakReturnPctInPosition"), default=0.0),
            "trough_return_pct_in_position": _finite_float(row.get("TroughReturnPctInPosition"), default=0.0),
            "peak_floating_pnl": _finite_float(row.get("PeakFloatingPnl"), default=0.0),
            "peak_bar_time_in_position": _format_optional_timestamp(row.get("PeakBarTimeInPosition")),
            "trough_bar_time_in_position": _format_optional_timestamp(row.get("TroughBarTimeInPosition")),
        }
    return [rows_by_index[i] for i in range(len(records))]

def _format_optional_timestamp(value: object) -> datetime | None:
    """把引擎层写入的 ``pd.Timestamp`` / ``datetime`` / ``None`` 统一成
    ``datetime`` 或 ``None``，便于 SQLAlchemy 直接写库。"""

    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    try:
        return pd.Timestamp(value).to_pydatetime()
    except (TypeError, ValueError):
        return None

def _normalize_trade_time(value: pd.Timestamp | datetime) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    return ts

def _build_per_trade_lookups(
    run_result: dict[str, object],
) -> tuple[dict[pd.Timestamp, float], dict[pd.Timestamp, float]]:
    """根据 equity_curve 构造按 timestamp 查的逐笔辅助表。

    - drawdown_at[ts]: 该时刻相对历史峰值的回撤（分数，0..1）
    - sharpe_at[ts]: 截至该时刻、按日收益滚动计算的年化夏普（与 summary 保持同一公式
      ``mean / std * sqrt(252)``，便于对照整体 SharpeRatio）
    """

    drawdown_at: dict[pd.Timestamp, float] = {}
    sharpe_at: dict[pd.Timestamp, float] = {}
    equity_curve = run_result.get("equity_curve")
    if equity_curve is None or not isinstance(equity_curve, pd.DataFrame) or equity_curve.empty:
        return drawdown_at, sharpe_at

    if "DrawdownPct" in equity_curve.columns:
        dd_series = pd.to_numeric(equity_curve["DrawdownPct"], errors="coerce").fillna(0.0)
        for ts, value in dd_series.items():
            drawdown_at[_normalize_trade_time(ts)] = float(value)

    if "Equity" in equity_curve.columns:
        equity = pd.to_numeric(equity_curve["Equity"], errors="coerce")
        returns = equity.pct_change().dropna()
        if not returns.empty:
            cum_sum = returns.cumsum()
            cum_sum_sq = (returns ** 2).cumsum()
            count = pd.Series(range(1, len(returns) + 1), index=returns.index, dtype=float)
            mean = cum_sum / count
            var = (cum_sum_sq / count) - (mean ** 2)
            var = var.clip(lower=0.0)
            std = var.pow(0.5)
            sharpe_series = mean.div(std.replace(0, float("nan"))) * math.sqrt(252)
            sharpe_series = sharpe_series.replace([float("inf"), float("-inf")], 0.0).fillna(0.0)
            for ts, value in sharpe_series.items():
                sharpe_at[_normalize_trade_time(ts)] = float(value)

    return drawdown_at, sharpe_at

def _build_event_rows(run_result: dict[str, object]) -> list[dict[str, object]]:
    events = run_result["events"].copy()
    if events.empty:
        return []
    rows: list[dict[str, object]] = []
    for item in events.to_dict(orient="records"):
        event_time = pd.to_datetime(item.get("Date"))
        rows.append(
            {
                "event_time": event_time.to_pydatetime(),
                "event_type": str(item.get("EventType", "event")),
                "price": _finite_float(item.get("Price", 0.0), default=0.0),
                "payload_json": _to_jsonable(item),
            }
        )
    return rows
