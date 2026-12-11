"""单标的与合约池研究结果缓存。"""
from __future__ import annotations

import hashlib
import pickle
from datetime import UTC, datetime
from pathlib import Path
from loguru import logger
from strategy_studio.core.research_prices import RESEARCH_CALCULATION_VERSION
from strategy_studio.core.runtime_config import PROJECT_ROOT
from strategy_studio.application.tasks.models import (
    SignalBacktestTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
)

def _single_symbol_in_memory_cache_path(task: SignalBacktestTaskConfig) -> Path:
    """单合约内存通道本地缓存路径；按 (symbol, interval, signal, parameters) 切片。"""

    base = PROJECT_ROOT / "data" / "cli_single_cache" / task.symbol.upper()
    base.mkdir(parents=True, exist_ok=True)
    return base

def _try_load_single_symbol_cache(
    task: SignalBacktestTaskConfig,
) -> dict[str, object] | None:
    cache_path = _single_symbol_in_memory_cache_path(task) / "kline_and_events.pkl"
    if not cache_path.exists():
        return None
    try:
        payload = pickle.loads(cache_path.read_bytes())
    except Exception as exc:
        logger.warning("单合约缓存读取失败: path={} error={}", cache_path, exc)
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get("calculation_version") != RESEARCH_CALCULATION_VERSION:
        return None
    snapshot = payload.get("snapshot")
    events = payload.get("events") or []
    if snapshot is None:
        return None
    return {"snapshot": snapshot, "events": list(events)}

def _write_single_symbol_cache(
    task: SignalBacktestTaskConfig,
    *,
    snapshot: object,
    events: list[object],
) -> None:
    cache_path = _single_symbol_in_memory_cache_path(task) / "kline_and_events.pkl"
    payload = {"snapshot": snapshot, "events": events, "saved_at": datetime.now(UTC).isoformat(), "calculation_version": RESEARCH_CALCULATION_VERSION}
    try:
        cache_path.write_bytes(pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL))
        logger.info("单合约缓存已落盘: path={}", cache_path)
    except Exception as exc:
        logger.warning("单合约缓存写入失败: path={} error={}", cache_path, exc)

def _pool_cache_dir(task: SymbolPoolSignalBacktestTaskConfig) -> Path:
    """合约池内存通道的本地缓存目录（按 pool + signal_key + params 切片）。"""

    base = PROJECT_ROOT / "data" / "cli_pool_cache" / task.symbol_pool
    base.mkdir(parents=True, exist_ok=True)
    return base

def _try_load_pool_cache(
    cache_dir: Path,
    task: SymbolPoolSignalBacktestTaskConfig,
    specs,
) -> tuple[dict[str, dict[str, object]], dict[str, list[object]], list[str]] | None:
    """尝试从本地 pickle 缓存读取 K 线 + 信号事件。"""

    cache_key = _pool_cache_key(task)
    cache_path = cache_dir / f"{cache_key}.pkl"
    if not cache_path.exists():
        return None
    try:
        payload = pickle.loads(cache_path.read_bytes())
    except Exception as exc:
        logger.warning("合约池缓存读取失败，忽略: path={} error={}", cache_path, exc)
        return None
    if not isinstance(payload, dict) or payload.get("cache_key") != cache_key:
        return None
    price_frames = payload.get("price_frames") or {}
    signal_events = payload.get("signal_events") or {}
    if not isinstance(price_frames, dict) or not isinstance(signal_events, dict):
        return None
    expected = {str(spec.symbol).upper() for spec in specs}
    cached_symbols = set(price_frames.keys())
    missing = sorted(expected - cached_symbols)
    return price_frames, signal_events, missing

def _write_pool_cache(
    cache_dir: Path,
    task: SymbolPoolSignalBacktestTaskConfig,
    specs,
    price_frames: dict[str, dict[str, object]],
    signal_events: dict[str, list[object]],
) -> None:
    """把本次预加载的 K 线 + 信号事件落到本地 pickle。"""

    cache_key = _pool_cache_key(task)
    cache_path = cache_dir / f"{cache_key}.pkl"
    payload = {
        "cache_key": cache_key,
        "saved_at": datetime.now(UTC).isoformat(),
        "price_frames": price_frames,
        "signal_events": signal_events,
    }
    try:
        cache_path.write_bytes(pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL))
        logger.info("合约池缓存已落盘: path={} symbols={}", cache_path, len(price_frames))
    except Exception as exc:
        logger.warning("合约池缓存写入失败: path={} error={}", cache_path, exc)

def _pool_cache_key(task: SymbolPoolSignalBacktestTaskConfig) -> str:
    """按合约池 + 信号 + 参数生成稳定 cache key。"""

    import hashlib
    import json

    payload = {
        "calculation_version": RESEARCH_CALCULATION_VERSION,
        "pool": task.symbol_pool,
        "signal": task.signal_key,
        "interval": task.interval,
        "parameters": task.signal_parameters or {},
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]
