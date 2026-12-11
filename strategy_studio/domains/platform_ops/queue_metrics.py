from __future__ import annotations

"""平台队列时序指标服务。

聚合 ``backtest_jobs`` / ``data_ingestion_jobs`` 在指定时间窗口内的桶内
计数（queued / running / failed / completed），并按 ``bucket_minutes`` 切
分桶，返回时序数组。前端 sparkline 用真实数据替换之前的硬编码占位。
"""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
import math

from sqlalchemy import select

from strategy_studio.modules import get_active_module_graph, is_worker_queue_enabled
from strategy_studio.persistence.models import BacktestJob, DataIngestionJob
from strategy_studio.persistence.session import open_session


DEFAULT_WINDOW_HOURS = 24
DEFAULT_BUCKET_MINUTES = 60
MIN_BUCKET_MINUTES = 5
MAX_BUCKET_MINUTES = 240
DEFAULT_RANGE_PRESET = "24h"
QUEUE_AXIS_UNIT = "jobs/min"
QUEUE_RANGE_PRESETS: dict[str, dict[str, object]] = {
    "6h": {"label": "近 6 小时", "window_hours": 6, "bucket_minutes": 15},
    "24h": {"label": "近 24 小时", "window_hours": 24, "bucket_minutes": 60},
    "7d": {"label": "近 7 天", "window_hours": 168, "bucket_minutes": 240},
}


def list_queue_range_options() -> list[dict[str, object]]:
    """返回运行维护页队列趋势可选范围。"""

    return [
        {
            "value": value,
            "label": str(config["label"]),
            "window_hours": int(config["window_hours"]),
            "bucket_minutes": int(config["bucket_minutes"]),
        }
        for value, config in QUEUE_RANGE_PRESETS.items()
    ]


def _normalize_window(window_hours: int | None) -> int:
    if not window_hours or window_hours < 1:
        return DEFAULT_WINDOW_HOURS
    if window_hours > 168:
        return 168
    return int(window_hours)


def _normalize_bucket(bucket_minutes: int | None) -> int:
    if bucket_minutes is None:
        return DEFAULT_BUCKET_MINUTES
    if bucket_minutes < MIN_BUCKET_MINUTES:
        return MIN_BUCKET_MINUTES
    if bucket_minutes > MAX_BUCKET_MINUTES:
        return MAX_BUCKET_MINUTES
    return int(bucket_minutes)


def _normalize_range_preset(range_preset: str | None) -> str:
    if not range_preset:
        return DEFAULT_RANGE_PRESET
    normalized = range_preset.strip().lower()
    if normalized in QUEUE_RANGE_PRESETS:
        return normalized
    return DEFAULT_RANGE_PRESET


def _round_axis_value(value: float) -> float:
    """按数值量级保留刻度精度，避免 0.1 这类小吞吐量被四舍五入为 0。"""

    if value == 0:
        return 0
    if value >= 1:
        return round(value, 2)
    precision = max(2, abs(math.floor(math.log10(abs(value)))) + 1)
    return round(value, precision)


def _nice_axis_ceiling(value: float) -> float:
    """把真实最大值上取整到易读刻度。

    队列吞吐量可能是 0.13 jobs/min，也可能是几百 jobs/min。这里采用
    1 / 2 / 3 / 5 / 10 的分段，既能覆盖截图中的 300 / 150 / 0 轴，也
    能让低吞吐量环境显示 0.2 / 0.1 / 0 这类真实比例。
    """

    if not math.isfinite(value) or value <= 0:
        return 0

    magnitude = 10 ** math.floor(math.log10(value))
    normalized = value / magnitude
    for step in (1, 2, 3, 5, 10):
        if normalized <= step:
            return _round_axis_value(step * magnitude)
    return _round_axis_value(10 * magnitude)


def _build_chart_axis(max_jobs_per_minute: float) -> dict[str, object]:
    """返回前端队列趋势图使用的统一 Y 轴口径。"""

    axis_max = _nice_axis_ceiling(max_jobs_per_minute)
    axis_mid = _round_axis_value(axis_max / 2) if axis_max > 0 else 0
    return {
        "unit": QUEUE_AXIS_UNIT,
        "min": 0,
        "mid": axis_mid,
        "max": axis_max,
        "ticks": [axis_max, axis_mid, 0],
    }


def fetch_queue_timeseries(
    window_hours: int | None = None,
    bucket_minutes: int | None = None,
    range_preset: str | None = None,
) -> dict[str, object]:
    """返回队列时序样本。

    每条样本形如 ``{bucket_at, queued, running, failed, completed, jobs_per_minute}``；按
    ``bucket_at`` 升序排列。``queued`` / ``running`` 是桶内新增提交数；
    ``failed`` / ``completed`` 是桶内终态计数。
    """

    preset_key = _normalize_range_preset(range_preset)
    preset = QUEUE_RANGE_PRESETS[preset_key]
    # range_preset 给前端下拉提供稳定口径；显式 query 参数仍允许调试端覆盖。
    window = _normalize_window(window_hours if window_hours is not None else int(preset["window_hours"]))
    bucket = _normalize_bucket(bucket_minutes if bucket_minutes is not None else int(preset["bucket_minutes"]))
    now = datetime.now(UTC)
    window_start = now - timedelta(hours=window)
    bucket_delta = timedelta(minutes=bucket)

    with open_session() as session:
        backtest_rows = session.execute(
            select(
                BacktestJob.status,
                BacktestJob.submitted_at,
                BacktestJob.completed_at,
            ).where(BacktestJob.submitted_at >= window_start)
        ).all() if is_worker_queue_enabled("backtest") else []
        ingestion_rows = session.execute(
            select(
                DataIngestionJob.status,
                DataIngestionJob.requested_at,
                DataIngestionJob.completed_at,
            ).where(DataIngestionJob.requested_at >= window_start)
        ).all() if is_worker_queue_enabled("market_data") else []

    def _bucket_key(value: datetime | None) -> str:
        if value is None:
            return ""
        # 取整到 bucket 边界
        epoch_seconds = int(value.timestamp())
        bucket_index = (epoch_seconds // (bucket * 60)) * (bucket * 60)
        return datetime.fromtimestamp(bucket_index, tz=UTC).isoformat(sep=" ")

    aggregated: dict[str, dict[str, int]] = defaultdict(
        lambda: {"queued": 0, "running": 0, "failed": 0, "completed": 0}
    )

    def _accumulate(rows) -> None:
        for status, submitted_at, completed_at in rows:
            bucket_at = _bucket_key(submitted_at)
            if not bucket_at:
                continue
            if status in {"queued", "pending"}:
                aggregated[bucket_at]["queued"] += 1
            elif status in {"running", "started"}:
                aggregated[bucket_at]["running"] += 1
            elif status in {"failed", "error"}:
                aggregated[bucket_at]["failed"] += 1
            elif status in {"succeeded", "completed"}:
                aggregated[bucket_at]["completed"] += 1

    _accumulate(backtest_rows)
    _accumulate(ingestion_rows)

    samples = []
    max_jobs_per_minute = 0.0
    for bucket_at, counts in sorted(aggregated.items()):
        total_jobs = counts["queued"] + counts["running"] + counts["failed"] + counts["completed"]
        jobs_per_minute = round(total_jobs / bucket, 2)
        max_jobs_per_minute = max(max_jobs_per_minute, jobs_per_minute)
        samples.append(
            {
                "bucket_at": bucket_at,
                "queued": counts["queued"],
                "running": counts["running"],
                "failed": counts["failed"],
                "completed": counts["completed"],
                "jobs_per_minute": jobs_per_minute,
            }
        )

    return {
        "enabled_queues": list(get_active_module_graph().enabled_worker_queues),
        "window_hours": window,
        "bucket_minutes": bucket,
        "range_preset": preset_key,
        "range_label": str(preset["label"]),
        "range_options": list_queue_range_options(),
        "max_jobs_per_minute": round(max_jobs_per_minute, 2),
        "chart_axis": _build_chart_axis(max_jobs_per_minute),
        "samples": samples,
        "generated_at": now.isoformat(sep=" "),
    }
