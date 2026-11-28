from __future__ import annotations

"""资金条快照服务。

口径说明（避免误读为"真实账户"）：

当前没有真实账户体系。``build_portfolio_snapshot`` 基于前端传入的
``focus_report_id`` 或当前 principal 最近一份报告的 ``validation`` 指标
派生：

- ``total_capital`` = 焦点报告 validation.TotalCapital（初始资金）；
- ``today_pnl`` = 焦点报告 dataset 内最后一根 K 线相对前一根的
  ``(equity - prev_equity)`` 之和；缺失时回落到 ``final_equity - total_capital``；
- ``holding_pnl`` = ``final_equity - total_capital``；
- ``today_pnl_pct`` = ``today_pnl / total_capital`` 百分比；
- ``holding_pnl_pct`` = ``(final_equity - total_capital) / total_capital`` 百分比；
- ``currency``：当前固定 USD（与 ``console-shell`` 默认一致）。

返回值明确标注 ``source: "focus_report"`` 或 ``"default"``，前端可
通过 ``has_data`` 判断是否有真实可展示数据。所有 None 表示无足够信息，
前端退化为空状态，不再填充设计稿示例值。
"""

from datetime import UTC, datetime
from time import perf_counter
from typing import Any

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import BacktestEquityCurve, BacktestReport, Instrument
from strategy_studio.persistence.principal import resolve_principal_key
from strategy_studio.persistence.session import open_session


def build_portfolio_snapshot(
    principal_key: str | None = None,
    focus_report_id: int | None = None,
) -> dict[str, Any]:
    """构造顶栏资金条快照。"""

    principal = resolve_principal_key(principal_key)
    started_at = perf_counter()
    logger.info(
        "portfolio snapshot 启动: principal={} focus_report_id={}",
        principal,
        focus_report_id if focus_report_id is not None else "-",
    )
    with open_session() as session:
        report = _resolve_focus_report(session, focus_report_id)
        if report is None:
            _log_snapshot_completion(principal, focus_report_id, started_at, has_data=False, reason="no_focus_report")
            return _empty_snapshot(principal, reason="no_focus_report")
        metrics = _extract_validation_metrics(report)
        if not metrics:
            _log_snapshot_completion(principal, focus_report_id, started_at, has_data=False, reason="missing_validation")
            return _empty_snapshot(principal, reason="missing_validation")

        # 提取最后一根 / 倒数第二根 equity_curve 计算"今日盈亏"近似值。
        curve = session.scalars(
            select(BacktestEquityCurve)
            .where(BacktestEquityCurve.report_id == report.id)
            .order_by(BacktestEquityCurve.curve_time.desc())
            .limit(2)
        ).all()
        today_pnl = None
        today_pct = None
        if len(curve) >= 2:
            today = float(curve[0].equity)
            prev = float(curve[1].equity)
            today_pnl = today - prev
            if metrics["total_capital"] > 0:
                today_pct = (today_pnl / metrics["total_capital"]) * 100.0

        holding_pnl = metrics["final_equity"] - metrics["total_capital"]
        holding_pct = (
            (holding_pnl / metrics["total_capital"]) * 100.0
            if metrics["total_capital"] > 0
            else None
        )

        # fallback for today_pnl：当无曲线数据时退回 holding_pnl。
        if today_pnl is None:
            today_pnl = holding_pnl
            today_pct = holding_pct

        # 货币：symbol 后缀 ``.HK`` 用 HKD，其他默认 USD（与设计稿一致）。
        symbol = report.instrument.symbol if report.instrument else ""
        currency = "HKD" if symbol.endswith(".HK") else "USD"

        _log_snapshot_completion(
            principal,
            focus_report_id if focus_report_id is not None else report.id,
            started_at,
            has_data=True,
        )
        return {
            "principal_key": principal,
            "source": "focus_report",
            "has_data": True,
            "focus_report_id": report.id,
            "symbol": symbol,
            "currency": currency,
            "total_capital": round(metrics["total_capital"], 4),
            "final_equity": round(metrics["final_equity"], 4),
            "today_pnl": round(today_pnl, 4),
            "today_pnl_pct": round(today_pct, 4) if today_pct is not None else None,
            "holding_pnl": round(holding_pnl, 4),
            "holding_pnl_pct": round(holding_pct, 4) if holding_pct is not None else None,
            "display_message": "",
            "generated_at": datetime.now(UTC).isoformat(sep=" "),
        }


def _log_snapshot_completion(
    principal: str,
    focus_report_id: int | None,
    started_at: float,
    *,
    has_data: bool,
    reason: str = "",
) -> None:
    """统一记录 portfolio snapshot 收尾日志，便于排障看到 principal 视角的命中情况。"""

    elapsed_ms = (perf_counter() - started_at) * 1000
    if has_data:
        logger.info(
            "portfolio snapshot 完成: principal={} focus_report_id={} elapsed_ms={:.1f}",
            principal,
            focus_report_id if focus_report_id is not None else "-",
            elapsed_ms,
        )
    else:
        logger.info(
            "portfolio snapshot 完成: principal={} focus_report_id={} reason={} elapsed_ms={:.1f}",
            principal,
            focus_report_id if focus_report_id is not None else "-",
            reason or "-",
            elapsed_ms,
        )


def _resolve_focus_report(session: Session, focus_report_id: int | None) -> BacktestReport | None:
    """解析焦点报告：显式 id 优先；否则取最近一份。"""

    if focus_report_id:
        report = session.get(BacktestReport, focus_report_id)
        if report is not None:
            return report
    return session.scalars(
        select(BacktestReport).order_by(BacktestReport.created_at.desc()).limit(1)
    ).first()


def _extract_validation_metrics(report: BacktestReport) -> dict[str, float] | None:
    """从 ``summary_metrics_json.validation`` 取出 ``TotalCapital / FinalEquity``。

    兼容键名首字母大小写（``TotalCapital`` 与 ``total_capital`` 都识别）。
    """

    summary = report.summary_metrics_json or {}
    validation = summary.get("validation") or {}
    if not isinstance(validation, dict):
        return None
    total_capital = _lookup_number(validation, ["TotalCapital", "total_capital"])
    final_equity = _lookup_number(validation, ["FinalEquity", "final_equity"])
    if total_capital is None or final_equity is None or total_capital <= 0:
        return None
    return {"total_capital": float(total_capital), "final_equity": float(final_equity)}


def _lookup_number(mapping: dict[str, Any], keys: list[str]) -> float | None:
    for key in keys:
        value = mapping.get(key)
        if value is None:
            continue
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                continue
    return None


def _empty_snapshot(principal: str, reason: str) -> dict[str, Any]:
    """无焦点报告或 validation 缺失时的占位快照。"""

    reason_messages = {
        "no_focus_report": "暂无焦点报告，资金条等待真实回测结果。",
        "missing_validation": "焦点报告缺少 validation 指标，无法计算资金条。",
    }
    return {
        "principal_key": principal,
        "source": "default",
        "has_data": False,
        "focus_report_id": None,
        "symbol": "",
        "currency": "USD",
        "total_capital": None,
        "final_equity": None,
        "today_pnl": None,
        "today_pnl_pct": None,
        "holding_pnl": None,
        "holding_pnl_pct": None,
        "reason": reason,
        "display_message": reason_messages.get(reason, "暂无可用资金快照。"),
        "generated_at": datetime.now(UTC).isoformat(sep=" "),
    }
