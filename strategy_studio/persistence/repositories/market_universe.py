"""按市场缓存 Yahoo screener 合约清单的仓储层。

约定：
- ``replace_market_universe`` 是 refresh 的唯一入口：先按 market_code 清掉旧
  行，再 bulk_insert 新行；写入与读取都基于一个事务，service 层负责提交。
- ``count_market_universe`` / ``get_market_universe_freshness`` 用于在
  ``_resolve_yahoo_targets`` 中快速判断是否走缓存。
- ``list_market_universe_as_specs`` 把缓存行转成 ``SymbolSpec``，与
  ``_resolve_yahoo_targets`` 的返回值类型对齐。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import MarketUniverseSnapshot, utc_now
from strategy_studio.core.symbols import SymbolSpec, resolve_symbol_spec

DEFAULT_FRESHNESS_TTL_DAYS = 7
MARKET_UNIVERSE_SOURCE_SCREENER = "screener"
MARKET_UNIVERSE_LISTING_STATUS_ACTIVE = "active"
MARKET_UNIVERSE_LISTING_STATUS_DELISTED = "delisted"
_MARKET_UNIVERSE_LISTING_STATUSES = {
    MARKET_UNIVERSE_LISTING_STATUS_ACTIVE,
    MARKET_UNIVERSE_LISTING_STATUS_DELISTED,
}


def _row_to_dict(row: MarketUniverseSnapshot) -> dict[str, object]:
    refreshed = row.refreshed_at
    if refreshed.tzinfo is None:
        refreshed = refreshed.replace(tzinfo=UTC)
    return {
        "symbol": row.symbol,
        "name": row.name or "",
        "exchange": row.exchange or "",
        "quote_type": row.quote_type or "EQUITY",
        "listing_status": row.listing_status or MARKET_UNIVERSE_LISTING_STATUS_ACTIVE,
        "rank": int(row.rank or 0),
        "source": row.source or MARKET_UNIVERSE_SOURCE_SCREENER,
        "refreshed_at": refreshed.isoformat(),
    }


def delete_market_universe_by_market(session: Session, market_code: str) -> int:
    """清空指定市场的所有缓存行。"""

    result = session.execute(
        delete(MarketUniverseSnapshot).where(MarketUniverseSnapshot.market_code == market_code)
    )
    return int(result.rowcount or 0)


def bulk_insert_market_universe(
    session: Session,
    market_code: str,
    entries: Iterable[dict[str, object]],
    *,
    refreshed_at: datetime | None = None,
) -> int:
    """批量写入单市场缓存行；refreshed_at 由 service 统一传入，保证一致。"""

    normalized = str(market_code or "").strip().upper()
    if not normalized:
        raise ValueError("market_code 不能为空")
    stamped = refreshed_at or utc_now()
    if stamped.tzinfo is None:
        stamped = stamped.replace(tzinfo=UTC)

    payload: list[dict[str, object]] = []
    seen_symbols: set[str] = set()
    for entry in entries:
        symbol = str(entry.get("symbol") or "").strip().upper()
        if not symbol or symbol in seen_symbols:
            continue
        seen_symbols.add(symbol)
        listing_status = str(entry.get("listing_status") or MARKET_UNIVERSE_LISTING_STATUS_ACTIVE).strip().lower()
        if listing_status not in _MARKET_UNIVERSE_LISTING_STATUSES:
            listing_status = MARKET_UNIVERSE_LISTING_STATUS_ACTIVE
        payload.append(
            {
                "market_code": normalized,
                "symbol": symbol,
                "name": str(entry.get("name") or "").strip()[:256],
                "exchange": str(entry.get("exchange") or "").strip()[:32],
                "quote_type": str(entry.get("quote_type") or "EQUITY").strip().upper()[:32] or "EQUITY",
                "listing_status": listing_status,
                "rank": int(entry.get("rank") or 0),
                "source": str(entry.get("source") or MARKET_UNIVERSE_SOURCE_SCREENER).strip()[:32]
                or MARKET_UNIVERSE_SOURCE_SCREENER,
                "refreshed_at": stamped,
            }
        )

    if not payload:
        return 0

    # 借助 ON CONFLICT DO NOTHING 防御外部重复数据；refresh 流程已先 delete
    # 同 market 行，正常情况下不会冲突。
    statement = pg_insert(MarketUniverseSnapshot).values(payload)
    statement = statement.on_conflict_do_nothing(
        constraint="uq_market_data_market_universe_market_symbol"
    )
    result = session.execute(statement)
    return int(result.rowcount or len(payload))


def count_market_universe(session: Session, market_code: str) -> int:
    """返回指定市场的缓存行数。"""

    normalized = str(market_code or "").strip().upper()
    if not normalized:
        return 0
    return int(
        session.execute(
            select(func.count(MarketUniverseSnapshot.id)).where(
                MarketUniverseSnapshot.market_code == normalized
            )
        ).scalar_one()
        or 0
    )


def count_market_universe_by_listing_status(
    session: Session,
    market_code: str,
    listing_status: str,
) -> int:
    """返回指定市场和合约状态的缓存行数。"""

    normalized_market = str(market_code or "").strip().upper()
    normalized_status = str(listing_status or "").strip().lower()
    if not normalized_market or normalized_status not in _MARKET_UNIVERSE_LISTING_STATUSES:
        return 0
    return int(
        session.execute(
            select(func.count(MarketUniverseSnapshot.id)).where(
                MarketUniverseSnapshot.market_code == normalized_market,
                MarketUniverseSnapshot.listing_status == normalized_status,
            )
        ).scalar_one()
        or 0
    )


def list_market_universe_symbols_by_listing_status(
    session: Session,
    market_code: str,
    listing_status: str,
    symbols: Iterable[str],
) -> set[str]:
    """返回指定市场中命中状态的合约代码，供合约池目标过滤复用。"""

    normalized_market = str(market_code or "").strip().upper()
    normalized_status = str(listing_status or "").strip().lower()
    normalized_symbols = {
        str(symbol or "").strip().upper()
        for symbol in symbols
        if str(symbol or "").strip()
    }
    if not normalized_market or normalized_status not in _MARKET_UNIVERSE_LISTING_STATUSES or not normalized_symbols:
        return set()
    return {
        str(symbol).strip().upper()
        for symbol in session.execute(
            select(MarketUniverseSnapshot.symbol).where(
                MarketUniverseSnapshot.market_code == normalized_market,
                MarketUniverseSnapshot.listing_status == normalized_status,
                MarketUniverseSnapshot.symbol.in_(normalized_symbols),
            )
        ).scalars()
        if str(symbol or "").strip()
    }


def list_market_universe_counts(session: Session) -> list[dict[str, object]]:
    """返回全部市场的缓存行数，供汇总卡与同步控件复用。"""

    rows = session.execute(
        select(
            MarketUniverseSnapshot.market_code,
            func.count(MarketUniverseSnapshot.id).label("symbol_count"),
        )
        .group_by(MarketUniverseSnapshot.market_code)
        .order_by(MarketUniverseSnapshot.market_code.asc())
    ).all()
    return [
        {
            "market_code": str(row.market_code or "").strip().upper(),
            "symbol_count": int(row.symbol_count or 0),
        }
        for row in rows
        if str(row.market_code or "").strip()
    ]


def list_market_universe(
    session: Session,
    market_code: str,
    *,
    limit: int | None = None,
    offset: int = 0,
) -> list[dict[str, object]]:
    """分页读取单市场缓存行。"""

    normalized = str(market_code or "").strip().upper()
    if not normalized:
        return []
    statement = (
        select(MarketUniverseSnapshot)
        .where(MarketUniverseSnapshot.market_code == normalized)
        .order_by(MarketUniverseSnapshot.rank.asc(), MarketUniverseSnapshot.symbol.asc())
    )
    if offset > 0:
        statement = statement.offset(offset)
    if limit is not None:
        statement = statement.limit(max(1, int(limit)))
    rows = session.execute(statement).scalars().all()
    return [_row_to_dict(row) for row in rows]


def list_market_universe_as_specs(
    session: Session,
    market_code: str,
    limit: int | None = None,
) -> list[SymbolSpec]:
    """把单市场缓存行转成 SymbolSpec 列表，供 ``_resolve_yahoo_targets`` 使用。"""

    normalized = str(market_code or "").strip().upper()
    if not normalized:
        return []
    statement = (
        select(MarketUniverseSnapshot)
        .where(
            MarketUniverseSnapshot.market_code == normalized,
            MarketUniverseSnapshot.listing_status == MARKET_UNIVERSE_LISTING_STATUS_ACTIVE,
        )
        .order_by(MarketUniverseSnapshot.rank.asc(), MarketUniverseSnapshot.symbol.asc())
    )
    if limit is not None:
        statement = statement.limit(max(1, int(limit)))
    rows = session.execute(statement).scalars().all()

    specs: list[SymbolSpec] = []
    for row in rows:
        resolved = resolve_symbol_spec(row.symbol)
        specs.append(
            SymbolSpec(
                symbol=row.symbol,
                name=(row.name or resolved.name or row.symbol).strip(),
                category=resolved.category,
                source=resolved.source,
            )
        )
    return specs


def get_market_universe_freshness(
    session: Session,
    market_code: str,
    *,
    now: datetime | None = None,
    ttl_days: int = DEFAULT_FRESHNESS_TTL_DAYS,
) -> dict[str, object]:
    """返回 ``{count, refreshed_at, age_days, is_stale}`` 供前端轮询。"""

    normalized = str(market_code or "").strip().upper()
    current = now or utc_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)

    if not normalized:
        return _build_market_universe_freshness(
            normalized, count=0, latest=None, current=current, ttl_days=ttl_days
        )

    row = session.execute(
        select(
            func.count(MarketUniverseSnapshot.id),
            func.max(MarketUniverseSnapshot.refreshed_at),
        ).where(MarketUniverseSnapshot.market_code == normalized)
    ).one()
    return _build_market_universe_freshness(
        normalized,
        count=int(row[0] or 0),
        latest=row[1],
        current=current,
        ttl_days=ttl_days,
    )


def list_market_universe_freshness(
    session: Session,
    market_codes: Iterable[str],
    *,
    now: datetime | None = None,
    ttl_days: int = DEFAULT_FRESHNESS_TTL_DAYS,
) -> list[dict[str, object]]:
    """用一条分组查询读取多个市场的 freshness，并按输入顺序补齐空市场。"""

    normalized_codes = [str(code or "").strip().upper() for code in market_codes]
    query_codes = list(dict.fromkeys(code for code in normalized_codes if code))
    grouped: dict[str, tuple[int, datetime | None]] = {}
    if query_codes:
        rows = session.execute(
            select(
                MarketUniverseSnapshot.market_code,
                func.count(MarketUniverseSnapshot.id),
                func.max(MarketUniverseSnapshot.refreshed_at),
            )
            .where(MarketUniverseSnapshot.market_code.in_(query_codes))
            .group_by(MarketUniverseSnapshot.market_code)
        ).all()
        grouped = {
            str(row.market_code or "").strip().upper(): (int(row[1] or 0), row[2])
            for row in rows
        }

    current = now or utc_now()
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return [
        _build_market_universe_freshness(
            market_code,
            count=grouped.get(market_code, (0, None))[0],
            latest=grouped.get(market_code, (0, None))[1],
            current=current,
            ttl_days=ttl_days,
        )
        for market_code in normalized_codes
    ]


def _build_market_universe_freshness(
    market_code: str,
    *,
    count: int,
    latest: datetime | None,
    current: datetime,
    ttl_days: int,
) -> dict[str, object]:
    if count == 0 or latest is None:
        return {
            "market_code": market_code,
            "count": 0,
            "refreshed_at": None,
            "age_days": None,
            "is_stale": True,
        }
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=UTC)
    age = current - latest
    ttl = timedelta(days=max(1, int(ttl_days)))
    return {
        "market_code": market_code,
        "count": count,
        "refreshed_at": latest.isoformat(),
        "age_days": round(age.total_seconds() / 86400.0, 4),
        "is_stale": age > ttl,
    }
