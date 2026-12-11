"""回测、报告与工作台摘要。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from strategy_studio.core.market_classification import (
    _normalized_lower, _normalized_text, _normalized_upper, infer_market_code,
)
from strategy_studio.domains.market_data.summary import (
    _bucketize, _data_profile_bucketize, _first_non_empty, _interval_bucketize,
    _normalize_provider_key, _safe_int,
)


def summarize_backtest_jobs(jobs: Iterable[dict[str, object]]) -> dict[str, object]:
    """对回测任务列表聚合首屏摘要。

    支持两种入参形态：

    - 旧的"已序列化字典"形态（``request_payload`` 嵌套），由
      ``serialize_backtest_job`` 给出，保留了向后兼容；
    - 新的"轻量投影"形态（``stream_backtest_jobs_for_summary`` 给出），字段直接
      平铺到顶层，避开 ``request_payload`` 解析。

    两种形态的字段名差异由 ``_extract_job_summary_field`` 统一吸收，避免调用方
    重复实现字段映射。
    """

    normalized_jobs = list(jobs)
    status_counter: Counter[str] = Counter()
    type_counter: Counter[str] = Counter()
    market_counter: Counter[str] = Counter()
    interval_counter: Counter[str] = Counter()
    strategy_counter: Counter[str] = Counter()
    data_profile_counter: Counter[tuple[str, str, str]] = Counter()
    latest_submitted_at = ""
    latest_completed_at = ""
    latest_failed_at = ""

    for job in normalized_jobs:
        status = _extract_job_summary_field(job, "status")
        job_type = _extract_job_summary_field(job, "job_type")
        symbol = _extract_job_summary_field(job, "symbol")
        interval = _extract_job_summary_field(job, "interval")
        strategy_kind = _extract_job_summary_field(job, "strategy_kind")
        provider_key = _normalize_provider_key(_extract_job_summary_field(job, "provider_key"))
        adjustment_kind = _extract_job_summary_field(job, "adjustment_kind")
        market_code = infer_market_code("", symbol)
        submitted_at = _format_iso_timestamp(job.get("submitted_at"))
        completed_at = _format_iso_timestamp(job.get("completed_at"))

        if status:
            status_counter[status] += 1
        if job_type:
            type_counter[job_type] += 1
        if market_code:
            market_counter[market_code] += 1
        if interval:
            interval_counter[interval] += 1
        if strategy_kind:
            strategy_counter[strategy_kind] += 1
        if provider_key or adjustment_kind:
            data_profile_counter[(provider_key, adjustment_kind, "backtest_request")] += 1
        if submitted_at and submitted_at > latest_submitted_at:
            latest_submitted_at = submitted_at
        if completed_at and completed_at > latest_completed_at:
            latest_completed_at = completed_at
        if status == "failed" and completed_at and completed_at > latest_failed_at:
            latest_failed_at = completed_at

    active_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"queued", "running", "cancel_requested"}
    )
    completed_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"succeeded", "completed"}
    )
    failed_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"failed", "partially_failed"}
    )
    return {
        "total_count": len(normalized_jobs),
        "active_count": active_count,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "status_counts": _bucketize(status_counter),
        "type_counts": _bucketize(type_counter),
        "market_counts": _bucketize(market_counter),
        "interval_counts": _bucketize(interval_counter),
        "strategy_counts": _bucketize(strategy_counter),
        "data_profile_counts": _data_profile_bucketize(data_profile_counter),
        "latest_submitted_at": latest_submitted_at,
        "latest_completed_at": latest_completed_at,
        "latest_failed_at": latest_failed_at,
    }


def _extract_job_summary_field(job: dict[str, object], field: str) -> str:
    """兼容新旧形态：旧形态字段在 ``request_payload`` 里，新形态直接平铺。"""

    if field in job and not job.get("request_payload"):
        return _normalized_lower(job.get(field))
    request_payload = dict(job.get("request_payload") or {})
    payload_key = {
        "provider_key": "market_data_provider",
        "adjustment_kind": "market_data_adjustment_kind",
    }.get(field, field)
    return _normalized_lower(request_payload.get(payload_key))


def _format_iso_timestamp(value: object) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat(sep=" ")
        except TypeError:
            return value.isoformat()
    return _normalized_text(value)


def _extract_report_validation_net_return(report: dict[str, object]) -> float:
    summary_metrics = dict(report.get("summary_metrics") or {})
    validation = dict(summary_metrics.get("validation") or {})
    candidate = validation.get("NetReturnPct", validation.get("ReturnPct"))
    if candidate is None and "validation_net_return_pct" in report:
        candidate = report.get("validation_net_return_pct")
    try:
        return float(candidate or 0.0)
    except (TypeError, ValueError):
        return 0.0


def summarize_reports(reports: Iterable[dict[str, object]]) -> dict[str, object]:
    normalized_reports = list(reports)
    market_counter: Counter[str] = Counter()
    asset_type_counter: Counter[str] = Counter()
    interval_counter: Counter[str] = Counter()
    strategy_counter: Counter[str] = Counter()
    data_profile_counter: Counter[tuple[str, str, str]] = Counter()
    latest_created_at = ""
    positive_count = 0

    for report in normalized_reports:
        market_code = infer_market_code(report.get("exchange"), report.get("symbol"))
        asset_type = _normalized_lower(report.get("asset_type"))
        interval = _normalized_text(report.get("interval"))
        strategy_kind = _normalized_lower(report.get("strategy_kind"))
        provider_key = _normalize_provider_key(report.get("market_data_provider"))
        adjustment_kind = _normalized_lower(report.get("market_data_adjustment_kind"))
        source_kind = _normalized_lower(report.get("data_source_kind"))
        created_at = _format_iso_timestamp(report.get("created_at"))

        if market_code:
            market_counter[market_code] += 1
        if asset_type:
            asset_type_counter[asset_type] += 1
        if interval:
            interval_counter[interval] += 1
        if strategy_kind:
            strategy_counter[strategy_kind] += 1
        if provider_key or adjustment_kind or source_kind:
            data_profile_counter[(provider_key, adjustment_kind, source_kind)] += 1
        if created_at and created_at > latest_created_at:
            latest_created_at = created_at
        if _extract_report_validation_net_return(report) > 0:
            positive_count += 1

    return {
        "total_count": len(normalized_reports),
        "positive_count": positive_count,
        "market_counts": _bucketize(market_counter),
        "asset_type_counts": _bucketize(asset_type_counter),
        "interval_counts": _bucketize(interval_counter),
        "strategy_counts": _bucketize(strategy_counter),
        "data_profile_counts": _data_profile_bucketize(data_profile_counter),
        "latest_created_at": latest_created_at,
    }


def build_dashboard_header_summary(
    *,
    market_data_summary: dict[str, object],
    backtest_summary: dict[str, object],
    report_summary: dict[str, object],
) -> dict[str, object]:
    return {
        "data": market_data_summary,
        "backtests": backtest_summary,
        "reports": report_summary,
        "generated_at": datetime.now().isoformat(sep=" "),
    }
