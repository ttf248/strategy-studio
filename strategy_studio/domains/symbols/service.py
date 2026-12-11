from __future__ import annotations

"""标的池服务层。"""

import json
from datetime import date
from pathlib import Path
import re

from sqlalchemy import delete, select

from strategy_studio.persistence.models import (
    Instrument,
    MarketDataSeries,
    MarketDataSignalEvent,
    MarketDataSignalPoint,
    MarketDataSignalSegment,
    SignalCalculationRun,
    SymbolPool,
)
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.symbol_pools import (
    add_symbol_pool_member,
    create_symbol_pool,
    delete_symbol_pool,
    delete_symbol_pool_member,
    get_symbol_pool,
    get_symbol_pool_detail,
    get_symbol_pool_member,
    list_symbol_pools as _list_symbol_pools,
    replace_managed_symbol_pools,
    replace_symbol_pool_from_payload,
    update_symbol_pool,
    update_symbol_pool_member,
)
from strategy_studio.domains.symbols.csv_import import parse_symbol_pool_csv

SNAPSHOT_PATH = Path(__file__).resolve().parent / "symbol_pools_snapshot.json"
POOL_KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
SUPPORTED_MARKET_CODES = frozenset({"", "US", "HK", "CN", "JP"})
FIXED_SYMBOL_POOL_KEYS = (
    "a_share_bull_2014_2015_hot",
    "a_share_bull_2020_2021_hot",
    "a_share_ai_chain_2026_hot",
    "cn_hk_ev_chain_2026_focus",
    "global_indices",
)
RETIRED_SYMBOL_POOL_KEYS = (
    "a_share_index_industry_etf_2026_hot",
)


def load_symbol_pool_snapshot() -> dict[str, object]:
    """读取仓库内指数成分股快照。"""

    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def default_symbol_pool_key() -> str:
    snapshot = load_symbol_pool_snapshot()
    return str(snapshot.get("default_pool_key") or "nasdaq_100")


def seed_symbol_pools() -> dict[str, object]:
    """把仓库快照写入数据库；init-db 与测试可重复调用。"""

    snapshot = load_symbol_pool_snapshot()
    with managed_session() as session:
        cleanup_result = cleanup_retired_symbol_pools(session)
        result = replace_managed_symbol_pools(
            session,
            snapshot,
            fixed_pool_keys=FIXED_SYMBOL_POOL_KEYS,
        )
    return {**result, **cleanup_result}


def cleanup_retired_symbol_pools(session) -> dict[str, object]:
    """清理已从仓库快照退役的内置池及其成员信号数据。

    清理只按退役池成员定位信号衍生表，不删除 K 线、指标或仍可能被其他流程复用的
    instrument/series 事实数据。
    """

    deleted_pools = 0
    deleted_members = 0
    deleted_points = 0
    deleted_events = 0
    deleted_segments = 0
    deleted_runs = 0
    affected_symbols: set[str] = set()

    for pool_key in RETIRED_SYMBOL_POOL_KEYS:
        pool = get_symbol_pool(session, pool_key, active_only=False)
        if pool is None:
            continue
        pool_symbols = {
            str(member.symbol or "").strip().upper()
            for member in pool.members
            if str(member.symbol or "").strip()
        }
        affected_symbols.update(pool_symbols)
        series_ids = _series_ids_for_symbols(session, pool_symbols)
        if series_ids:
            point_result = session.execute(
                delete(MarketDataSignalPoint).where(
                    MarketDataSignalPoint.series_id.in_(series_ids)
                )
            )
            event_result = session.execute(
                delete(MarketDataSignalEvent).where(
                    MarketDataSignalEvent.series_id.in_(series_ids)
                )
            )
            segment_result = session.execute(
                delete(MarketDataSignalSegment).where(
                    MarketDataSignalSegment.series_id.in_(series_ids)
                )
            )
            run_result = session.execute(
                delete(SignalCalculationRun).where(
                    SignalCalculationRun.series_id.in_(series_ids)
                )
            )
            deleted_points += max(0, int(point_result.rowcount or 0))
            deleted_events += max(0, int(event_result.rowcount or 0))
            deleted_segments += max(0, int(segment_result.rowcount or 0))
            deleted_runs += max(0, int(run_result.rowcount or 0))

        deleted_members += len(pool.members)
        delete_symbol_pool(session, pool)
        deleted_pools += 1

    return {
        "retired_pool_count": len(RETIRED_SYMBOL_POOL_KEYS),
        "deleted_retired_pool_count": deleted_pools,
        "deleted_retired_member_count": deleted_members,
        "deleted_retired_symbol_count": len(affected_symbols),
        "deleted_retired_signal_points": deleted_points,
        "deleted_retired_signal_events": deleted_events,
        "deleted_retired_signal_segments": deleted_segments,
        "deleted_retired_signal_runs": deleted_runs,
    }


def _series_ids_for_symbols(session, symbols: set[str]) -> list[int]:
    if not symbols:
        return []
    rows = session.execute(
        select(MarketDataSeries.id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .where(Instrument.symbol.in_(sorted(symbols)))
    )
    return [int(series_id) for series_id in rows.scalars().all()]


def ensure_fixed_symbol_pools() -> dict[str, object]:
    """把缺失的固定研究池按仓库快照写入数据库。

    已存在的固定池保持不动；完整重建仍由 ``seed_symbol_pools`` 负责。这样旧库
    在第一次读取合约池或 signals 页面时即可补齐新增固定池，不触碰在线更新池。
    """

    snapshot = load_symbol_pool_snapshot()
    fixed_payloads = {
        str(pool.get("pool_key") or "").strip(): pool
        for pool in snapshot.get("pools", [])
        if isinstance(pool, dict)
        and str(pool.get("pool_key") or "").strip() in FIXED_SYMBOL_POOL_KEYS
    }
    missing_payloads: list[dict[str, object]] = []
    with managed_session() as session:
        cleanup_result = cleanup_retired_symbol_pools(session)
        existing_pools = list(
            session.execute(
                select(SymbolPool).where(SymbolPool.pool_key.in_(FIXED_SYMBOL_POOL_KEYS))
            ).scalars()
        )
        existing_keys = {pool.pool_key for pool in existing_pools}
        for pool in existing_pools:
            metadata = dict(pool.metadata_json or {})
            if not metadata.get("fixed") or not metadata.get("managed"):
                pool.metadata_json = {**metadata, "managed": True, "fixed": True}
        missing_keys = [key for key in FIXED_SYMBOL_POOL_KEYS if key not in existing_keys]
        missing_payloads = [fixed_payloads[key] for key in missing_keys if key in fixed_payloads]
        if missing_payloads:
            result = replace_managed_symbol_pools(
                session,
                {
                    "default_pool_key": snapshot.get("default_pool_key") or "",
                    "managed_pool_keys": missing_keys,
                    "pools": missing_payloads,
                },
                fixed_pool_keys=FIXED_SYMBOL_POOL_KEYS,
            )
        else:
            result = {
                "managed_pool_count": 0,
                "inserted_pool_count": 0,
                "inserted_member_count": 0,
            }
    return {
        **result,
        **cleanup_result,
        "fixed_pool_count": len(FIXED_SYMBOL_POOL_KEYS),
        "missing_fixed_pool_keys": [
            key for key in FIXED_SYMBOL_POOL_KEYS if key not in fixed_payloads
        ],
    }


def fetch_symbol_pool_options(*, active_only: bool = True) -> dict[str, object]:
    """返回前端可展示的标的池摘要。"""

    ensure_fixed_symbol_pools()
    default_key = default_symbol_pool_key()
    with managed_session() as session:
        pools = _list_symbol_pools(session, default_pool_key=default_key, active_only=active_only)
    return {
        "default_symbol_set": default_key,
        "items": pools,
    }


def _normalize_pool_key(value: object) -> str:
    pool_key = str(value or "").strip().lower()
    if not POOL_KEY_PATTERN.fullmatch(pool_key):
        raise ValueError("合约池 key 只能包含小写字母、数字、下划线或连字符，长度为 2 到 64。")
    return pool_key


def _reject_fixed_symbol_pool_mutation(pool_key: str) -> None:
    if pool_key in FIXED_SYMBOL_POOL_KEYS:
        raise ValueError(f"合约池 {pool_key} 是仓库内置固定研究池，不支持修改或删除。")


def _normalize_market_code(value: object) -> str:
    market_code = str(value or "").strip().upper()
    if market_code not in SUPPORTED_MARKET_CODES:
        raise ValueError("market_code 必须是 US、HK、CN、JP 或留空。")
    return market_code


def _normalize_pool_payload(payload: dict[str, object], *, partial: bool) -> dict[str, object]:
    normalized: dict[str, object] = {}
    if not partial or "pool_key" in payload:
        normalized["pool_key"] = _normalize_pool_key(payload.get("pool_key"))
    if not partial or "name" in payload:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("合约池名称不能为空。")
        normalized["name"] = name[:128]
    for field_name, max_length in (
        ("description", 2000),
        ("index_provider", 64),
        ("source_name", 128),
        ("source_url", 512),
    ):
        if not partial or field_name in payload:
            normalized[field_name] = str(payload.get(field_name) or "").strip()[:max_length]
    if not partial or "market_code" in payload:
        normalized["market_code"] = _normalize_market_code(payload.get("market_code"))
    if not partial or "source_date" in payload:
        normalized["source_date"] = str(payload.get("source_date") or "").strip() or None
    if not partial or "version_date" in payload:
        normalized["version_date"] = str(payload.get("version_date") or "").strip() or None
    if not partial or "is_active" in payload:
        normalized["is_active"] = bool(payload.get("is_active", True))
    return normalized


def _normalize_member_payload(payload: dict[str, object], *, partial: bool) -> dict[str, object]:
    normalized: dict[str, object] = {}
    if not partial or "symbol" in payload:
        symbol = str(payload.get("symbol") or "").strip().upper()
        if not symbol or len(symbol) > 32:
            raise ValueError("合约代码不能为空且长度不能超过 32。")
        normalized["symbol"] = symbol
    for field_name, max_length in (("source_symbol", 32), ("name", 256), ("exchange", 32)):
        if not partial or field_name in payload:
            value = str(payload.get(field_name) or "").strip()
            normalized[field_name] = value.upper()[:max_length] if field_name in {"source_symbol", "exchange"} else value[:max_length]
    if not partial or "market_code" in payload:
        normalized["market_code"] = _normalize_market_code(payload.get("market_code"))
    if not partial or "rank" in payload:
        rank = int(payload.get("rank") or 0)
        if rank < 0:
            raise ValueError("成员排序必须大于或等于 0。")
        normalized["rank"] = rank
    return normalized


def fetch_symbol_pool_detail(pool_key: str, *, version_date: str | None = None) -> dict[str, object]:
    ensure_fixed_symbol_pools()
    default_key = default_symbol_pool_key()
    with managed_session() as session:
        detail = get_symbol_pool_detail(
            session,
            pool_key,
            default_pool_key=default_key,
            version_date=date.fromisoformat(version_date) if version_date else None,
        )
    if detail is None:
        raise ValueError(f"合约池 {pool_key} 不存在。")
    return detail


def create_symbol_pool_definition(payload: dict[str, object]) -> dict[str, object]:
    normalized = _normalize_pool_payload(payload, partial=False)
    default_key = default_symbol_pool_key()
    with managed_session() as session:
        pool = create_symbol_pool(session, normalized)
        for member_payload in payload.get("members") or []:
            if not isinstance(member_payload, dict):
                raise ValueError("members 中的每一项都必须是对象。")
            add_symbol_pool_member(session, pool, _normalize_member_payload(member_payload, partial=False))
        detail = get_symbol_pool_detail(session, pool.pool_key, default_pool_key=default_key)
    return detail or {}


def import_symbol_pool_csv_definition(payload: dict[str, object]) -> dict[str, object]:
    """把 Yahoo 富报价 CSV 原子导入为按日期保留的合约池快照。"""

    normalized = _normalize_pool_payload(payload, partial=False)
    pool_key = str(normalized["pool_key"])
    _reject_fixed_symbol_pool_mutation(pool_key)
    if pool_key == default_symbol_pool_key():
        raise ValueError("CSV 导入不能覆盖默认合约池，请使用新的 pool_key。")
    csv_path = Path(str(payload.get("csv_path") or "")).expanduser().resolve()
    parsed = parse_symbol_pool_csv(csv_path, strict=bool(payload.get("strict", False)))
    members = [
        _normalize_member_payload(member, partial=False)
        for member in parsed.members
    ]
    pool_payload = {
        **normalized,
        # CSV 文件名是可追溯的数据提供方；同日重导才覆盖该版本。
        "source_name": csv_path.name,
        "version_date": str(payload.get("version_date") or normalized.get("source_date") or date.today().isoformat()),
        "members": members,
    }
    with managed_session() as session:
        result = replace_symbol_pool_from_payload(session, pool_payload)
    return {
        **result,
        "pool_name": normalized["name"],
        "source_name": csv_path.name,
        "csv_path": str(csv_path),
        "source_row_count": parsed.source_row_count,
        "imported_member_count": len(members),
        "converted_symbol_count": parsed.converted_symbol_count,
        "skipped_index_count": parsed.skipped_index_count,
        "skipped_duplicate_count": parsed.skipped_duplicate_count,
        "skipped_unsupported_count": parsed.skipped_unsupported_count,
        "market_counts": parsed.market_counts,
        "skipped_index_samples": list(parsed.skipped_index_samples),
        "skipped_duplicate_samples": list(parsed.skipped_duplicate_samples),
        "skipped_unsupported_samples": list(parsed.skipped_unsupported_samples),
    }


def update_symbol_pool_definition(pool_key: str, payload: dict[str, object]) -> dict[str, object]:
    normalized_key = _normalize_pool_key(pool_key)
    _reject_fixed_symbol_pool_mutation(normalized_key)
    normalized = _normalize_pool_payload(payload, partial=True)
    normalized.pop("pool_key", None)
    default_key = default_symbol_pool_key()
    with managed_session() as session:
        pool = get_symbol_pool(session, normalized_key, active_only=False)
        if pool is None:
            raise ValueError(f"合约池 {normalized_key} 不存在。")
        update_symbol_pool(session, pool, normalized)
        detail = get_symbol_pool_detail(session, normalized_key, default_pool_key=default_key)
    return detail or {}


def delete_symbol_pool_definition(pool_key: str) -> dict[str, object]:
    normalized_key = _normalize_pool_key(pool_key)
    _reject_fixed_symbol_pool_mutation(normalized_key)
    if normalized_key == default_symbol_pool_key():
        raise ValueError("默认合约池不能删除，请先调整系统默认池。")
    with managed_session() as session:
        pool = get_symbol_pool(session, normalized_key, active_only=False)
        if pool is None:
            raise ValueError(f"合约池 {normalized_key} 不存在。")
        member_count = len(pool.members)
        delete_symbol_pool(session, pool)
    return {"pool_key": normalized_key, "deleted_member_count": member_count}


def add_symbol_pool_member_definition(pool_key: str, payload: dict[str, object]) -> dict[str, object]:
    normalized_key = _normalize_pool_key(pool_key)
    _reject_fixed_symbol_pool_mutation(normalized_key)
    normalized = _normalize_member_payload(payload, partial=False)
    with managed_session() as session:
        pool = get_symbol_pool(session, normalized_key, active_only=False)
        if pool is None:
            raise ValueError(f"合约池 {normalized_key} 不存在。")
        member = add_symbol_pool_member(session, pool, normalized)
        result = {"pool_key": normalized_key, "member": {"symbol": member.symbol}}
    return result


def update_symbol_pool_member_definition(
    pool_key: str,
    symbol: str,
    payload: dict[str, object],
) -> dict[str, object]:
    normalized_key = _normalize_pool_key(pool_key)
    _reject_fixed_symbol_pool_mutation(normalized_key)
    normalized_symbol = str(symbol or "").strip().upper()
    normalized = _normalize_member_payload(payload, partial=True)
    normalized.pop("symbol", None)
    with managed_session() as session:
        pool = get_symbol_pool(session, normalized_key, active_only=False)
        if pool is None:
            raise ValueError(f"合约池 {normalized_key} 不存在。")
        member = get_symbol_pool_member(session, pool, normalized_symbol)
        if member is None:
            raise ValueError(f"{normalized_symbol} 不在合约池 {normalized_key} 中。")
        update_symbol_pool_member(session, member, normalized)
        result = {"pool_key": normalized_key, "member": {"symbol": member.symbol}}
    return result


def delete_symbol_pool_member_definition(pool_key: str, symbol: str) -> dict[str, object]:
    normalized_key = _normalize_pool_key(pool_key)
    _reject_fixed_symbol_pool_mutation(normalized_key)
    normalized_symbol = str(symbol or "").strip().upper()
    with managed_session() as session:
        pool = get_symbol_pool(session, normalized_key, active_only=False)
        if pool is None:
            raise ValueError(f"合约池 {normalized_key} 不存在。")
        member = get_symbol_pool_member(session, pool, normalized_symbol)
        if member is None:
            raise ValueError(f"{normalized_symbol} 不在合约池 {normalized_key} 中。")
        delete_symbol_pool_member(session, member)
    return {"pool_key": normalized_key, "symbol": normalized_symbol}
