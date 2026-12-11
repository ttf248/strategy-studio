"""报告与实验批次查询。"""

from __future__ import annotations

from strategy_studio.domains.reports.summary_cache import _get_cached, _set_cached
from collections.abc import Iterator
import io
from strategy_studio.persistence.session import managed_session, open_session
from strategy_studio.persistence.repositories.backtests import (
    delete_report,
    get_report,
    get_report_summary,
    list_reports,
    list_reports_for_symbol,
    stream_reports_for_summary,
)
from strategy_studio.domains.dashboard.page_summary import summarize_reports
from datetime import datetime
from strategy_studio.core.cache import TTLCache
from strategy_studio.persistence.repositories.experiments import (
    get_strategy_experiment,
    list_strategy_experiments,
)


def _serialize_report_metadata(report) -> dict[str, object]:
    """统一补齐报告的市场与数据口径元信息，供列表、详情和顶栏搜索共用。"""

    artifacts = dict(report.artifacts_json or {})
    backtest_mode = str(getattr(report, "backtest_mode", "") or artifacts.get("backtest_mode") or "strategy")
    signal_definition = artifacts.get("signal_definition") if isinstance(artifacts.get("signal_definition"), dict) else {}
    return {
        "exchange": report.instrument.exchange,
        "asset_type": report.instrument.asset_type,
        "backtest_mode": backtest_mode,
        "signal_key": str(getattr(report, "signal_key", "") or artifacts.get("signal_key") or ""),
        "signal_parameter_hash": str(getattr(report, "signal_parameter_hash", "") or artifacts.get("signal_parameter_hash") or ""),
        "signal_display_name": str(signal_definition.get("display_name") or artifacts.get("signal_display_name") or ""),
        "entry_event_types": list(artifacts.get("entry_event_types") or []),
        "exit_event_types": list(artifacts.get("exit_event_types") or []),
        "market_data_provider": str(artifacts.get("market_data_provider") or ""),
        "market_data_adjustment_kind": str(artifacts.get("market_data_adjustment_kind") or ""),
        "data_source_kind": str(artifacts.get("data_source_kind") or ""),
        "data_source_label": str(artifacts.get("data_source_label") or ""),
    }


def serialize_report_summary(report) -> dict[str, object]:
    """序列化报告列表行，避免新增快照接口复制报告字段。"""

    return {
        "id": report.id,
        "job_id": report.job_id,
        "symbol": report.instrument.symbol,
        "name": report.instrument.name,
        "interval": report.interval,
        "strategy_kind": report.strategy_kind,
        "report_name": report.report_name,
        "dataset_start": report.dataset_start.isoformat(sep=" "),
        "dataset_end": report.dataset_end.isoformat(sep=" "),
        "validation_start": getattr(report, "validation_start", "") or "",
        "validation_end": getattr(report, "validation_end", "") or "",
        "created_at": report.created_at.isoformat(sep=" "),
        "summary_metrics": report.summary_metrics_json,
        **_serialize_report_metadata(report),
    }


def fetch_reports(
    limit: int = 100,
    *,
    sort: str = "latest",
    order: str = "desc",
    search: str | None = None,
    favorite_only: bool = False,
    principal_key: str | None = None,
    symbol: str | None = None,
    interval: str | None = None,
    experiment_id: int | None = None,
) -> list[dict[str, object]]:
    with managed_session() as session:
        reports = list_reports(
            session,
            limit=limit,
            sort=sort,
            order=order,
            search=search,
            favorite_only=favorite_only,
            principal_key=principal_key,
            symbol=symbol,
            interval=interval,
            experiment_id=experiment_id,
        )
        return [serialize_report_summary(report) for report in reports]


def fetch_symbol_reports(symbol: str, limit: int = 8) -> list[dict[str, object]]:
    with managed_session() as session:
        return [serialize_report_summary(report) for report in list_reports_for_symbol(session, symbol, limit)]


def render_reports_csv_lines(
    reports: list[dict[str, object]],
    *,
    principal_key: str | None = None,
) -> Iterator[str]:
    """把多份报告渲染成 CSV（带 UTF-8 BOM）。

    每行字段：``id / report_name / symbol / interval / strategy_kind /
    net_return_pct / max_drawdown_pct / sharpe_ratio / created_at``，
    数值字段缺失时输出空串。``principal_key`` 写入头部注释，便于多用户
    场景下追溯。
    """

    yield "# section: meta\n"
    yield f"# principal_key={principal_key or 'default'}\n"
    yield "id,report_name,symbol,interval,strategy_kind,net_return_pct,max_drawdown_pct,sharpe_ratio,created_at\n"
    for report in reports:
        metrics = report.get("summary_metrics") or {}
        performance = metrics.get("performance") or {}
        risk = metrics.get("risk") or {}
        risk_adjusted = metrics.get("risk_adjusted") or {}

        def _safe(value):
            if value is None:
                return ""
            text = str(value)
            if any(ch in text for ch in [",", "\"", "\n", "\r"]):
                return '"' + text.replace('"', '""') + '"'
            return text

        row = ",".join(
            [
                _safe(report.get("id")),
                _safe(report.get("report_name")),
                _safe(report.get("symbol")),
                _safe(report.get("interval")),
                _safe(report.get("strategy_kind")),
                _safe(performance.get("cumulative_return_pct") or performance.get("net_return_pct")),
                _safe(risk.get("max_drawdown_pct")),
                _safe(risk_adjusted.get("sharpe_ratio")),
                _safe(report.get("created_at")),
            ]
        )
        yield row + "\n"


def render_reports_csv(
    reports: list[dict[str, object]],
    *,
    principal_key: str | None = None,
) -> bytes:
    buf = io.StringIO()
    buf.write("﻿")  # UTF-8 BOM
    for line in render_reports_csv_lines(reports, principal_key=principal_key):
        buf.write(line)
    return buf.getvalue().encode("utf-8")


def fetch_report_library_summary() -> dict[str, object]:
    """返回报告库顶部摘要，避免结果页只靠截断列表推断全局分布。

    子任务 2 优化：同样改为 ``stream_reports_for_summary`` 单次投影，省去
    ``serialize_report_summary`` 解析 ``summary_metrics_json`` 全量字段的开销。
    """
    cached = _get_cached("report_library_summary")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with managed_session() as session:
        reports = stream_reports_for_summary(session)
    result = summarize_reports(reports)
    _set_cached("report_library_summary", result)
    return result


def fetch_report_detail(report_id: int) -> dict[str, object] | None:
    with managed_session() as session:
        report = get_report(session, report_id)
        if report is None:
            return None
        # 子任务 4：详情响应里挂上"窗口列表" + "所属实验 id"。
        # K 线数据（bars）继续由前端按 symbol/interval 调
        # ``/api/market-data/bars`` 拉取，详情响应不返回 bars，
        # 控制响应大小。
        from strategy_studio.domains.reports.data_access import get_report_window_context
        experiment_id, windows = get_report_window_context(session, report)
        return {
            "id": report.id,
            "job_id": report.job_id,
            "experiment_id": experiment_id,
            "symbol": report.instrument.symbol,
            "name": report.instrument.name,
            "interval": report.interval,
            "strategy_kind": report.strategy_kind,
            "report_name": report.report_name,
            "dataset_start": report.dataset_start.isoformat(sep=" "),
            "dataset_end": report.dataset_end.isoformat(sep=" "),
            "validation_start": getattr(report, "validation_start", "") or "",
            "validation_end": getattr(report, "validation_end", "") or "",
            "created_at": report.created_at.isoformat(sep=" "),
            "summary_metrics": report.summary_metrics_json,
            **_serialize_report_metadata(report),
            "parameters": report.parameters_json,
            "artifacts": report.artifacts_json,
            "equity_curve": [
                {
                    "curve_time": row.curve_time.isoformat(sep=" "),
                    "equity": row.equity,
                    "drawdown_pct": row.drawdown_pct,
                    "return_pct": row.return_pct,
                }
                for row in sorted(report.equity_curves, key=lambda item: item.curve_time)
            ],
            "trades": [
                {
                    "trade_time": row.trade_time.isoformat(sep=" "),
                    "side": row.side,
                    "price": row.price,
                    "quantity": row.quantity,
                    "amount": row.amount,
                    "fee": row.fee,
                    "slippage_cost": row.slippage_cost,
                    "trade_type": row.trade_type,
                    "note": row.note,
                    "pnl": row.pnl,
                    "cumulative_pnl": row.cumulative_pnl,
                    "cumulative_return_pct": row.cumulative_return_pct,
                }
                for row in sorted(report.trades, key=lambda item: item.trade_time)
            ],
            "events": [
                {
                    "event_time": row.event_time.isoformat(sep=" "),
                    "event_type": row.event_type,
                    "price": row.price,
                    "payload": row.payload_json,
                }
                for row in sorted(report.events, key=lambda item: item.event_time)
            ],
            "windows": windows,
        }


def fetch_report_initial_detail(report_id: int) -> dict[str, object] | None:
    """返回报告详情页首屏摘要，避免首屏加载曲线、成交和事件明细。"""

    with managed_session() as session:
        report = get_report_summary(session, report_id)
        if report is None:
            return None
        # 子任务 4：首屏摘要也带 experiment_id + windows 数量，让
        # 前端在打开详情前就能渲染"该报告来自哪个批次"和"窗口数"。
        from strategy_studio.domains.reports.data_access import get_report_window_context
        experiment_id, windows = get_report_window_context(session, report)
        return {
            "id": report.id,
            "job_id": report.job_id,
            "experiment_id": experiment_id,
            "symbol": report.instrument.symbol,
            "name": report.instrument.name,
            "interval": report.interval,
            "strategy_kind": report.strategy_kind,
            "report_name": report.report_name,
            "dataset_start": report.dataset_start.isoformat(sep=" "),
            "dataset_end": report.dataset_end.isoformat(sep=" "),
            "validation_start": getattr(report, "validation_start", "") or "",
            "validation_end": getattr(report, "validation_end", "") or "",
            "created_at": report.created_at.isoformat(sep=" "),
            "summary_metrics": report.summary_metrics_json,
            **_serialize_report_metadata(report),
            "parameters": report.parameters_json,
            "artifacts": report.artifacts_json,
            "equity_curve": [],
            "trades": [],
            "events": [],
            "windows": windows,
        }


def delete_backtest_report(report_id: int) -> dict[str, object]:
    """删除单份报告，保留任务历史，避免结果库继续暴露已不再需要的样本。"""

    with managed_session() as session:
        report = get_report_summary(session, report_id)
        if report is None:
            return {"report_id": report_id, "job_id": None, "deleted": False, "status": "not_found"}
        job_id = report.job_id
        delete_report(session, report)
        session.commit()
        return {"report_id": report_id, "job_id": job_id, "deleted": True, "status": "deleted"}


_experiments_list_cache = TTLCache(default_ttl_seconds=15.0)


def _format_timestamp(value: datetime | None) -> str:
    return value.isoformat(sep=" ") if value else ""


def _effective_run_status(run) -> str:
    if str(getattr(run, "status", "")) in {"succeeded", "failed", "cancelled"}:
        return str(run.status)
    if getattr(run, "backtest_job", None) is not None:
        return str(run.backtest_job.status or run.status)
    return str(run.status or "queued")


def _effective_report_id(run) -> int | None:
    if getattr(run, "report", None) is not None:
        return int(run.report.id)
    if getattr(run, "backtest_job", None) is not None and getattr(run.backtest_job, "reports", None):
        return int(run.backtest_job.reports[0].id)
    if getattr(run, "report_id", None) is not None:
        return int(run.report_id)
    return None


def _derive_experiment_status(statuses: list[str]) -> str:
    if not statuses:
        return "queued"
    status_set = set(statuses)
    has_active = bool(status_set & {"queued", "running", "cancel_requested"})
    has_failed = bool(status_set & {"failed", "cancelled"})
    has_succeeded = "succeeded" in status_set
    if status_set <= {"queued"}:
        return "queued"
    if has_active:
        if has_failed:
            return "partial_failed"
        if has_succeeded:
            return "running"
        return "running" if status_set & {"running", "cancel_requested"} else "queued"
    if status_set == {"succeeded"}:
        return "succeeded"
    if has_failed and not has_succeeded:
        return "failed"
    return "partial_failed"


def _build_experiment_summary(experiment) -> dict[str, object]:
    runs = sorted(getattr(experiment, "runs", []), key=lambda item: int(item.run_order))
    status_counts: dict[str, int] = {}
    backtest_job_ids: list[int] = []
    report_ids: list[int] = []
    for run in runs:
        status = _effective_run_status(run)
        status_counts[status] = status_counts.get(status, 0) + 1
        if getattr(run, "backtest_job_id", None):
            backtest_job_ids.append(int(run.backtest_job_id))
        report_id = _effective_report_id(run)
        if report_id is not None:
            report_ids.append(report_id)
    return {
        "run_count": len(runs),
        "status_counts": status_counts,
        "backtest_job_ids": backtest_job_ids,
        "report_ids": list(dict.fromkeys(report_ids)),
    }


def _serialize_experiment_run(run) -> dict[str, object]:
    return {
        "id": int(run.id),
        "run_order": int(run.run_order),
        "run_label": str(run.run_label or ""),
        "status": _effective_run_status(run),
        "symbol": str(run.symbol),
        "interval": str(run.interval),
        "strategy_kind": str(run.strategy_kind),
        "backtest_job_id": int(run.backtest_job_id) if run.backtest_job_id is not None else None,
        "report_id": _effective_report_id(run),
        "request_payload": dict(run.request_payload_json or {}),
        "result_summary": dict(run.result_summary_json or {}),
        "error_message": str(run.error_message or ""),
        "created_at": _format_timestamp(run.created_at),
        "updated_at": _format_timestamp(run.updated_at),
    }


def _serialize_experiment(experiment) -> dict[str, object]:
    summary = _build_experiment_summary(experiment)
    statuses: list[str] = []
    for status, count in summary["status_counts"].items():
        statuses.extend([status] * int(count))
    return {
        "id": int(experiment.id),
        "experiment_key": str(experiment.experiment_key),
        "experiment_name": str(experiment.experiment_name),
        "status": _derive_experiment_status(statuses),
        "requested_by": str(experiment.requested_by),
        "experiment_kind": str(getattr(experiment, "experiment_kind", "ad_hoc")),
        "symbol_pool_key": str(getattr(experiment, "symbol_pool_key", "")),
        "is_library_visible": bool(getattr(experiment, "is_library_visible", False)),
        "description": str(experiment.description or ""),
        "tags": list(experiment.tags_json or []),
        "config": dict(experiment.config_json or {}),
        "summary": summary,
        "created_at": _format_timestamp(experiment.created_at),
        "updated_at": _format_timestamp(experiment.updated_at),
        "runs": [_serialize_experiment_run(run) for run in sorted(experiment.runs, key=lambda item: int(item.run_order))],
    }


def fetch_strategy_experiments(limit: int = 50) -> list[dict[str, object]]:
    cache_key = f"list:{limit}"
    cached = _experiments_list_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        experiments = list_strategy_experiments(session, limit=limit)
        result = [_serialize_experiment(item) for item in experiments]
        _experiments_list_cache.set(cache_key, result)
        return result


def fetch_strategy_experiment_detail(experiment_id: int) -> dict[str, object] | None:
    with open_session() as session:
        experiment = get_strategy_experiment(session, experiment_id)
        if experiment is None:
            return None
        return _serialize_experiment(experiment)


def _batch_metrics(payload: dict[str, object]) -> dict[str, object]:
    """从子报告标准指标生成横截面汇总，不伪造组合净值。"""

    succeeded = [run for run in payload.get("runs", []) if run.get("status") == "succeeded"]
    returns: list[float] = []
    drawdowns: list[float] = []
    for run in succeeded:
        summary = dict(run.get("result_summary") or {})
        performance = dict(summary.get("performance") or {})
        risk = dict(summary.get("risk") or {})
        # _build_standard_report_metrics 写入 cumulative_return_pct；早期版本
        # 写 net_return_pct，兼容两种 schema。
        returns.append(
            float(performance.get("cumulative_return_pct") or performance.get("net_return_pct") or 0.0)
        )
        drawdowns.append(float(risk.get("max_drawdown_pct") or 0.0))
    return {
        "completed_count": len(succeeded),
        "average_return_pct": round(sum(returns) / len(returns), 4) if returns else 0.0,
        "positive_count": sum(1 for value in returns if value > 0),
        "best_return_pct": max(returns) if returns else 0.0,
        "worst_return_pct": min(returns) if returns else 0.0,
        "average_drawdown_pct": round(sum(drawdowns) / len(drawdowns), 4) if drawdowns else 0.0,
    }


def fetch_report_batches(limit: int = 50) -> list[dict[str, object]]:
    # 实验列表由缓存共享；批次专用字段只装饰本次响应，不能写回共享字典。
    batches = [{**item, "metrics": _batch_metrics(item)}
               for item in fetch_strategy_experiments(limit=max(limit * 3, 50)) if item["is_library_visible"]]
    return batches[:limit]


def fetch_report_batch_detail(experiment_id: int) -> dict[str, object] | None:
    payload = fetch_strategy_experiment_detail(experiment_id)
    if payload is None or not payload["is_library_visible"]:
        return None
    payload["metrics"] = _batch_metrics(payload)
    return payload
