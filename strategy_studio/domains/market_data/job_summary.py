from __future__ import annotations

"""行情任务汇总工具。

这里集中放置不依赖数据库会话的任务状态、失败计数和跳过样本归并规则。
CLI 编排器和行情 worker 都会读取同一批 ``summary_json`` 字段，放在一处可以
避免两边对“下载失败 / 派生失败 / 今日跳过”的口径逐渐分叉。
"""

from typing import Any


def final_status_from_item_statuses(
    statuses: list[str],
    *,
    default_completed_status: str,
) -> str:
    if any(status == "cancelled" for status in statuses):
        return "cancelled"
    failed_count = sum(1 for status in statuses if status in {"failed", "partially_failed"})
    if failed_count >= len(statuses) and statuses:
        return "failed"
    if failed_count > 0:
        return "partially_failed"
    return default_completed_status


def normalize_child_job_ids(values: object) -> list[int]:
    normalized: list[int] = []
    if not isinstance(values, list | tuple):
        return normalized
    for raw_value in values:
        try:
            child_id = int(raw_value or 0)
        except (TypeError, ValueError):
            continue
        if child_id > 0 and child_id not in normalized:
            normalized.append(child_id)
    return normalized


def summary_failure_counts(summary: dict[str, Any]) -> dict[str, int]:
    """从任务 summary 中拆出下载失败、派生失败和跳过数量。"""

    failed = int(summary.get("symbols_failed") or summary.get("failed_symbols") or 0)
    derivative_failed = int(
        summary.get("symbols_derivative_failed")
        or summary.get("derivative_failed_symbols")
        or summary.get("derivative_failed")
        or 0
    )
    skipped = int(
        summary.get("symbols_skipped")
        or summary.get("skipped_symbols")
        or summary.get("symbols_skipped_by_process_date")
        or 0
    )
    if failed or derivative_failed or skipped:
        return {
            "symbols_failed": failed,
            "symbols_derivative_failed": derivative_failed,
            "symbols_skipped": skipped,
        }

    workflow_results = summary.get("workflow_results")
    if isinstance(workflow_results, list):
        for step in workflow_results:
            if not isinstance(step, dict):
                continue
            step_counts = summary_failure_counts(step)
            failed += step_counts["symbols_failed"]
            derivative_failed += step_counts["symbols_derivative_failed"]
            skipped += step_counts["symbols_skipped"]
    return {
        "symbols_failed": failed,
        "symbols_derivative_failed": derivative_failed,
        "symbols_skipped": skipped,
    }


def skipped_symbol_samples(summary: dict[str, Any], *, limit: int = 5) -> list[str]:
    samples: list[str] = []

    def append(value: object) -> None:
        text = str(value or "").strip()
        if text and text not in samples and len(samples) < limit:
            samples.append(text)

    for key in (
        "skipped_symbol_samples",
        "skipped_symbols_by_process_date",
        "download_skipped_symbols_by_watermark",
        "skipped_symbols",
    ):
        raw_values = summary.get(key)
        if isinstance(raw_values, list | tuple):
            for raw_value in raw_values:
                append(raw_value)
        elif isinstance(raw_values, str):
            for raw_value in raw_values.split(","):
                append(raw_value)

    workflow_results = summary.get("workflow_results")
    if isinstance(workflow_results, list):
        for step in workflow_results:
            if len(samples) >= limit:
                break
            if isinstance(step, dict):
                for raw_value in skipped_symbol_samples(step, limit=limit):
                    append(raw_value)
    return samples


def child_skipped_symbol_samples(children: list[object], *, limit: int = 5) -> list[str]:
    samples: list[str] = []
    for child in children:
        if len(samples) >= limit:
            break
        for raw_value in skipped_symbol_samples(dict(getattr(child, "summary_json", None) or {}), limit=limit):
            if raw_value not in samples:
                samples.append(raw_value)
            if len(samples) >= limit:
                break
    return samples


def summarize_ingestion_children(
    children: list[object],
    *,
    terminal_statuses: set[str],
    success_statuses: set[str],
    include_non_terminal_summary_counts: bool = False,
    count_skipped_status: bool = True,
) -> dict[str, int]:
    """按业务阶段统计批量行情子任务，避免把派生失败误报为下载失败。"""

    failed = 0
    derivative_failed = 0
    skipped = 0
    for child in children:
        child_status = str(getattr(child, "status", None) or "")
        counts = summary_failure_counts(dict(getattr(child, "summary_json", None) or {}))
        if include_non_terminal_summary_counts or child_status in terminal_statuses:
            failed += counts["symbols_failed"]
            derivative_failed += counts["symbols_derivative_failed"]
            skipped += counts["symbols_skipped"]
        if child_status not in terminal_statuses:
            continue
        if count_skipped_status and child_status == "skipped" and not counts["symbols_skipped"]:
            skipped += 1
        if child_status in success_statuses:
            continue
        if counts["symbols_failed"] or counts["symbols_derivative_failed"]:
            continue
        message = str(getattr(child, "error_message", None) or "")
        if "派生" in message or "K 线已入库" in message or "K线已入库" in message:
            derivative_failed += 1
        else:
            failed += 1
    return {
        "symbols_failed": failed,
        "symbols_derivative_failed": derivative_failed,
        "symbols_skipped": skipped,
    }


def aggregate_child_timing_summary(children: list[object]) -> dict[str, Any]:
    """从子任务 summary_json 中聚合逐标的耗时数据和子阶段耗时。"""

    all_symbol_timings: list[dict[str, Any]] = []
    sub_stage: dict[str, float] = {
        "frame_seconds": 0.0,
        "indicator_seconds": 0.0,
        "signal_seconds": 0.0,
        "bulk_load_seconds": 0.0,
    }
    for child in children:
        child_summary = dict(getattr(child, "summary_json", None) or {})
        child_timings = child_summary.get("symbol_timings")
        if isinstance(child_timings, list):
            all_symbol_timings.extend(child_timings)
        child_timing = dict(child_summary.get("timing") or {})
        for key in sub_stage:
            sub_stage[key] += float(child_timing.get(key) or 0.0)

    result: dict[str, Any] = {}
    if all_symbol_timings:
        result["symbol_timings"] = all_symbol_timings[:200]
    if any(v > 0 for v in sub_stage.values()):
        result["sub_stage_timing"] = {k: round(v, 3) for k, v in sub_stage.items()}
    return result
