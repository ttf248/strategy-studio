"""信号目录和研究数据集缓存的唯一所有者。"""
from __future__ import annotations

from strategy_studio.core.cache import TTLCache
from strategy_studio.domains.signals.definitions import SIGNAL_DEFINITIONS

# 目录缓存 60 秒；研究数据集缓存 2.5 秒，分页在同一数据集内完成。
_signal_definitions_cache = TTLCache(default_ttl_seconds=60.0)

_recent_segments_dataset_cache = TTLCache(default_ttl_seconds=2.5, max_entries=8)

_equity_curve_dataset_cache = TTLCache(default_ttl_seconds=2.5, max_entries=4)

def invalidate_recent_segments_dataset_cache() -> None:
    """主动失效信号段 dataset 缓存：写新段、删除合约或刷新后台计算时调用。"""

    _recent_segments_dataset_cache.invalidate()
    _equity_curve_dataset_cache.invalidate()

def list_signal_definitions() -> list[dict[str, object]]:
    cached = _signal_definitions_cache.get("signal_definitions")
    if cached is not None:
        return cached  # type: ignore[return-value]
    payload = [definition.to_dict() for definition in SIGNAL_DEFINITIONS.values()]
    _signal_definitions_cache.set("signal_definitions", payload)
    return payload

def invalidate_signal_definitions_cache() -> None:
    """动态注册新信号后调用：清空信号目录缓存。"""

    _signal_definitions_cache.invalidate()
