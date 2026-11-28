"""宏观数据用例：序列目录 / 图表摘要 / 点序列 / 同步 / 入队。"""

from __future__ import annotations

from strategy_studio.domains.macro_data.service import (
    check_macro_series_quality,
    fetch_macro_chart_summary,
    fetch_macro_points,
    fetch_macro_points_batch as _domain_fetch_macro_points_batch,
)
from strategy_studio.domains.macro_data.service import (
    fetch_macro_series_catalog,
    sync_macro_series_batch,
)
from strategy_studio.domains.market_data.sync import (
    enqueue_macro_sync as _domain_enqueue_macro_sync,
)


__all__ = [
    "get_macro_series_catalog",
    "get_macro_chart_summary",
    "get_macro_workspace",
    "get_macro_points",
    "fetch_macro_points_batch",
    "sync_macro_series",
    "sync_macro_series_via_sync_batch",
    "check_macro_series",
    "enqueue_macro_sync",
]


def get_macro_series_catalog() -> list[dict[str, object]]:
    return fetch_macro_series_catalog()


def get_macro_chart_summary() -> dict[str, object]:
    return fetch_macro_chart_summary()


def get_macro_workspace() -> dict[str, object]:
    """组合序列目录 + 图表摘要，给前端单次请求。"""

    return {
        "series": fetch_macro_series_catalog(),
        "chart_summary": fetch_macro_chart_summary(),
    }


def get_macro_points(
    *,
    series_key: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    return fetch_macro_points(
        series_key=series_key, start=start, end=end, limit=limit
    )


def sync_macro_series(*, series_keys: list[str] | None = None) -> dict[str, object]:
    """同步宏观序列数据，返回 ``status / series_count / failed_count / results``。"""

    return sync_macro_series_batch(series_keys=series_keys)


def check_macro_series() -> dict[str, object]:
    """检查宏观序列覆盖与新鲜度，返回 ``status / series_count / series`` 等。"""

    return check_macro_series_quality()


def fetch_macro_points_batch(
    *,
    series_keys: list[str],
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> list[dict[str, object]]:
    """批量读取多序列点序列，用于仪表盘批量比对。"""

    return _domain_fetch_macro_points_batch(
        series_keys, start=start, end=end, limit=limit
    )


def sync_macro_series_via_sync_batch(
    *, series_keys: list[str] | None = None
) -> dict[str, object]:
    """与既有 :func:`sync_macro_series` 等价的薄包装；保留别名以兼容
    既有调用方。
    """

    return sync_macro_series_batch(series_keys=series_keys)


def enqueue_macro_sync(*, category: str | None = None) -> dict[str, object]:
    """异步入队宏观同步任务，由 Worker 后台逐序列执行。"""

    return _domain_enqueue_macro_sync(category=category)