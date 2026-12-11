"""内存回测报告、指标和持久化输入组装。"""
from __future__ import annotations

from strategy_studio.application.tasks.report_exports import _price_frame_to_bars, _to_optional_float
from datetime import UTC, datetime
import pandas as pd
from strategy_studio.application.tasks.models import SignalBacktestTaskConfig
from strategy_studio.domains.backtests.report_payload import _build_trade_rows, _to_jsonable
from strategy_studio.core.dataframes import iter_dataframe_records, iter_dataframe_tuples

def _report_equity_curve_rows(curve_df: object, *, capital: float) -> list[dict[str, object]]:
    """把策略权益曲线 DataFrame 转成报告 JSON 行。"""

    if not isinstance(curve_df, pd.DataFrame) or curve_df.empty:
        return []
    curve = curve_df.copy().reset_index()
    if curve.columns[0] != "curve_time":
        curve.rename(columns={curve.columns[0]: "curve_time"}, inplace=True)
    curve["curve_time"] = pd.to_datetime(curve["curve_time"])
    for column in ("Equity", "DrawdownPct"):
        if column not in curve.columns:
            curve[column] = None
    rows: list[dict[str, object]] = []
    for curve_time, equity_raw, drawdown_raw in iter_dataframe_tuples(
        curve,
        ("curve_time", "Equity", "DrawdownPct"),
    ):
        equity_value = _float_or_zero(equity_raw)
        drawdown = _float_or_zero(drawdown_raw) * 100
        return_pct = (equity_value / capital - 1) * 100
        rows.append(
            {
                "curve_time": curve_time.to_pydatetime() if hasattr(curve_time, "to_pydatetime") else curve_time,
                "equity": equity_value,
                "drawdown_pct": drawdown,
                "return_pct": return_pct,
            }
        )
    return rows

def _float_or_zero(value: object) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0

def _build_in_memory_report_payload(
    *,
    task: SignalBacktestTaskConfig,
    signal_run: dict[str, object],
    snapshot,
    validation_end: str | None,
    execution_config,
    stable_hash: str,
    entry_event_types: list[str],
    exit_event_types: list[str],
    benchmarks: dict[str, dict[str, object]] | None = None,
) -> dict[str, object]:
    """把 ``run_signal_event_backtest`` 输出归一化为 ``render_report_html`` 需要的结构。"""

    summary = dict(signal_run.get("summary") or {})
    equity_curve_df = signal_run.get("equity_curve")
    trades_df = signal_run.get("trades")
    events_df = signal_run.get("events")

    total_capital = float(summary.get("TotalCapital", 200000.0))
    final_equity = summary.get("FinalEquity")
    final_equity_val = float(final_equity) if final_equity is not None else None
    net_pnl = round(final_equity_val - total_capital, 2) if final_equity_val is not None else None

    equity_curve = _report_equity_curve_rows(
        equity_curve_df,
        capital=float(summary.get("TotalCapital", 200000.0)),
    )

    trades: list[dict[str, object]] = []
    if isinstance(trades_df, pd.DataFrame) and not trades_df.empty:
        # 复用 service._build_trade_rows：把策略引擎的原始 trades + equity_curve
        # 翻译成报告需要的"trade_time / side / price / pnl / cumulative_pnl / ..."结构，
        # 并补"本次交易后回撤 / 滚动夏普"，与持久化路径保持同一份 schema。
        synthetic_run_result = {
            "trades": trades_df,
            "equity_curve": signal_run.get("equity_curve"),
            "summary": dict(signal_run.get("summary") or {}),
        }
        for row in _build_trade_rows(synthetic_run_result):
            trades.append(_to_jsonable(row))
    events = []
    if isinstance(events_df, pd.DataFrame) and not events_df.empty:
        for row in iter_dataframe_records(events_df):
            events.append(_to_jsonable(row))

    performance = {
        "cumulative_return_pct": summary.get("NetReturnPct"),
        "annual_return_pct": summary.get("AnnualReturnPct"),
        "benchmark_return_pct": summary.get("BuyHoldReturnPct"),
        "excess_return_pct": summary.get("StrategyVsBuyHold"),
        "original_currency_return_pct": summary.get("NetReturnPct"),
        "original_currency": "",
        "converted_currency": "",
        "total_capital": total_capital,
        "final_equity": final_equity_val,
        "net_pnl": net_pnl,
    }
    risk = {
        "max_drawdown_pct": summary.get("MaxDrawdownPct"),
        "max_drawdown_amount": round(total_capital * float(summary.get("MaxDrawdownPct") or 0) / 100, 2),
        "annual_volatility_pct": None,
    }
    risk_adjusted = {
        "sharpe_ratio": summary.get("SharpeRatio"),
        "sortino_ratio": None,
        "calmar_ratio": None,
    }
    trade_quality = {
        "win_rate_pct": summary.get("WinRatePct"),
        "profit_loss_ratio": summary.get("ProfitLossRatio"),
        "trade_count": summary.get("TradeCount") or summary.get("ClosedTrades") or 0,
        "transaction_cost": summary.get("TransactionCost"),
        "slippage_cost": summary.get("SlippageCost"),
        "gross_profit": summary.get("GrossProfit"),
        "gross_loss": summary.get("GrossLoss"),
        "profit_factor": summary.get("ProfitFactor"),
        "average_win_amount": summary.get("AvgWinAmount"),
        "average_loss_amount": summary.get("AvgLossAmount"),
    }
    capital_section = {
        "total_capital": total_capital,
        "final_equity": final_equity_val,
        "net_pnl": net_pnl,
        "position_sizing_kind": summary.get("PositionSizingKind") or "full",
        "risk_per_trade_pct": summary.get("RiskPerTradePct"),
    }
    summary_metrics = {
        "optimization": _to_jsonable(summary),
        "validation": _to_jsonable(summary),
        "performance": performance,
        "risk": risk,
        "risk_adjusted": risk_adjusted,
        "trade_quality": trade_quality,
        "capital": capital_section,
        "explainability": {
            "indicator_specs": [],
            "uses_fx": False,
            "uses_rates": False,
            "macro_series_used": [],
            "sample_split": {
                "validation_start": str(task.validation_start or ""),
                "validation_end": str(validation_end or summary.get("EndDate") or ""),
            },
            "signal": {
                "signal_key": task.signal_key,
                "display_name": str(signal_run.get("signal_definition", {}).get("display_name") or task.signal_key),
                "entry_event_types": list(entry_event_types),
                "exit_event_types": list(exit_event_types),
                "event_count": signal_run.get("signal_event_count") or 0,
            },
        },
    }
    artifacts = {
        "data_source": snapshot.source_label,
        "data_source_label": snapshot.source_label,
        "data_source_kind": snapshot.source_kind,
        "market_data_provider": snapshot.provider_key,
        "market_data_adjustment_kind": snapshot.adjustment_kind,
        "market_data_currency": getattr(snapshot, "currency", ""),
        "backtest_mode": "signal",
        "signal_key": task.signal_key,
        "signal_display_name": str(signal_run.get("signal_definition", {}).get("display_name") or task.signal_key),
        "signal_parameters": task.signal_parameters or {},
        "signal_parameter_hash": stable_hash,
        "entry_event_types": list(entry_event_types),
        "exit_event_types": list(exit_event_types),
        "validation_start": str(task.validation_start or summary.get("StartDate") or ""),
        "validation_end": str(validation_end or summary.get("EndDate") or ""),
        "in_memory": True,
    }
    dataset_start = summary.get("StartDate") or ""
    dataset_end = summary.get("EndDate") or ""
    report_name = f"{task.symbol}_{task.signal_key}_{task.interval}"

    # 归一化基准数据供报告渲染使用
    benchmark_payloads: dict[str, dict[str, object]] = {}
    if benchmarks:
        for bm_key, bm_result in benchmarks.items():
            if isinstance(bm_result, dict) and "summary" in bm_result:
                bm_summary = dict(bm_result["summary"])
                bm_equity_df = bm_result.get("equity_curve")
                bm_equity = _report_equity_curve_rows(
                    bm_equity_df,
                    capital=float(bm_summary.get("TotalCapital", total_capital)),
                )
                benchmark_payloads[bm_key] = {
                    "summary": bm_summary,
                    "equity_curve": bm_equity,
                }

    return {
        "id": None,
        "job_id": None,
        "report_name": report_name,
        "symbol": task.symbol,
        "name": task.symbol,
        "interval": task.interval,
        "strategy_kind": "signal_event",
        "backtest_mode": "signal",
        "signal_key": task.signal_key,
        "signal_parameter_hash": stable_hash,
        "dataset_start": dataset_start,
        "dataset_end": dataset_end,
        "validation_start": str(task.validation_start or dataset_start),
        "validation_end": str(validation_end or dataset_end),
        "created_at": datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "summary_metrics": summary_metrics,
        "parameters": _to_jsonable(dict(task.signal_parameters or {})),
        "artifacts": artifacts,
        "price_bars": _price_frame_to_bars(snapshot.frame),
        "equity_curve": equity_curve,
        "trades": trades,
        "events": events,
        "benchmarks": benchmark_payloads,
    }

_BENCHMARK_SUMMARY_COLUMNS: tuple[str, ...] = (
    "return_pct",
    "final_equity",
    "max_drawdown_pct",
    "sharpe_ratio",
    "trade_count",
    "transaction_cost",
)

def _extract_benchmark_summary_columns(
    benchmarks: dict[str, dict[str, object]] | None,
    *,
    benchmark_keys: tuple[str, ...] | list[str] | None = None,
) -> dict[str, object]:
    """从基准结果字典中提取 CSV 列需要的摘要字段。

    ``benchmark_keys`` 决定要展开哪些基准的列；缺省时回退到全部 3 组默认值，
    保持向后兼容。
    """
    cols: dict[str, object] = {}
    keys: tuple[str, ...] = (
        tuple(benchmark_keys) if benchmark_keys is not None
        else ("buy_hold", "dca_weekly", "dca_monthly")
    )
    if not benchmarks:
        # 即便没数据，也按 keys 把空列占位写出来，保证 CSV 列序稳定。
        for bm_key in keys:
            for suffix in _BENCHMARK_SUMMARY_COLUMNS:
                cols[f"{bm_key}_{suffix}"] = None
        return cols
    for bm_key in keys:
        bm = benchmarks.get(bm_key, {})
        summary = bm.get("summary", {}) if isinstance(bm, dict) and "error" not in bm else {}
        cols[f"{bm_key}_return_pct"] = summary.get("NetReturnPct")
        cols[f"{bm_key}_final_equity"] = summary.get("FinalEquity")
        cols[f"{bm_key}_max_drawdown_pct"] = summary.get("MaxDrawdownPct")
        cols[f"{bm_key}_sharpe_ratio"] = summary.get("SharpeRatio")
        cols[f"{bm_key}_trade_count"] = summary.get("TradeCount")
        cols[f"{bm_key}_transaction_cost"] = summary.get("TransactionCost")
    return cols

def _extract_signal_metrics(signal_run: dict[str, object]) -> dict[str, object]:
    """从 run_signal_event_backtest 输出里抽出池级汇总需要的指标。"""

    summary = dict(signal_run.get("summary") or {})
    performance = {}
    risk = {}
    trade_quality = {}
    net_return = _to_optional_float(summary.get("NetReturnPct"))
    benchmark_return = _to_optional_float(summary.get("BuyHoldReturnPct"))
    total_capital = _to_optional_float(summary.get("TotalCapital")) or 200000.0
    final_equity = _to_optional_float(summary.get("FinalEquity"))
    net_pnl = round(final_equity - total_capital, 2) if final_equity is not None else None
    metrics = {
        "net_return_pct": summary.get("NetReturnPct"),
        "annual_return_pct": summary.get("AnnualReturnPct"),
        "buy_hold_return_pct": summary.get("BuyHoldReturnPct"),
        "benchmark_return_pct": benchmark_return,
        "excess_return_pct": (
            net_return - benchmark_return
            if net_return is not None and benchmark_return is not None
            else summary.get("StrategyVsBuyHold")
        ),
        "max_drawdown_pct": summary.get("MaxDrawdownPct"),
        "sharpe_ratio": summary.get("SharpeRatio"),
        "win_rate_pct": summary.get("WinRatePct"),
        "trade_count": summary.get("TradeCount") or summary.get("ClosedTrades") or 0,
        "profit_factor": summary.get("ProfitFactor"),
        "signal_event_count": signal_run.get("signal_event_count"),
        "signal_parameter_hash": signal_run.get("signal_parameter_hash"),
        "total_capital": total_capital,
        "final_equity": final_equity,
        "net_pnl": net_pnl,
        "gross_profit": summary.get("GrossProfit"),
        "gross_loss": summary.get("GrossLoss"),
        "transaction_cost": summary.get("TransactionCost"),
        "slippage_cost": summary.get("SlippageCost"),
        "position_sizing_kind": summary.get("PositionSizingKind"),
        "risk_per_trade_pct": summary.get("RiskPerTradePct"),
        # 子任务 1：把 6 个窗口级"持仓期峰值 / 谷值"指标透出到 run
        # 字典，最终由 ``render_pool_backtest_summary_csv`` 写入
        # ``runs.csv``。这些字段给前端窗口表 / 解读表展示"如果中途
        # 止盈 / 止损能拿到的最优结果"。
        "peak_equity_in_window": summary.get("PeakEquityInWindow"),
        "trough_equity_in_window": summary.get("TroughEquityInWindow"),
        "peak_return_pct_in_window": summary.get("PeakReturnPctInWindow"),
        "trough_return_pct_in_window": summary.get("TroughReturnPctInWindow"),
        "peak_bar_time_in_window": summary.get("PeakBarTimeInWindow"),
        "trough_bar_time_in_window": summary.get("TroughBarTimeInWindow"),
    }
    return {k: v for k, v in metrics.items() if v is not None}

def _execution_report_fields(execution_config) -> dict[str, object]:
    """把最终生效的执行口径写入汇总报告和 CSV。"""

    return {
        "execution_profile": getattr(execution_config, "profile", None),
        "commission_bps": getattr(execution_config, "commission_bps", None),
        "slippage_bps": getattr(execution_config, "slippage_bps", None),
        "max_position_ratio": getattr(execution_config, "max_position_ratio", None),
        "stop_loss_pct": getattr(execution_config, "stop_loss_pct", None),
        "cooldown_bars": getattr(execution_config, "cooldown_bars", None),
        "benchmark": getattr(execution_config, "benchmark", None),
        "left_side_policy": getattr(execution_config, "left_side_policy", None),
        "force_exit_loss_pct": getattr(execution_config, "force_exit_loss_pct", None),
    }

def _runs_for_db_storage(runs: list[dict[str, object]]) -> list[dict[str, object]]:
    """把单个 run 字典里无法被 JSONB 序列化或体积过大的字段清掉。

    报告渲染层需要在内存 dict 里看到 ``price_bars``（K 线 OHLCV）和
    ``trades``（成交明细，用于 K 线买卖点 + 每笔交易后回撤/夏普双轴图），
    但这些字段单 run 可达上千行，写入 PostgreSQL 的
    ``TaskRunItem.result_json`` (JSONB) 后会让整条 result_json 膨胀几 MB，
    而且 ``benchmarks`` 字典内仍含 ``pd.DataFrame``，psycopg 的 json.dumps
    会抛 ``Object of type DataFrame is not JSON serializable``。

    基准的数值摘要已经通过 :func:`_extract_benchmark_summary_columns` 提取为
    单独列写进每条 run，K 线和成交明细由 :func:`render_pool_backtest_summary_html`
    在渲染阶段直接从内存 dict 读取，因此从 DB 副本里直接剥离
    ``benchmarks / price_bars / trades / events`` 不会丢失任何会被
    检索/筛选的指标。
    """

    dropped_keys = ("benchmarks", "price_bars", "trades", "events")
    sanitized: list[dict[str, object]] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        item = {key: value for key, value in run.items() if key not in dropped_keys}
        sanitized.append(item)
    return sanitized

def _build_pool_fast_persist_result_json(
    *,
    payload: dict[str, object],
    runs: list[dict[str, object]],
    success_count: int,
    failed_count: int,
    cancelled_count: int,
    signal_event_count: int,
    payload_path: str,
    artifact_paths: dict[str, object],
    worker_count: int,
    price_frames: dict[str, dict[str, object]],
    missing_symbols: list[str],
    persist_summary: dict[str, object],
) -> dict[str, object]:
    """构造 fast_persist 最终 result_json，并裁掉 JSONB 不安全字段。"""

    sanitized_runs = _runs_for_db_storage(runs)
    return {
        **payload,
        "runs": sanitized_runs[:500],
        "total_runs": len(runs),
        "success_runs": success_count,
        "failed_runs": failed_count,
        "cancelled_runs": cancelled_count,
        "signal_events": signal_event_count,
        "export_path": payload_path,
        "export_paths": list(artifact_paths.values()),
        "artifact_paths": artifact_paths,
        "mode": "fast_persist",
        "in_memory_workers": worker_count,
        "in_memory_kline_coverage": len(price_frames),
        "in_memory_missing_symbols": len(missing_symbols),
        "fast_persist_report_ids": list(persist_summary.get("report_ids") or []),
        "fast_persist_job_ids": list(persist_summary.get("job_ids") or []),
        "fast_persist_experiment_id": persist_summary.get("experiment_id"),
    }
