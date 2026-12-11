"""回测摘要缓存与锁的唯一所有者。"""
from __future__ import annotations

import threading
import time

from strategy_studio.modules import is_module_enabled

_SUMMARY_CACHE_TTL = 5  # 秒

_summary_cache_lock = threading.Lock()

_summary_cache: dict[str, tuple[float, object]] = {}

def _get_cached(key: str) -> object | None:
    with _summary_cache_lock:
        entry = _summary_cache.get(key)
        if entry and (time.monotonic() - entry[0]) < _SUMMARY_CACHE_TTL:
            return entry[1]
    return None

def _set_cached(key: str, data: object) -> None:
    with _summary_cache_lock:
        _summary_cache[key] = (time.monotonic(), data)

def invalidate_summary_cache() -> None:
    """任务提交/完成/删除后调用，清除摘要缓存。"""
    with _summary_cache_lock:
        _summary_cache.clear()
    # 性能优化：dashboard snapshot 缓存键依赖 (job_limit, report_limit)，所有任务
    # 状态变化都会让历史聚合过期；统一在这里清理，避免 6s 内 dashboard 看到陈旧数据。
    if not is_module_enabled("dashboard"):
        return
    try:
        from strategy_studio.domains.dashboard import invalidate_dashboard_snapshot_cache
        invalidate_dashboard_snapshot_cache()
    except Exception:
        # 写路径不应因为清理失败而失败；TTL 6s 内也会自然过期。
        pass
