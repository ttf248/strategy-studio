"""行情目标解析、合约池分组及退市过滤。"""
from __future__ import annotations

from loguru import logger
from strategy_studio.persistence.repositories.market_data import list_instruments
from strategy_studio.persistence.repositories.market_universe import (
    MARKET_UNIVERSE_LISTING_STATUS_DELISTED,
    list_market_universe_symbols_by_listing_status,
)
from strategy_studio.persistence.repositories.symbol_pools import (
    list_symbol_pool_members_as_specs,
    list_symbol_pools,
)
from strategy_studio.domains.dashboard.page_summary import infer_market_code
from strategy_studio.domains.symbols.service import default_symbol_pool_key
from strategy_studio.core.symbols import SymbolSpec, resolve_symbol_spec

DEFAULT_SYNC_OPTION_SYMBOL_SET = default_symbol_pool_key()

def _normalize_sync_market(market: str | None) -> str:
    normalized = str(market or "").strip().upper()
    if not normalized:
        return ""
    if normalized in {"US", "HK", "CN", "JP"}:
        return normalized
    if normalized in {"SS", "SH", "SZ", "BJ"}:
        return "CN"
    if normalized == "T":
        return "JP"
    inferred = infer_market_code(normalized, "")
    if inferred in {"SS", "SH", "SZ", "BJ"}:
        return "CN"
    if inferred == "T":
        return "JP"
    return inferred

def _symbol_market_code(symbol: str) -> str:
    return _normalize_sync_market(infer_market_code("", symbol))

def _group_specs_by_source_pool(
    specs: list[SymbolSpec],
    *,
    fallback_key: str,
) -> list[tuple[str, str, list[SymbolSpec]]]:
    """按解析目标携带的池来源分组，保持合约池和成员原始顺序。"""

    groups: dict[str, tuple[str, list[SymbolSpec]]] = {}
    for spec in specs:
        pool_key = str(getattr(spec, "pool_key", "") or fallback_key or "batch").strip()
        pool_name = str(getattr(spec, "pool_name", "") or getattr(spec, "category", "") or pool_key).strip()
        if pool_key not in groups:
            groups[pool_key] = (pool_name, [])
        groups[pool_key][1].append(spec)
    return [(pool_key, pool_name, members) for pool_key, (pool_name, members) in groups.items()]

def _split_specs_for_derivative_pool(
    specs: list[SymbolSpec],
    *,
    max_shards: int,
) -> list[list[SymbolSpec]]:
    """把同一来源池内的水位命中标的切成若干块，交给 WorkPool 并行消费。"""

    if not specs:
        return []
    shard_count = max(1, min(int(max_shards or 1), len(specs)))
    if shard_count == 1:
        return [specs]
    base_size, remainder = divmod(len(specs), shard_count)
    shards: list[list[SymbolSpec]] = []
    start = 0
    for shard_index in range(shard_count):
        size = base_size + (1 if shard_index < remainder else 0)
        end = start + size
        shards.append(specs[start:end])
        start = end
    return shards

def _resolve_yahoo_targets(
    session,
    *,
    symbol: str | None,
    symbol_set: str | None,
    market: str | None = None,
    limit: int | None,
    include_historical_pool_members: bool = False,
    prefer_universe_cache: bool = True,
) -> list[SymbolSpec]:
    """解析 Yahoo 同步目标：单标的、市场码表、数据库标的池，或库内合约。"""
    if symbol and symbol.strip():
        return [resolve_symbol_spec(symbol)]

    normalized_market = _normalize_sync_market(market)
    if symbol_set and symbol_set.strip():
        normalized_set = symbol_set.strip()
        if normalized_set.lower() == "all":
            specs = _resolve_all_symbol_pool_targets(
                session,
                normalized_market=normalized_market,
                include_historical_pool_members=include_historical_pool_members,
            )
            specs = _filter_delisted_cn_symbol_pool_specs(session, specs)
            if limit is not None:
                specs = specs[: max(1, int(limit))]
            return specs
        specs = list_symbol_pool_members_as_specs(
            session,
            normalized_set,
            limit=None,
            include_historical_versions=include_historical_pool_members,
        )
        if not specs:
            available_keys = [str(item["key"]) for item in list_symbol_pools(session, default_pool_key=DEFAULT_SYNC_OPTION_SYMBOL_SET)]
            raise ValueError(f"未知标的池：{symbol_set}，可选 {available_keys}")
        if normalized_market:
            specs = [spec for spec in specs if _symbol_market_code(spec.symbol) == normalized_market]
            if not specs:
                raise ValueError(f"标的池 {symbol_set} 中没有匹配市场 {normalized_market} 的合约。")
        specs = _filter_delisted_cn_symbol_pool_specs(session, specs)
        if not specs:
            raise ValueError(f"标的池 {symbol_set} 中没有可下载的活跃合约。")
        if limit is not None:
            specs = specs[: max(1, int(limit))]
        return specs

    if normalized_market:
        specs = _list_cached_market_universe_as_specs(session, normalized_market, limit)
        if not specs:
            raise ValueError(
                f"市场 {normalized_market} 还没有可同步的合约代码，请先执行“拉取市场合约代码”。"
            )
        return specs

    instrument_rows = list_instruments(session)
    if limit is not None:
        instrument_rows = instrument_rows[:limit]
    targets: list[SymbolSpec] = []
    for row in instrument_rows:
        current_symbol = str(row["symbol"]).strip().upper()
        resolved = resolve_symbol_spec(current_symbol)
        targets.append(
            SymbolSpec(
                symbol=current_symbol,
                name=str(row.get("name") or resolved.name or current_symbol),
                category=resolved.category,
                source=resolved.source,
            )
        )
    return targets

def _resolve_all_symbol_pool_targets(
    session,
    *,
    normalized_market: str,
    include_historical_pool_members: bool = False,
) -> list[SymbolSpec]:
    """把所有活跃合约池成员展开为去重后的同步目标。"""

    pools = list_symbol_pools(session, default_pool_key=DEFAULT_SYNC_OPTION_SYMBOL_SET)
    if not pools:
        raise ValueError("当前没有可用合约池，无法解析 symbol_pool=all。")
    targets: list[SymbolSpec] = []
    seen_symbols: set[str] = set()
    for pool in pools:
        pool_key = str(pool.get("key") or pool.get("pool_key") or "").strip()
        if not pool_key:
            continue
        for spec in list_symbol_pool_members_as_specs(
            session,
            pool_key,
            limit=None,
            include_historical_versions=include_historical_pool_members,
        ):
            symbol = spec.symbol.strip().upper()
            if not symbol or symbol in seen_symbols:
                continue
            if normalized_market and _symbol_market_code(symbol) != normalized_market:
                continue
            seen_symbols.add(symbol)
            targets.append(spec)
    if not targets:
        scope = f"市场 {normalized_market}" if normalized_market else "任一市场"
        raise ValueError(f"全部合约池中没有匹配{scope}的合约。")
    return targets

def _filter_delisted_cn_symbol_pool_specs(session, specs: list[SymbolSpec]) -> list[SymbolSpec]:
    """排除合约池中已在 CN 码表明确标记退市的代码。

    合约池保留历史成分股，不能在刷新码表时删除；但它们不应继续参与 Yahoo
    下载或派生计算。只过滤 CN 码表中实际存在且标为 ``delisted`` 的代码，
    不影响其他市场或尚未进入 CN 码表的手工标的。
    """

    cn_symbols = [spec.symbol for spec in specs if _symbol_market_code(spec.symbol) == "CN"]
    delisted_symbols = list_market_universe_symbols_by_listing_status(
        session,
        "CN",
        MARKET_UNIVERSE_LISTING_STATUS_DELISTED,
        cn_symbols,
    )
    if not delisted_symbols:
        return specs
    filtered_specs = [spec for spec in specs if spec.symbol.strip().upper() not in delisted_symbols]
    logger.info(
        "合约池目标已过滤 CN 退市代码: skipped={} samples={}",
        len(specs) - len(filtered_specs),
        sorted(delisted_symbols)[:10],
    )
    return filtered_specs

def _list_cached_market_universe_as_specs(session, market_code: str, limit: int | None) -> list[SymbolSpec]:
    """延迟导入，避免在 ``_resolve_yahoo_targets`` 热路径上耦合 repository 模块。"""

    from strategy_studio.persistence.repositories.market_universe import list_market_universe_as_specs

    return list_market_universe_as_specs(session, market_code, limit=limit)
