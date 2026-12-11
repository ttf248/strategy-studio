"""报告首屏与完整详情共用的实验关联、窗口读取和指标序列化。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from strategy_studio.persistence.models import (
    BacktestReport,
    StrategyExperimentRun,
)


def get_report_window_context(session: Session, report: BacktestReport) -> tuple[int | None, list[dict[str, object]]]:
    """复用已读取的报告，一次定位实验并批量读取窗口；独立报告只返回自身。"""
    experiment_id = session.scalar(
        select(StrategyExperimentRun.experiment_id)
        .where(StrategyExperimentRun.report_id == report.id)
        .limit(1)
    )
    if experiment_id is None:
        return None, [_build_window_dict(report)]

    rows = session.execute(
        select(StrategyExperimentRun.run_label, BacktestReport)
        .join(BacktestReport, BacktestReport.id == StrategyExperimentRun.report_id)
        .options(load_only(BacktestReport.id, BacktestReport.validation_start,
                           BacktestReport.validation_end, BacktestReport.summary_metrics_json))
        .where(StrategyExperimentRun.experiment_id == experiment_id)
        .order_by(StrategyExperimentRun.id)
    ).all()
    windows = [_build_window_dict(item, run_label=label or "") for label, item in rows]
    windows.sort(key=lambda item: str(item.get("validation_start", "")))
    return experiment_id, windows or [_build_window_dict(report)]


def _build_window_dict(report: BacktestReport, run_label: str = "") -> dict[str, object]:
    """单 report 序列化为 window 视图。

    字段命名沿用 ``summary_metrics_json`` 内已有口径：

    - ``performance``: net_return_pct / buy_hold_return_pct / excess_return_pct /
      annual_return_pct
    - ``risk``: max_drawdown_pct
    - ``risk_adjusted``: sharpe_ratio
    - ``trade_quality``: win_rate_pct / trade_count
    - ``extra``: 子任务 1 落库的持仓期峰值字段（窗口级）
    """

    summary = report.summary_metrics_json or {}
    performance = summary.get("performance") or {}
    risk = summary.get("risk") or {}
    risk_adjusted = summary.get("risk_adjusted") or {}
    trade_quality = summary.get("trade_quality") or {}
    extra = summary.get("extra") or {}

    validation_start = getattr(report, "validation_start", "") or ""
    validation_end = getattr(report, "validation_end", "") or ""

    return {
        "report_id": report.id,
        "validation_start": validation_start,
        "validation_end": validation_end,
        "window_label": _format_window_label(validation_start, validation_end),
        "run_label": run_label,
        "buy_hold_return_pct": _safe_float(performance.get("buy_hold_return_pct")),
        "net_return_pct": _safe_float(
            performance.get("net_return_pct")
            or performance.get("cumulative_return_pct")
        ),
        "excess_return_pct": _safe_float(
            performance.get("excess_return_pct")
            or performance.get("strategy_vs_buy_hold_pct")
        ),
        "annual_return_pct": _safe_float(performance.get("annual_return_pct")),
        "max_drawdown_pct": _safe_float(risk.get("max_drawdown_pct")),
        "sharpe_ratio": _safe_float(risk_adjusted.get("sharpe_ratio")),
        "win_rate_pct": _safe_float(trade_quality.get("win_rate_pct")),
        "trade_count": _safe_int(
            trade_quality.get("trade_count")
            or trade_quality.get("closed_trades")
        ),
        "peak_return_pct_in_window": _safe_float(extra.get("peak_return_pct_in_window")),
        "trough_return_pct_in_window": _safe_float(extra.get("trough_return_pct_in_window")),
        "peak_bar_time_in_window": _safe_str(extra.get("peak_bar_time_in_window")),
        "trough_bar_time_in_window": _safe_str(extra.get("trough_bar_time_in_window")),
    }


def _format_window_label(validation_start: str, validation_end: str) -> str:
    """拼 ``YYYY-MM-DD~YYYY-MM-DD`` 形式的窗口标签。"""

    start = _safe_str(validation_start)[:10]
    end = _safe_str(validation_end)[:10]
    if start and end:
        return f"{start}~{end}"
    return start or end or ""


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _safe_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _safe_str(value: object) -> str:
    if value is None:
        return ""
    return str(value)
