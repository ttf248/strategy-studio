from __future__ import annotations

'报告 CSV 流式和附件渲染；输出字节契约保持一致。'

import io
from collections.abc import Iterator
from typing import Any

def _csv_safe(value: Any) -> str:
    if value is None:
        return ""
    text = str(value)
    if any(ch in text for ch in [",", "\"", "\n", "\r"]):
        return '"' + text.replace('"', '""') + '"'
    return text

def render_report_kline_csv(report: dict[str, Any]) -> bytes:
    """导出单合约 K 线附件，供复盘或二次制图。"""

    buf = io.StringIO()
    buf.write("﻿")
    buf.write("bar_time,open,high,low,close,volume\n")
    for row in report.get("price_bars") or []:
        buf.write(
            ",".join(
                _csv_safe(row.get(key))
                for key in ("bar_time", "open", "high", "low", "close", "volume")
            )
            + "\n"
        )
    return buf.getvalue().encode("utf-8")

def render_report_equity_csv(report: dict[str, Any]) -> bytes:
    """导出权益曲线附件（含回撤列，不再单独导出 drawdown.csv）。"""

    buf = io.StringIO()
    buf.write("\ufeff")
    buf.write("curve_time,equity,return_pct,drawdown_pct,benchmark_close\n")
    for row in report.get("equity_curve") or []:
        buf.write(
            ",".join(
                _csv_safe(row.get(key))
                for key in ("curve_time", "equity", "return_pct", "drawdown_pct", "benchmark_close")
            )
            + "\n"
        )
    return buf.getvalue().encode("utf-8")

def render_report_drawdown_csv(report: dict[str, Any]) -> bytes:
    """已废弃：回撤数据已合并到 equity_csv。保留函数签名以兼容旧调用方。"""

    return render_report_equity_csv(report)

def render_report_trades_csv(report: dict[str, Any]) -> bytes:
    """导出完整成交明细附件。"""

    buf = io.StringIO()
    buf.write("﻿")
    header = [
        "trade_time",
        "side",
        "price",
        "quantity",
        "amount",
        "fee",
        "slippage_cost",
        "trade_type",
        "note",
        "pnl",
        "cumulative_pnl",
        "cumulative_return_pct",
        "drawdown_at_trade_pct",
        "rolling_sharpe_at_trade",
    ]
    buf.write(",".join(header) + "\n")
    for row in report.get("trades") or []:
        buf.write(",".join(_csv_safe(row.get(key)) for key in header) + "\n")
    return buf.getvalue().encode("utf-8")

def render_report_events_csv(report: dict[str, Any]) -> bytes:
    """导出信号事件明细附件。"""

    buf = io.StringIO()
    buf.write("﻿")
    buf.write("event_time,event_type,price,payload\n")
    for row in report.get("events") or []:
        buf.write(",".join(_csv_safe(row.get(key)) for key in ("event_time", "event_type", "price", "payload")) + "\n")
    return buf.getvalue().encode("utf-8")

def render_report_csv_lines(report: dict[str, Any]) -> Iterator[str]:
    """逐行生成 CSV 内容（含 UTF-8 BOM 头）。"""

    yield "# section: meta\n"
    yield ",".join(
        [
            "report_id",
            "report_name",
            "symbol",
            "interval",
            "strategy_kind",
            "dataset_start",
            "dataset_end",
            "created_at",
        ]
    ) + "\n"
    yield ",".join(
        _csv_safe(report.get(field))
        for field in (
            "id",
            "report_name",
            "symbol",
            "interval",
            "strategy_kind",
            "dataset_start",
            "dataset_end",
            "created_at",
        )
    ) + "\n"

    yield "\n# section: equity\n"
    yield "curve_time,equity,drawdown_pct,return_pct\n"
    for row in report.get("equity_curve") or []:
        yield ",".join(_csv_safe(row.get(k)) for k in ("curve_time", "equity", "drawdown_pct", "return_pct")) + "\n"

    yield "\n# section: trades\n"
    yield (
        "trade_time,side,price,quantity,amount,fee,slippage_cost,trade_type,note,"
        "pnl,cumulative_pnl,cumulative_return_pct,drawdown_at_trade_pct,rolling_sharpe_at_trade\n"
    )
    for row in report.get("trades") or []:
        yield ",".join(
            _csv_safe(row.get(k))
            for k in (
                "trade_time",
                "side",
                "price",
                "quantity",
                "amount",
                "fee",
                "slippage_cost",
                "trade_type",
                "note",
                "pnl",
                "cumulative_pnl",
                "cumulative_return_pct",
                "drawdown_at_trade_pct",
                "rolling_sharpe_at_trade",
            )
        ) + "\n"

    yield "\n# section: events\n"
    yield "event_time,event_type,price,payload\n"
    for row in report.get("events") or []:
        yield ",".join(
            _csv_safe(row.get(k))
            for k in ("event_time", "event_type", "price", "payload")
        ) + "\n"

def render_report_csv(report: dict[str, Any]) -> bytes:
    """把整份报告渲染成 CSV 字节（UTF-8 BOM 头）。"""

    buf = io.StringIO()
    buf.write("﻿")  # Excel-friendly BOM
    for line in render_report_csv_lines(report):
        buf.write(line)
    return buf.getvalue().encode("utf-8")

def render_report_csv_streaming(report: dict[str, Any]) -> Iterator[bytes]:
    """流式分块产出 CSV，便于 ``StreamingResponse`` 边读边吐。"""

    # BOM 与第一行合并，避免两次写入。
    first_chunk = True
    for line in render_report_csv_lines(report):
        if first_chunk:
            chunk = "﻿" + line
            first_chunk = False
        else:
            chunk = line
        yield chunk.encode("utf-8")

def _extract_run_metrics(result_summary: dict[str, Any] | None) -> dict[str, Any]:
    """从实验子任务的 result_summary 中提取关键指标。"""
    if not result_summary:
        return {}
    perf = result_summary.get("performance") or {}
    risk = result_summary.get("risk") or {}
    risk_adj = result_summary.get("risk_adjusted") or {}
    trade = result_summary.get("trade_quality") or {}
    return {
        "cumulative_return_pct": perf.get("cumulative_return_pct"),
        "annual_return_pct": perf.get("annual_return_pct"),
        "max_drawdown_pct": risk.get("max_drawdown_pct"),
        "sharpe_ratio": risk_adj.get("sharpe_ratio"),
        "sortino_ratio": risk_adj.get("sortino_ratio"),
        "win_rate_pct": trade.get("win_rate_pct"),
        "trade_count": trade.get("trade_count"),
        "profit_factor": trade.get("profit_factor"),
    }

def render_experiment_csv(experiment: dict[str, Any]) -> bytes:
    """把实验批次渲染为汇总 CSV（UTF-8 BOM 头，每行一个子任务）。"""
    buf = io.StringIO()
    buf.write("﻿")  # BOM
    # 表头
    buf.write(
        "# section: experiment_summary\n"
    )
    header_cols = [
        "run_order", "run_label", "symbol", "interval", "strategy_kind", "status",
        "cumulative_return_pct", "annual_return_pct", "max_drawdown_pct",
        "sharpe_ratio", "sortino_ratio", "win_rate_pct", "trade_count",
        "profit_factor", "report_id", "error_message",
    ]
    buf.write(",".join(header_cols) + "\n")

    # 实验元信息
    buf.write(f"# experiment_id,{experiment.get('id', '')}\n")
    buf.write(f"# experiment_name,{_csv_safe(str(experiment.get('experiment_name', '')))}\n")
    buf.write(f"# status,{experiment.get('status', '')}\n")
    buf.write(f"# created_at,{experiment.get('created_at', '')}\n")
    buf.write("#\n")

    # 子任务明细
    buf.write("# section: runs\n")
    buf.write(",".join(header_cols) + "\n")
    for run in experiment.get("runs", []):
        metrics = _extract_run_metrics(run.get("result_summary"))
        row = [
            str(run.get("run_order", "")),
            _csv_safe(str(run.get("run_label", ""))),
            _csv_safe(str(run.get("symbol", ""))),
            str(run.get("interval", "")),
            str(run.get("strategy_kind", "")),
            str(run.get("status", "")),
            _format_csv_number(metrics.get("cumulative_return_pct")),
            _format_csv_number(metrics.get("annual_return_pct")),
            _format_csv_number(metrics.get("max_drawdown_pct")),
            _format_csv_number(metrics.get("sharpe_ratio")),
            _format_csv_number(metrics.get("sortino_ratio")),
            _format_csv_number(metrics.get("win_rate_pct")),
            str(metrics.get("trade_count", "")),
            _format_csv_number(metrics.get("profit_factor")),
            str(run.get("report_id", "")),
            _csv_safe(str(run.get("error_message", ""))),
        ]
        buf.write(",".join(row) + "\n")

    return buf.getvalue().encode("utf-8")

def _format_csv_number(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.4f}"
    except (TypeError, ValueError):
        return str(value)
