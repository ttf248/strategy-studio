from __future__ import annotations

"""Signals 页面面向读取的组合接口。

这里刻意复用既有、已充分回归的筛选服务；列表与 KPI 使用同一数据集 TTL，
组合接口消除浏览器重复请求。事实表是研究统计的唯一数据源。
"""

from hashlib import sha256
import json
from threading import Lock
from typing import Any, Callable

from sqlalchemy import func, select, text

from strategy_studio.persistence.models import SymbolPool, SymbolPoolMember
from strategy_studio.persistence.session import open_session
from strategy_studio.core.cache import TTLCache
from strategy_studio.domains.market_data.service import fetch_price_bars

from strategy_studio.domains.signals.segment_queries import fetch_recent_signal_segment_trade_records, fetch_recent_signal_segments, _attach_recent_segment_benchmark_returns
from strategy_studio.domains.signals.equity_queries import fetch_recent_signal_segment_equity_curve
from strategy_studio.domains.signals.query_cache import list_signal_definitions, invalidate_recent_segments_dataset_cache
from strategy_studio.persistence.repositories.signal_filter_presets import list_filter_presets


_CONTROL_FIELDS = {"page", "page_size", "sort_by", "sort_order", "query_key", "data_version", "resolution", "extras"}
_QUERY_LOCKS = tuple(Lock() for _ in range(64))
_REVISION_LOCK = Lock()
_cache_revision: int | None = None
_SIGNAL_DATA_VERSION_SQL = text("SELECT shard, revision FROM signal_data_versions ORDER BY shard")
_benchmark_bars_cache = TTLCache(2.5, max_entries=16)


class StaleSignalDataVersion(ValueError):
    pass


def _query_lock(query_key: str) -> Lock:
    return _QUERY_LOCKS[int(query_key[:8], 16) % len(_QUERY_LOCKS)]


def normalize_signal_segment_query(payload: dict[str, Any]) -> tuple[dict[str, Any], str]:
    normalized = {key: value for key, value in payload.items() if value is not None and key != "extras"}
    if "benchmark_symbol" in normalized:
        normalized["benchmark_symbol"] = str(normalized["benchmark_symbol"]).strip().upper()
        if not normalized["benchmark_symbol"]:
            raise ValueError("基准代码不能为空。")
    signal_keys = normalized.pop("signal_keys", None)
    legacy_signal_key = normalized.pop("signal_key", None)
    if signal_keys:
        normalized["signal_keys"] = list(dict.fromkeys(str(key).strip() for key in signal_keys if str(key).strip()))
    elif legacy_signal_key:
        normalized["signal_keys"] = [str(legacy_signal_key).strip()]
    if normalized.get("capital_limits"):
        normalized["capital_limits"] = {
            str(key).upper(): float(value)
            for key, value in sorted(normalized["capital_limits"].items())
            if value is not None
        }
    fingerprint_payload = {key: value for key, value in normalized.items() if key not in _CONTROL_FIELDS}
    encoded = json.dumps(fingerprint_payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return normalized, sha256(encoded.encode("utf-8")).hexdigest()


def latest_signal_data_version() -> int:
    """读取 PostgreSQL 语句级触发器维护的研究数据版本。"""
    with open_session() as session:
        if session.get_bind().dialect.name != "postgresql":
            return 0
        rows = sorted(
            (int(shard), int(revision))
            for shard, revision in session.execute(_SIGNAL_DATA_VERSION_SQL).all()
        )
        if not rows:
            raise RuntimeError("signal_data_versions 尚未初始化，请先执行数据库迁移。")
        # API number 使用 JavaScript 安全整数范围；版本号是 opaque token。
        return int(sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()[:13], 16)


def _invalidate_query_caches() -> None:
    invalidate_recent_segments_dataset_cache()
    _benchmark_bars_cache.invalidate()


def _read_consistently(query_key: str, read: Callable[[], dict[str, Any]], requested_version: int | None = None) -> tuple[dict[str, Any], int]:
    global _cache_revision
    with _query_lock(query_key):
        for _ in range(2):
            version = latest_signal_data_version()
            with _REVISION_LOCK:
                if not version or _cache_revision != version:
                    _invalidate_query_caches()
                    _cache_revision = version
            if requested_version not in (None, 0, version):
                raise StaleSignalDataVersion(f"signals 数据版本已从 {requested_version} 更新为 {version}")
            result = read()
            current_version = latest_signal_data_version()
            if current_version == version:
                return result, version
            # 查询过程中发生提交，不能把旧数据写入新版本缓存。
            with _REVISION_LOCK:
                _invalidate_query_caches()
        raise StaleSignalDataVersion("signals 数据版本已从查询开始时更新，请刷新后重试。")


def _service_kwargs(normalized: dict[str, Any], *, include_paging: bool = False) -> dict[str, Any]:
    allowed = {
        "days", "signal_keys", "market", "symbol_pool", "closed", "start_year", "end_year",
        "start_date", "end_date", "direction", "min_holding_days", "max_holding_days",
        "min_direction_return", "max_direction_return", "min_win_rate", "min_signal_count",
        "event_type", "symbol", "capital_limits",
    }
    if include_paging:
        allowed.update({"page", "page_size", "sort_by", "sort_order"})
    return {key: value for key, value in normalized.items() if key in allowed}


def fetch_signal_segment_search(payload: dict[str, Any]) -> dict[str, Any]:
    normalized, query_key = normalize_signal_segment_query(payload)
    # 完整统计继续以事实表为准，读模型不能替代持仓盯市和资金约束口径。
    def read() -> dict[str, Any]:
        result = fetch_recent_signal_segments(
            include_summary=True, force_full_fetch=True, **_service_kwargs(normalized, include_paging=True),
        )
        benchmark_symbol = str(normalized.get("benchmark_symbol") or "510300.SS")
        if benchmark_symbol != "510300.SS":
            # 基础信号统计与基准无关；复制页数据后附加基准，禁止污染共享 dataset 缓存。
            items = [dict(item) for item in result.get("items", [])]
            with open_session() as session:
                _attach_recent_segment_benchmark_returns(session, items, benchmark_symbol=benchmark_symbol)
            result = {**result, "items": items}
        return {**result, "benchmark_symbol": benchmark_symbol}
    result, version = _read_consistently(query_key, read)
    return {**result, "summary": result.get("summary", {}), "top_symbols": result.get("top_symbols", []),
            "capital_excluded_count": result.get("capital_excluded_count", 0),
            "capital_excluded_by_currency": result.get("capital_excluded_by_currency", {}),
            "query_key": query_key, "data_version": version}


def fetch_signal_segment_equity(payload: dict[str, Any]) -> dict[str, Any]:
    normalized, query_key = normalize_signal_segment_query(payload)
    def read() -> dict[str, Any]:
        result = dict(fetch_recent_signal_segment_equity_curve(
            **_service_kwargs(normalized), resolution=str(normalized.get("resolution") or "auto"),
        ))
        points = list(result.get("points") or [])
        bars = []
        if points:
            start = str(points[0].get("time") or "")[:10]
            end = str(points[-1].get("time") or "")[:10]
            bars = _benchmark_bars_cache.cached(f"{start}:{end}", lambda: fetch_price_bars(
                symbol="510300.SS", interval="1d", start=start, end=end, limit=10_000,
            ))
        result["benchmark_bars"] = bars
        return result
    result, version = _read_consistently(query_key, read, normalized.get("data_version"))
    return {**result, "query_key": query_key, "data_version": version}


def fetch_signal_segment_trades(payload: dict[str, Any]) -> dict[str, Any]:
    normalized, query_key = normalize_signal_segment_query(payload)
    kwargs = _service_kwargs(normalized, include_paging=True)
    kwargs.pop("sort_by", None)
    kwargs.pop("sort_order", None)
    result, version = _read_consistently(query_key, lambda: fetch_recent_signal_segment_trade_records(**kwargs), normalized.get("data_version"))
    return {**result, "query_key": query_key, "data_version": version}


def fetch_signal_segment_options() -> dict[str, Any]:
    definitions = list_signal_definitions()
    with open_session() as session:
        pool_rows = list(session.execute(
            select(SymbolPool, func.count(SymbolPoolMember.id))
            .outerjoin(SymbolPoolMember, SymbolPoolMember.pool_id == SymbolPool.id)
            .where(SymbolPool.is_active.is_(True))
            .group_by(SymbolPool.id)
            .order_by(SymbolPool.name)
        ))
        presets = list_filter_presets(session)
    event_types = sorted({
        str(event_type)
        for definition in definitions
        for event_type in definition.get("event_types", [])
        if str(event_type)
    })
    return {
        "signal_options": [
            {"key": item["key"], "label": item["display_name"]}
            for item in sorted(definitions, key=lambda item: str(item["display_name"]))
        ],
        "market_options": [
            {"key": "CN", "label": "A股"}, {"key": "HK", "label": "港股"},
            {"key": "JP", "label": "日股"}, {"key": "US", "label": "美股"},
        ],
        "symbol_pool_options": [
            {
                "key": pool.pool_key, "label": pool.name, "symbol_count": int(count or 0),
                "market_code": pool.market_code, "is_default": bool(pool.metadata_json.get("is_default")),
            }
            for pool, count in pool_rows
        ],
        "presets": presets,
        "event_type_options": [{"key": value, "label": value} for value in event_types],
        "data_version": latest_signal_data_version(),
    }
