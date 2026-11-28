from __future__ import annotations

"""数据库标的池仓储层。"""

from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from strategy_studio.persistence.models import SymbolPool, SymbolPoolMember
from strategy_studio.core.symbols import SymbolSpec


def _parse_source_date(value: object) -> date | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return date.fromisoformat(text)


def _parse_version_date(value: object, *, fallback_source_date: object = None) -> date:
    """解析合约池快照日期；旧调用仅提供 source_date 时保持兼容。"""

    return _parse_source_date(value) or _parse_source_date(fallback_source_date) or date.today()


def _pool_to_dict(pool: SymbolPool, *, symbol_count: int | None = None, is_default: bool = False) -> dict[str, object]:
    metadata = dict(pool.metadata_json or {})
    return {
        "key": pool.pool_key,
        "pool_key": pool.pool_key,
        "label": pool.name,
        "name": pool.name,
        "description": pool.description or "",
        "market_code": pool.market_code or "",
        "index_provider": pool.index_provider or "",
        "source_name": pool.source_name or "",
        "source_url": pool.source_url or "",
        "source_date": pool.source_date.isoformat() if pool.source_date else None,
        "version_date": pool.version_date.isoformat(),
        "symbol_count": int(symbol_count if symbol_count is not None else len(pool.members or [])),
        "is_default": is_default,
        "is_active": bool(pool.is_active),
        "is_managed": bool(metadata.get("managed")),
        "is_fixed": bool(metadata.get("fixed")),
        "created_at": pool.created_at.isoformat(sep=" ") if pool.created_at else "",
        "updated_at": pool.updated_at.isoformat(sep=" ") if pool.updated_at else "",
    }


def _member_to_dict(member: SymbolPoolMember) -> dict[str, object]:
    return {
        "id": member.id,
        "symbol": member.symbol,
        "source_symbol": member.source_symbol or "",
        "name": member.name or member.symbol,
        "market_code": member.market_code or "",
        "exchange": member.exchange or "",
        "rank": int(member.rank or 0),
        "created_at": member.created_at.isoformat(sep=" ") if member.created_at else "",
        "updated_at": member.updated_at.isoformat(sep=" ") if member.updated_at else "",
    }


def _canonical_payload_members(pool_payload: dict[str, object]) -> list[tuple[str, str, str, str, str, int]]:
    """将来源成员归一为可比较的有序快照，忽略无效与重复代码。"""

    rows: list[tuple[str, str, str, str, str, int]] = []
    seen_symbols: set[str] = set()
    for default_rank, member_payload in enumerate(pool_payload.get("members", []), start=1):
        if not isinstance(member_payload, dict):
            continue
        symbol = str(member_payload.get("symbol") or "").strip().upper()
        if not symbol or symbol in seen_symbols:
            continue
        seen_symbols.add(symbol)
        rows.append(
            (
                symbol,
                str(member_payload.get("source_symbol") or symbol).strip().upper(),
                str(member_payload.get("name") or symbol).strip()[:256],
                str(member_payload.get("market_code") or pool_payload.get("market_code") or "").strip().upper(),
                str(member_payload.get("exchange") or "").strip().upper(),
                int(member_payload.get("rank") or default_rank),
            )
        )
    return rows


def _canonical_pool_members(pool: SymbolPool) -> list[tuple[str, str, str, str, str, int]]:
    return [
        (
            member.symbol.upper(),
            (member.source_symbol or member.symbol).upper(),
            (member.name or member.symbol)[:256],
            (member.market_code or pool.market_code or "").upper(),
            (member.exchange or "").upper(),
            int(member.rank or 0),
        )
        for member in sorted(pool.members, key=lambda item: (int(item.rank or 0), item.symbol))
    ]


def replace_managed_symbol_pools(
    session: Session,
    snapshot: dict[str, object],
    *,
    fixed_pool_keys: tuple[str, ...] = (),
) -> dict[str, object]:
    """用仓库快照替换托管标的池。

    只清理 snapshot 声明的托管 key，不触碰未来用户手工维护的非托管标的池。
    """

    managed_keys = [str(key).strip() for key in snapshot.get("managed_pool_keys", []) if str(key).strip()]
    fixed_keys = set(fixed_pool_keys)

    inserted_pools = 0
    inserted_members = 0
    unchanged_pool_versions: dict[str, str] = {}
    for pool_payload in snapshot.get("pools", []):
        if not isinstance(pool_payload, dict):
            continue
        pool_key = str(pool_payload.get("pool_key") or "").strip()
        if not pool_key:
            continue
        version_date = _parse_version_date(
            pool_payload.get("version_date"),
            fallback_source_date=pool_payload.get("source_date"),
        )
        latest = session.execute(
            select(SymbolPool)
            .options(selectinload(SymbolPool.members))
            .where(SymbolPool.pool_key == pool_key)
            .order_by(SymbolPool.version_date.desc())
        ).scalars().first()
        # 来源日期可能只是抓取日（例如每日返回当天的指数接口）。成员详情未变化时
        # 复用最新快照，避免无意义地新增一个日期版本。
        if latest is not None and _canonical_pool_members(latest) == _canonical_payload_members(pool_payload):
            unchanged_pool_versions[pool_key] = latest.version_date.isoformat()
            continue
        # 仅同池、同日期是源数据修订，其他日期应作为历史版本保留。
        existing = session.execute(
            select(SymbolPool).where(
                SymbolPool.pool_key == pool_key,
                SymbolPool.version_date == version_date,
            )
        ).scalar_one_or_none()
        if existing is not None:
            session.delete(existing)
            session.flush()
        pool = SymbolPool(
            pool_key=pool_key,
            name=str(pool_payload.get("name") or pool_key).strip(),
            description=str(pool_payload.get("description") or "").strip(),
            market_code=str(pool_payload.get("market_code") or "").strip().upper(),
            index_provider=str(pool_payload.get("index_provider") or "").strip(),
            source_name=str(pool_payload.get("source_name") or "").strip(),
            source_url=str(pool_payload.get("source_url") or "").strip(),
            source_date=_parse_source_date(pool_payload.get("source_date")),
            version_date=version_date,
            is_active=True,
            metadata_json={
                "managed": True,
                "fixed": pool_key in fixed_keys,
                "default": pool_key == str(snapshot.get("default_pool_key") or "").strip(),
            },
        )
        session.add(pool)
        session.flush()
        inserted_pools += 1

        seen_symbols: set[str] = set()
        for rank, member_payload in enumerate(pool_payload.get("members", []), start=1):
            if not isinstance(member_payload, dict):
                continue
            symbol = str(member_payload.get("symbol") or "").strip().upper()
            if not symbol or symbol in seen_symbols:
                continue
            seen_symbols.add(symbol)
            member = SymbolPoolMember(
                pool_id=pool.id,
                symbol=symbol,
                source_symbol=str(member_payload.get("source_symbol") or symbol).strip().upper(),
                name=str(member_payload.get("name") or symbol).strip()[:256],
                market_code=str(member_payload.get("market_code") or pool.market_code).strip().upper(),
                exchange=str(member_payload.get("exchange") or "").strip().upper(),
                rank=int(member_payload.get("rank") or rank),
                metadata_json={},
            )
            session.add(member)
            inserted_members += 1

    return {
        "managed_pool_count": len(managed_keys),
        "inserted_pool_count": inserted_pools,
        "inserted_member_count": inserted_members,
        "unchanged_pool_versions": unchanged_pool_versions,
    }


def replace_symbol_pool_from_payload(session: Session, pool_payload: dict[str, object]) -> dict[str, object]:
    """用单个 payload 覆盖同 key、同业务日期的合约池版本。"""

    pool_key = str(pool_payload.get("pool_key") or "").strip()
    if not pool_key:
        raise ValueError("pool_payload.pool_key 不能为空。")
    snapshot = {
        "default_pool_key": "",
        "managed_pool_keys": [pool_key],
        "pools": [pool_payload],
    }
    result = replace_managed_symbol_pools(session, snapshot)
    return {
        "pool_key": pool_key,
        "version_date": result["unchanged_pool_versions"].get(
            pool_key,
            _parse_version_date(
                pool_payload.get("version_date"),
                fallback_source_date=pool_payload.get("source_date"),
            ).isoformat(),
        ),
        "unchanged": pool_key in result["unchanged_pool_versions"],
        "inserted_pool_count": result["inserted_pool_count"],
        "inserted_member_count": result["inserted_member_count"],
    }


def list_symbol_pools(
    session: Session,
    *,
    default_pool_key: str,
    active_only: bool = True,
) -> list[dict[str, object]]:
    """返回标的池摘要，供 API、行情同步选项和前端下拉框复用。"""

    latest_versions = (
        select(
            SymbolPool.pool_key,
            func.max(SymbolPool.version_date).label("version_date"),
        )
        .group_by(SymbolPool.pool_key)
        .subquery()
    )
    member_counts = (
        select(
            SymbolPoolMember.pool_id,
            func.count(SymbolPoolMember.id).label("symbol_count"),
        )
        .group_by(SymbolPoolMember.pool_id)
        .subquery()
    )
    statement = (
        select(SymbolPool, member_counts.c.symbol_count)
        .outerjoin(member_counts, member_counts.c.pool_id == SymbolPool.id)
        .join(
            latest_versions,
            (SymbolPool.pool_key == latest_versions.c.pool_key)
            & (SymbolPool.version_date == latest_versions.c.version_date),
        )
        .order_by(SymbolPool.pool_key.asc())
    )
    if active_only:
        statement = statement.where(SymbolPool.is_active.is_(True))
    rows = session.execute(statement).all()
    return [
        _pool_to_dict(
            pool,
            symbol_count=int(symbol_count or 0),
            is_default=pool.pool_key == default_pool_key,
        )
        for pool, symbol_count in rows
    ]


def get_symbol_pool(
    session: Session,
    pool_key: str,
    *,
    active_only: bool = True,
    version_date: date | None = None,
) -> SymbolPool | None:
    normalized = str(pool_key or "").strip()
    if not normalized:
        return None
    statement = (
        select(SymbolPool)
        .options(selectinload(SymbolPool.members))
        .where(SymbolPool.pool_key == normalized)
    )
    if version_date is not None:
        statement = statement.where(SymbolPool.version_date == version_date)
    if active_only:
        statement = statement.where(SymbolPool.is_active.is_(True))
    return session.execute(statement.order_by(SymbolPool.version_date.desc())).scalars().first()


def get_symbol_pool_detail(
    session: Session,
    pool_key: str,
    *,
    default_pool_key: str,
    version_date: date | None = None,
) -> dict[str, object] | None:
    """返回合约池元数据和按 rank 排序的完整成员，供管理界面读取。"""

    pool = get_symbol_pool(session, pool_key, active_only=False, version_date=version_date)
    if pool is None:
        return None
    members = sorted(pool.members, key=lambda item: (int(item.rank or 0), item.symbol))
    return {
        **_pool_to_dict(pool, symbol_count=len(members), is_default=pool.pool_key == default_pool_key),
        "members": [_member_to_dict(member) for member in members],
        "versions": list_symbol_pool_versions(session, pool_key),
    }


def list_symbol_pool_versions(session: Session, pool_key: str) -> list[dict[str, object]]:
    """列出一个池的历史快照，按日期倒序，供管理页选择版本。"""

    normalized = str(pool_key or "").strip()
    if not normalized:
        return []
    member_counts = (
        select(SymbolPoolMember.pool_id, func.count(SymbolPoolMember.id).label("symbol_count"))
        .group_by(SymbolPoolMember.pool_id)
        .subquery()
    )
    rows = session.execute(
        select(SymbolPool, member_counts.c.symbol_count)
        .outerjoin(member_counts, member_counts.c.pool_id == SymbolPool.id)
        .where(SymbolPool.pool_key == normalized)
        .order_by(SymbolPool.version_date.desc())
    ).all()
    return [
        {**_pool_to_dict(pool, symbol_count=int(symbol_count or 0)), "is_latest": index == 0}
        for index, (pool, symbol_count) in enumerate(rows)
    ]


def create_symbol_pool(session: Session, payload: dict[str, object]) -> SymbolPool:
    """创建用户维护的合约池；pool_key 在服务层完成格式校验。"""

    pool_key = str(payload["pool_key"])
    if get_symbol_pool(session, pool_key, active_only=False) is not None:
        raise ValueError(f"合约池 {pool_key} 已存在。")
    pool = SymbolPool(
        pool_key=pool_key,
        name=str(payload["name"]),
        description=str(payload.get("description") or ""),
        market_code=str(payload.get("market_code") or ""),
        index_provider=str(payload.get("index_provider") or ""),
        source_name=str(payload.get("source_name") or ""),
        source_url=str(payload.get("source_url") or ""),
        source_date=_parse_source_date(payload.get("source_date")),
        version_date=_parse_version_date(
            payload.get("version_date"), fallback_source_date=payload.get("source_date")
        ),
        is_active=bool(payload.get("is_active", True)),
        metadata_json={"managed": False, "created_via": "api"},
    )
    session.add(pool)
    session.flush()
    return pool


def update_symbol_pool(session: Session, pool: SymbolPool, payload: dict[str, object]) -> SymbolPool:
    field_names = (
        "name",
        "description",
        "market_code",
        "index_provider",
        "source_name",
        "source_url",
        "is_active",
    )
    for field_name in field_names:
        if field_name in payload:
            setattr(pool, field_name, payload[field_name])
    if "source_date" in payload:
        pool.source_date = _parse_source_date(payload.get("source_date"))
    session.flush()
    return pool


def delete_symbol_pool(session: Session, pool: SymbolPool) -> None:
    session.delete(pool)
    session.flush()


def add_symbol_pool_member(session: Session, pool: SymbolPool, payload: dict[str, object]) -> SymbolPoolMember:
    symbol = str(payload["symbol"])
    duplicate = next((member for member in pool.members if member.symbol == symbol), None)
    if duplicate is not None:
        raise ValueError(f"{symbol} 已在合约池 {pool.pool_key} 中。")
    member = SymbolPoolMember(
        pool=pool,
        symbol=symbol,
        source_symbol=str(payload.get("source_symbol") or symbol),
        name=str(payload.get("name") or symbol),
        market_code=str(payload.get("market_code") or pool.market_code or ""),
        exchange=str(payload.get("exchange") or ""),
        rank=int(payload.get("rank") or len(pool.members) + 1),
        metadata_json={},
    )
    session.add(member)
    session.flush()
    return member


def get_symbol_pool_member(session: Session, pool: SymbolPool, symbol: str) -> SymbolPoolMember | None:
    normalized = str(symbol or "").strip().upper()
    return next((member for member in pool.members if member.symbol == normalized), None)


def update_symbol_pool_member(
    session: Session,
    member: SymbolPoolMember,
    payload: dict[str, object],
) -> SymbolPoolMember:
    for field_name in ("source_symbol", "name", "market_code", "exchange", "rank"):
        if field_name in payload:
            setattr(member, field_name, payload[field_name])
    session.flush()
    return member


def delete_symbol_pool_member(session: Session, member: SymbolPoolMember) -> None:
    session.delete(member)
    session.flush()


def list_symbol_pool_members_as_specs(
    session: Session,
    pool_key: str,
    *,
    limit: int | None = None,
    include_historical_versions: bool = False,
) -> list[SymbolSpec]:
    """把数据库标的池成员转为同步/回测共用的 SymbolSpec。"""

    pool = get_symbol_pool(session, pool_key)
    if pool is None:
        return []
    pools = [pool]
    if include_historical_versions:
        pools = list(
            session.execute(
                select(SymbolPool)
                .options(selectinload(SymbolPool.members))
                .where(SymbolPool.pool_key == pool.pool_key)
                .order_by(SymbolPool.version_date.desc())
            ).scalars()
        )
    specs: list[SymbolSpec] = []
    seen_symbols: set[str] = set()
    for version in pools:
        members = sorted(version.members, key=lambda item: (int(item.rank or 0), item.symbol))
        for member in members:
            symbol = member.symbol.upper()
            if symbol in seen_symbols:
                continue
            seen_symbols.add(symbol)
            specs.append(
                SymbolSpec(
                    symbol=symbol,
                    name=member.name or symbol,
                    category=version.name,
                    source=version.source_name or version.source_url or version.name,
                    pool_key=version.pool_key,
                    pool_name=version.name,
                )
            )
    if limit is not None:
        specs = specs[: max(1, int(limit))]
    return specs


def list_symbol_pool_keys(session: Session) -> list[str]:
    return [str(item["pool_key"]) for item in list_symbol_pools(session, default_pool_key="")]
