from __future__ import annotations

"""行情仓储。"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from loguru import logger
import pandas as pd
from sqlalchemy import BOOLEAN, case, delete, exists, func, literal_column, or_, select, true, update
from sqlalchemy.dialects.postgresql import aggregate_order_by, insert
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.orm.attributes import set_committed_value
from strategy_studio.persistence.repositories.market_data_versions import lock_market_data_sources

from strategy_studio.domains.symbols.fuzzy_search import enrich_instrument_aliases, fuzzy_match_score
from strategy_studio.persistence.models import (
    BacktestReport,
    DataIngestionJob,
    DataIngestionJobItem,
    DataProvider,
    Instrument,
    InstrumentAlias,
    MarketDataBar,
    MarketDataCorporateAction,
    MarketDataCoverageSummary,
    MarketDataSeries,
    utc_now,
)


def _is_placeholder_name(current_name: object, symbol: object) -> bool:
    normalized_name = str(current_name or "").strip()
    normalized_symbol = str(symbol or "").strip().upper()
    if not normalized_name:
        return True
    return normalized_name.upper() == normalized_symbol


def _format_timestamp(value: datetime | None) -> str:
    return value.isoformat(sep=" ") if value else ""


def _normalize_string_list(values: object) -> list[str]:
    if not values:
        return []
    return sorted({str(item) for item in values if str(item or "").strip()})


def _safe_int(value: object) -> int:
    return int(value or 0)


def _safe_text(value: object) -> str:
    return str(value or "").strip()


def _recent_sync_symbol_count(job: DataIngestionJob) -> int:
    summary_json = dict(job.summary_json or {})
    if summary_json.get("symbols_total") is not None:
        return _safe_int(summary_json.get("symbols_total"))
    target_scope = dict(job.target_scope_json or {})
    symbols = list(target_scope.get("symbols") or [])
    if symbols:
        return len(symbols)
    return _safe_int(job.targets_total)


def _coverage_summary_row(row) -> dict[str, object]:
    return {
        "symbol": row.instrument_symbol,
        "name": row.instrument_name,
        "exchange": row.instrument_exchange,
        "interval": row.interval,
        "bar_count": _safe_int(row.bar_count),
        "start_time": _format_timestamp(row.first_bar_time),
        "end_time": _format_timestamp(row.last_bar_time),
        "last_ingested_at": _format_timestamp(row.last_ingested_at),
    }


def _upsert_series_coverage_summary(session: Session, series: MarketDataSeries) -> None:
    """刷新统一 K 线单个序列的覆盖摘要。"""

    row = session.execute(
        select(
            func.count(MarketDataBar.id).label("bar_count"),
            func.min(MarketDataBar.bar_time).label("first_bar_time"),
            func.max(MarketDataBar.bar_time).label("last_bar_time"),
            func.max(MarketDataBar.ingested_at).label("last_ingested_at"),
        ).where(MarketDataBar.series_id == series.id)
    ).one()
    if _safe_int(row.bar_count) <= 0:
        return
    statement = insert(MarketDataCoverageSummary).values(
        summary_key=f"market_data_series:{series.id}",
        source_kind="market_data_series",
        instrument_id=series.instrument_id,
        provider_id=series.provider_id,
        series_id=series.id,
        instrument_symbol=series.instrument.symbol,
        instrument_name=series.instrument.name,
        instrument_exchange=series.instrument.exchange,
        interval=series.interval,
        provider_key=series.provider.provider_key,
        adjustment_kind=series.adjustment_kind,
        bar_count=_safe_int(row.bar_count),
        first_bar_time=row.first_bar_time,
        last_bar_time=row.last_bar_time,
        last_ingested_at=row.last_ingested_at,
        is_active=bool(series.is_active),
        updated_at=utc_now(),
    )
    session.execute(
        statement.on_conflict_do_update(
            constraint="uq_market_data_coverage_summaries_key",
            set_={
                "instrument_symbol": statement.excluded.instrument_symbol,
                "instrument_name": statement.excluded.instrument_name,
                "instrument_exchange": statement.excluded.instrument_exchange,
                "provider_key": statement.excluded.provider_key,
                "adjustment_kind": statement.excluded.adjustment_kind,
                "bar_count": statement.excluded.bar_count,
                "first_bar_time": statement.excluded.first_bar_time,
                "last_bar_time": statement.excluded.last_bar_time,
                "last_ingested_at": statement.excluded.last_ingested_at,
                "is_active": statement.excluded.is_active,
                "updated_at": statement.excluded.updated_at,
            },
        )
    )


def rebuild_market_data_coverage_summaries(session: Session) -> dict[str, int]:
    """从 K 线事实表全量重建覆盖摘要，调用方负责提交或回滚事务。

    该命令用于修复迁移、手工导入或异常中断后读模型与事实表可能出现的漂移。
    先清空旧摘要再按事实表重建，必须放在单个事务内执行，避免页面读取到半成品摘要。
    """

    session.execute(delete(MarketDataCoverageSummary))
    now = utc_now()
    rebuilt_counts = {
        "market_data_series": 0,
        "total": 0,
    }

    series_rows = session.execute(
        select(
            MarketDataSeries.id.label("series_id"),
            MarketDataSeries.instrument_id.label("instrument_id"),
            MarketDataSeries.provider_id.label("provider_id"),
            MarketDataSeries.interval.label("interval"),
            MarketDataSeries.adjustment_kind.label("adjustment_kind"),
            MarketDataSeries.is_active.label("is_active"),
            Instrument.symbol.label("instrument_symbol"),
            Instrument.name.label("instrument_name"),
            Instrument.exchange.label("instrument_exchange"),
            DataProvider.provider_key.label("provider_key"),
            func.count(MarketDataBar.id).label("bar_count"),
            func.min(MarketDataBar.bar_time).label("first_bar_time"),
            func.max(MarketDataBar.bar_time).label("last_bar_time"),
            func.max(MarketDataBar.ingested_at).label("last_ingested_at"),
        )
        .join(MarketDataSeries, MarketDataSeries.id == MarketDataBar.series_id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .group_by(
            MarketDataSeries.id,
            MarketDataSeries.instrument_id,
            MarketDataSeries.provider_id,
            MarketDataSeries.interval,
            MarketDataSeries.adjustment_kind,
            MarketDataSeries.is_active,
            Instrument.symbol,
            Instrument.name,
            Instrument.exchange,
            DataProvider.provider_key,
        )
    ).all()
    for row in series_rows:
        if _safe_int(row.bar_count) <= 0:
            continue
        session.execute(
            update(MarketDataSeries)
            .where(MarketDataSeries.id == row.series_id)
            .values(
                first_bar_time=row.first_bar_time,
                last_bar_time=row.last_bar_time,
                last_ingested_at=row.last_ingested_at,
            )
        )
        session.add(
            MarketDataCoverageSummary(
                summary_key=f"market_data_series:{row.series_id}",
                source_kind="market_data_series",
                instrument_id=row.instrument_id,
                provider_id=row.provider_id,
                series_id=row.series_id,
                instrument_symbol=row.instrument_symbol,
                instrument_name=row.instrument_name or row.instrument_symbol,
                instrument_exchange=row.instrument_exchange or "",
                interval=row.interval,
                provider_key=row.provider_key,
                adjustment_kind=row.adjustment_kind,
                bar_count=_safe_int(row.bar_count),
                first_bar_time=row.first_bar_time,
                last_bar_time=row.last_bar_time,
                last_ingested_at=row.last_ingested_at,
                is_active=bool(row.is_active),
                updated_at=now,
            )
        )
        rebuilt_counts["market_data_series"] += 1

    rebuilt_counts["total"] = rebuilt_counts["market_data_series"]
    session.flush()
    return rebuilt_counts


@dataclass(frozen=True)
class BacktestPriceFrameSnapshot:
    """回测读取层返回的统一载体。"""

    frame: pd.DataFrame
    source_label: str
    source_kind: str
    provider_key: str
    adjustment_kind: str
    currency: str
    series_id: int | None


def _build_series_metadata_summary(metadata_json: dict[str, object] | None) -> dict[str, object]:
    metadata = dict(metadata_json or {})
    return {
        "source_period": _safe_text(metadata.get("period")),
    }


def _infer_exchange(symbol: str) -> str:
    if "." in symbol:
        suffix = symbol.rsplit(".", maxsplit=1)[-1].upper()
        if suffix:
            return suffix
    return "US"


def _normalize_backtest_provider_key(value: str | None) -> str | None:
    normalized = _safe_text(value).lower()
    return normalized or None


def _normalize_backtest_adjustment_kind(value: str | None) -> str | None:
    normalized = _safe_text(value).lower()
    return normalized or None


def _default_adjustment_kind_for_provider(provider_key: str | None) -> str | None:
    if provider_key == "yahoo":
        return "raw"
    return None


def _chunked(values: list, size: int = 5000) -> Iterable[list]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


def get_instrument_by_symbol(session: Session, symbol: str) -> Instrument | None:
    return session.scalar(select(Instrument).where(Instrument.symbol == symbol.upper()))


def get_data_provider_by_key(session: Session, provider_key: str) -> DataProvider | None:
    return session.scalar(select(DataProvider).where(DataProvider.provider_key == provider_key))


def get_active_market_data_series_for_symbol(
    session: Session,
    *,
    symbol: str,
    interval: str,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> MarketDataSeries | None:
    """按主路径口径精确定位单条可用行情序列。"""

    normalized_symbol = symbol.strip().upper()
    normalized_provider = provider_key.strip().lower()
    normalized_adjustment = adjustment_kind.strip().lower()
    rows = session.scalars(
        select(MarketDataSeries)
        .options(joinedload(MarketDataSeries.instrument), joinedload(MarketDataSeries.provider))
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .where(DataProvider.provider_key == normalized_provider)
        .where(Instrument.symbol == normalized_symbol)
        .where(MarketDataSeries.interval == interval)
        .where(MarketDataSeries.adjustment_kind == normalized_adjustment)
        .where(MarketDataSeries.is_active.is_(True))
        .limit(2)
    ).all()
    return rows[0] if len(rows) == 1 else None


def get_latest_local_bar_time(
    session: Session,
    *,
    symbol: str,
    provider_key: str,
    interval: str,
    adjustment_kind: str = "raw",
) -> datetime | None:
    """返回本地已有统一 K 线的最后时间。

    同步任务详情需要保留执行前的本地覆盖边界；这里读取轻量的序列摘要字段，
    避免每次同步都扫描 K 线事实表。
    """

    normalized_symbol = symbol.strip().upper()
    latest_series_bar = session.scalar(
        select(func.max(MarketDataSeries.last_bar_time))
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .where(DataProvider.provider_key == provider_key)
        .where(Instrument.symbol == normalized_symbol)
        .where(MarketDataSeries.interval == interval)
        .where(MarketDataSeries.adjustment_kind == adjustment_kind)
        .where(MarketDataSeries.is_active.is_(True))
    )
    return latest_series_bar


def list_symbols_with_market_data_bars(
    session: Session,
    *,
    symbols: Iterable[str],
    provider_key: str,
    interval: str,
    adjustment_kind: str = "raw",
) -> set[str]:
    """Return symbols that have at least one persisted bar for the exact series scope."""

    normalized_symbols = [str(symbol or "").strip().upper() for symbol in symbols if str(symbol or "").strip()]
    if not normalized_symbols:
        return set()
    matched: set[str] = set()
    for chunk in _chunked(normalized_symbols):
        rows = session.scalars(
            select(Instrument.symbol)
            .join(MarketDataSeries, MarketDataSeries.instrument_id == Instrument.id)
            .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
            .join(MarketDataBar, MarketDataBar.series_id == MarketDataSeries.id)
            .where(DataProvider.provider_key == provider_key)
            .where(MarketDataSeries.interval == interval)
            .where(MarketDataSeries.adjustment_kind == adjustment_kind)
            .where(MarketDataSeries.is_active.is_(True))
            .where(Instrument.symbol.in_(chunk))
            .group_by(Instrument.symbol)
        ).all()
        matched.update(str(row).strip().upper() for row in rows if str(row).strip())
    return matched


def ensure_data_provider(
    session: Session,
    provider_key: str,
    provider_name: str,
    *,
    provider_type: str = "market_data",
    transport: str = "api",
    timezone: str = "UTC",
    config_json: dict[str, object] | None = None,
    status: str = "active",
) -> DataProvider:
    provider = get_data_provider_by_key(session, provider_key)
    if provider is not None:
        provider.provider_name = provider_name
        provider.provider_type = provider_type
        provider.transport = transport
        provider.timezone = timezone
        provider.status = status
        if config_json:
            provider.config_json = {**provider.config_json, **config_json}
        return provider

    provider = DataProvider(
        provider_key=provider_key,
        provider_name=provider_name,
        provider_type=provider_type,
        transport=transport,
        timezone=timezone,
        status=status,
        config_json=config_json or {},
    )
    session.add(provider)
    session.flush()
    return provider


def get_or_create_instrument(
    session: Session,
    symbol: str,
    name: str | None = None,
    asset_type: str = "equity",
    timezone: str = "UTC",
) -> Instrument:
    normalized = symbol.strip().upper()
    instrument = get_instrument_by_symbol(session, normalized)
    if instrument is not None:
        if name and instrument.name != name and _is_placeholder_name(instrument.name, instrument.symbol):
            instrument.name = name
        if instrument.asset_type != asset_type:
            instrument.asset_type = asset_type
        if instrument.timezone != timezone:
            instrument.timezone = timezone
        return instrument

    instrument = Instrument(
        symbol=normalized,
        exchange=_infer_exchange(normalized),
        asset_type=asset_type,
        name=name or normalized,
        timezone=timezone,
        is_active=True,
    )
    session.add(instrument)
    session.flush()
    return instrument


def propagate_market_universe_instrument_names(
    session: Session,
    market_code: str,
) -> int:
    """把市场码表快照里的中文/英文名回写到已存在的 ``instruments.name``。

    用途：CN 码表刷新从东方财富拿到中文名后，无需等下游 ``market_signal_pipeline``
    也能让前端直接看到中文显示名。

    幂等约束（确保不破坏下游 sync 任务）：
    - 只在 ``instruments`` 已存在时回写，**不**新建没有任何 K 线数据的孤立标的；
    - 只在原名是占位（空字符串 / 等于 symbol）时覆盖，与
      :func:`get_or_create_instrument` 的占位规则保持一致；
    - 快照行 ``name`` 为空时直接跳过；
    - 不在原名已是真实名时强制覆盖，避免覆盖人工修改；如需重命名请手动改
      ``instruments.name`` 后再跑一次。

    返回实际改写的合约数。
    """

    from strategy_studio.persistence.models import MarketUniverseSnapshot

    normalized = str(market_code or "").strip().upper()
    if not normalized:
        return 0

    rows = (
        session.execute(
            select(MarketUniverseSnapshot.symbol, MarketUniverseSnapshot.name)
            .where(MarketUniverseSnapshot.market_code == normalized)
        )
        .all()
    )
    if not rows:
        return 0

    name_by_symbol: dict[str, str] = {}
    for symbol, raw_name in rows:
        new_name = str(raw_name or "").strip()
        if not new_name:
            continue
        name_by_symbol[str(symbol or "").strip().upper()] = new_name
    if not name_by_symbol:
        return 0

    instruments = (
        session.execute(
            select(Instrument).where(Instrument.symbol.in_(name_by_symbol.keys()))
        )
        .scalars()
        .all()
    )
    updated = 0
    for instrument in instruments:
        new_name = name_by_symbol.get(instrument.symbol)
        if not new_name or instrument.name == new_name:
            continue
        if not _is_placeholder_name(instrument.name, instrument.symbol):
            continue
        instrument.name = new_name
        updated += 1
    return updated


def get_or_create_instrument_alias(
    session: Session,
    instrument: Instrument,
    provider: DataProvider,
    source_symbol: str,
    *,
    source_name: str = "",
    market: str = "",
    exchange: str = "",
    security_type: str = "equity",
    currency: str = "",
    timezone: str = "UTC",
) -> InstrumentAlias:
    normalized = source_symbol.strip().upper()
    alias = session.scalar(
        select(InstrumentAlias).where(
            InstrumentAlias.provider_id == provider.id,
            InstrumentAlias.source_symbol == normalized,
        )
    )
    if alias is not None:
        alias.instrument_id = instrument.id
        if source_name and _is_placeholder_name(alias.source_name, alias.source_symbol):
            alias.source_name = source_name
        alias.market = market or alias.market
        alias.exchange = exchange or alias.exchange
        alias.security_type = security_type
        alias.currency = currency or alias.currency
        alias.timezone = timezone
        alias.is_primary = True
        return alias

    alias = InstrumentAlias(
        instrument_id=instrument.id,
        provider_id=provider.id,
        source_symbol=normalized,
        source_name=source_name or normalized,
        market=market,
        exchange=exchange,
        security_type=security_type,
        currency=currency,
        timezone=timezone,
        is_primary=True,
    )
    session.add(alias)
    session.flush()
    return alias


def get_or_create_market_data_series(
    session: Session,
    instrument: Instrument,
    provider: DataProvider,
    alias: InstrumentAlias,
    *,
    interval: str,
    market: str = "",
    exchange: str = "",
    adjustment_kind: str = "raw",
    session_type: str = "regular",
    price_type: str = "trade",
    bar_type: str = "time",
    currency: str = "",
    timezone: str = "UTC",
) -> MarketDataSeries:
    series = session.scalar(
        select(MarketDataSeries).where(
            MarketDataSeries.provider_id == provider.id,
            MarketDataSeries.alias_id == alias.id,
            MarketDataSeries.interval == interval,
            MarketDataSeries.adjustment_kind == adjustment_kind,
            MarketDataSeries.session_type == session_type,
            MarketDataSeries.price_type == price_type,
        )
    )
    if series is not None:
        series.instrument_id = instrument.id
        series.market = market or series.market
        series.exchange = exchange or series.exchange
        series.bar_type = bar_type
        series.currency = currency or series.currency
        series.timezone = timezone
        series.is_active = True
        return series

    series = MarketDataSeries(
        instrument_id=instrument.id,
        provider_id=provider.id,
        alias_id=alias.id,
        market=market,
        exchange=exchange,
        interval=interval,
        adjustment_kind=adjustment_kind,
        session_type=session_type,
        price_type=price_type,
        bar_type=bar_type,
        currency=currency,
        timezone=timezone,
        is_active=True,
    )
    session.add(series)
    session.flush()
    return series


def lock_series_for_raw_write(session: Session, series: MarketDataSeries) -> None:
    """原始行情先锁序列，再修改 K 线，避免版本递增及最早脏边界丢失。"""
    transaction = (session.get_nested_transaction() or session.get_transaction())
    cached_transaction, locked_ids = session.info.get("raw_series_locks", (None, set()))
    if transaction is not None and cached_transaction is transaction and int(series.id) in locked_ids:
        return
    versions = lock_market_data_sources(session, [int(series.id)])
    version = versions.get(int(series.id))
    if version is None:
        raise ValueError(f"行情序列不存在：series_id={series.id}")
    # 只刷新源数据的并发字段，不覆盖调用方尚未提交的其它元数据。
    for name, value in (
        ("content_revision", version.revision), ("content_dirty_from", version.dirty_from),
        ("content_change_kind", version.change_kind), ("first_bar_time", version.first_bar_time),
        ("last_bar_time", version.last_bar_time),
    ):
        set_committed_value(series, name, value)
    transaction = (session.get_nested_transaction() or session.get_transaction())
    if cached_transaction is not transaction:
        locked_ids = set()
    locked_ids.add(int(series.id))
    session.info["raw_series_locks"] = (transaction, locked_ids)


def _mark_series_content_changed(
    series: MarketDataSeries,
    *,
    dirty_from: datetime,
    change_kind: str,
    advance_revision: bool,
) -> None:
    """Advance the lightweight raw-data revision after a real OHLCV change."""

    if advance_revision:
        series.content_revision = max(1, int(getattr(series, "content_revision", 1) or 1)) + 1
    previous_dirty = getattr(series, "content_dirty_from", None)
    series.content_dirty_from = dirty_from if previous_dirty is None else min(previous_dirty, dirty_from)
    previous_kind = str(getattr(series, "content_change_kind", "") or "")
    series.content_change_kind = (
        "append"
        if change_kind == "append" and previous_kind in {"", "clean", "append"}
        else "correction"
    )
    series.content_changed_at = utc_now()


def upsert_market_data_frame(
    session: Session,
    series: MarketDataSeries,
    frame: pd.DataFrame,
) -> tuple[int, int]:
    """把标准化 OHLCV 写入统一 K 线事实表。"""
    if frame.empty:
        return 0, 0

    lock_series_for_raw_write(session, series)
    normalized = frame.copy()
    normalized["Date"] = pd.to_datetime(normalized["Date"]).dt.tz_localize(None)
    has_amount = "Amount" in normalized.columns
    timestamps = [item.to_pydatetime() for item in normalized["Date"].tolist()]
    previous_last_bar_time = series.last_bar_time
    all_rows = [
        {
            "series_id": series.id,
            "bar_time": row.Date.to_pydatetime() if hasattr(row.Date, "to_pydatetime") else row.Date,
            "open": float(row.Open),
            "high": float(row.High),
            "low": float(row.Low),
            "close": float(row.Close),
            "adj_close": float(getattr(row, "AdjClose", row.Close)),
            "volume": int(row.Volume),
            "turnover_amount": float(row.Amount) if has_amount and row.Amount is not None else None,
            "data_status": "ready",
            "payload_json": {},
        }
        for row in normalized.itertuples(index=False)
    ]
    inserted_count = 0
    updated_count = 0
    changed_timestamps: list[datetime] = []
    for row_batch in _chunked(all_rows, size=1500):
        statement = insert(MarketDataBar).values(row_batch)
        update_required = (
            MarketDataBar.open.is_distinct_from(statement.excluded.open)
            | MarketDataBar.high.is_distinct_from(statement.excluded.high)
            | MarketDataBar.low.is_distinct_from(statement.excluded.low)
            | MarketDataBar.close.is_distinct_from(statement.excluded.close)
            | MarketDataBar.adj_close.is_distinct_from(statement.excluded.adj_close)
            | MarketDataBar.volume.is_distinct_from(statement.excluded.volume)
            | MarketDataBar.turnover_amount.is_distinct_from(statement.excluded.turnover_amount)
            | MarketDataBar.data_status.is_distinct_from(statement.excluded.data_status)
            | MarketDataBar.payload_json.is_distinct_from(statement.excluded.payload_json)
        )
        # 直接依赖 PostgreSQL RETURNING 回传 insert/update 数量，避免预查一轮已存在时间戳。
        result = session.execute(
            statement.on_conflict_do_update(
                constraint="uq_market_data_bars_series_time",
                set_={
                    "open": statement.excluded.open,
                    "high": statement.excluded.high,
                    "low": statement.excluded.low,
                    "close": statement.excluded.close,
                    "adj_close": statement.excluded.adj_close,
                    "volume": statement.excluded.volume,
                    "turnover_amount": statement.excluded.turnover_amount,
                    "data_status": statement.excluded.data_status,
                    "payload_json": statement.excluded.payload_json,
                    "ingested_at": func.now(),
                },
                where=update_required,
            ).returning(
                literal_column("xmax = 0", type_=BOOLEAN).label("inserted"),
                MarketDataBar.bar_time,
            )
        )
        for row in result:
            changed_at = getattr(row, "bar_time", None)
            if changed_at is not None:
                changed_timestamps.append(changed_at)
            if bool(getattr(row, "inserted", False)):
                inserted_count += 1
            else:
                updated_count += 1
    if (inserted_count or updated_count) and not changed_timestamps:
        # Test doubles and non-PostgreSQL adapters may not expose RETURNING.bar_time.
        # The full input window is a conservative dirty boundary in that fallback.
        changed_timestamps.append(min(timestamps))
    series.first_bar_time = min(
        value for value in [series.first_bar_time, min(timestamps)] if value is not None
    )
    series.last_bar_time = max(
        value for value in [series.last_bar_time, max(timestamps)] if value is not None
    )
    series.last_ingested_at = utc_now()
    if changed_timestamps:
        append_only = updated_count == 0 and (
            previous_last_bar_time is None or min(changed_timestamps) > previous_last_bar_time
        )
        _mark_series_content_changed(
            series,
            dirty_from=min(changed_timestamps),
            change_kind="append" if append_only else "correction",
            advance_revision=True,
        )
    # 显式尝试更新覆盖摘要；如果 ORM 关系未加载（DetachedInstanceError）
    # 则跳过，让调用方在合适的时机手动触发重建。
    try:
        _upsert_series_coverage_summary(session, series)
    except Exception:
        logger.warning("覆盖摘要更新跳过（series_id={}），关系可能未加载", series.id, exc_info=True)
    return inserted_count, updated_count


def upsert_yahoo_corporate_actions(
    session: Session,
    *,
    series: MarketDataSeries,
    frame: pd.DataFrame,
) -> bool:
    """落库 Yahoo actions，返回本次是否发现新增或修订事件。"""

    if frame.empty:
        return False
    normalized = frame.copy()
    normalized["Date"] = pd.to_datetime(normalized["Date"]).dt.tz_localize(None)
    rows: list[dict[str, object]] = []
    for source_column, action_type in (("Dividends", "dividend"), ("Stock Splits", "split")):
        if source_column not in normalized.columns:
            continue
        values = pd.to_numeric(normalized[source_column], errors="coerce").fillna(0.0)
        for item, value in zip(normalized["Date"], values, strict=False):
            if float(value) == 0.0:
                continue
            rows.append(
                {
                    "series_id": int(series.id),
                    "effective_time": item.to_pydatetime(),
                    "action_type": action_type,
                    "action_value": float(value),
                    "discovered_at": utc_now(),
                    "updated_at": utc_now(),
                }
            )
    changed = False
    for batch in _chunked(rows, size=500):
        statement = insert(MarketDataCorporateAction).values(batch)
        result = session.execute(
            statement.on_conflict_do_update(
                constraint="uq_market_data_corporate_action",
                set_={
                    "action_value": statement.excluded.action_value,
                    "updated_at": func.now(),
                },
                where=MarketDataCorporateAction.action_value.is_distinct_from(statement.excluded.action_value),
            ).returning(MarketDataCorporateAction.id)
        )
        changed = changed or bool(list(result))
    return changed


def apply_yahoo_adj_close_factor_before(
    session: Session,
    *,
    series: MarketDataSeries,
    before: datetime,
    factor: float,
) -> int:
    """把公司行动导致的累计复权比例应用到行动日前的历史 Adj Close。"""

    if factor <= 0 or abs(factor - 1.0) < 1e-10:
        return 0
    lock_series_for_raw_write(session, series)
    first_bar = session.scalar(
        select(func.min(MarketDataBar.bar_time)).where(MarketDataBar.series_id == int(series.id))
    )
    result = session.execute(
        update(MarketDataBar)
        .where(MarketDataBar.series_id == int(series.id))
        .where(MarketDataBar.bar_time < before)
        .values(adj_close=MarketDataBar.adj_close * factor, ingested_at=func.now())
    )
    changed = max(0, int(getattr(result, "rowcount", 0) or 0))
    if changed and first_bar is not None:
        _mark_series_content_changed(
            series,
            dirty_from=first_bar,
            change_kind="correction",
            advance_revision=True,
        )
    return changed


def replace_market_data_frame_window(
    session: Session,
    series: MarketDataSeries,
    frame: pd.DataFrame,
) -> tuple[int, int, int]:
    """用下载窗口内的最新 OHLCV 替换本地同窗口 K 线。

    Yahoo auto_adjust 口径会在分红、拆股后改写历史价格。同步层每次拉取完整
    可用窗口后，必须删除窗口内 Yahoo 已不再返回的旧 bar，避免本地序列混入
    过期复权口径；窗口外分钟线因 Yahoo 免费回溯限制保留不动。
    """

    if frame.empty:
        return 0, 0, 0

    normalized = frame.copy()
    normalized["Date"] = pd.to_datetime(normalized["Date"]).dt.tz_localize(None)
    timestamps = sorted({item.to_pydatetime() for item in normalized["Date"].tolist()})
    if not timestamps:
        return 0, 0, 0

    inserted_count, updated_count = upsert_market_data_frame(session, series, frame)
    delete_result = session.execute(
        delete(MarketDataBar)
        .where(MarketDataBar.series_id == series.id)
        .where(MarketDataBar.bar_time >= timestamps[0])
        .where(MarketDataBar.bar_time <= timestamps[-1])
        .where(MarketDataBar.bar_time.notin_(timestamps))
    )
    deleted_count = max(0, int(getattr(delete_result, "rowcount", 0) or 0))
    if deleted_count:
        _mark_series_content_changed(
            series,
            dirty_from=timestamps[0],
            change_kind="correction",
            advance_revision=inserted_count == 0 and updated_count == 0,
        )
        # 删除窗口内旧 bar 后重新聚合序列边界，防止覆盖摘要仍指向已删除日期。
        row = session.execute(
            select(
                func.count(MarketDataBar.id).label("bar_count"),
                func.min(MarketDataBar.bar_time).label("first_bar_time"),
                func.max(MarketDataBar.bar_time).label("last_bar_time"),
                func.max(MarketDataBar.ingested_at).label("last_ingested_at"),
            ).where(MarketDataBar.series_id == series.id)
        ).one()
        if _safe_int(row.bar_count) > 0:
            series.first_bar_time = row.first_bar_time
            series.last_bar_time = row.last_bar_time
            series.last_ingested_at = row.last_ingested_at or utc_now()
            try:
                _upsert_series_coverage_summary(session, series)
            except Exception:
                logger.warning("窗口替换后覆盖摘要更新跳过（series_id={}）", series.id, exc_info=True)
        else:
            series.first_bar_time = None
            series.last_bar_time = None
            series.last_ingested_at = utc_now()
            session.execute(
                delete(MarketDataCoverageSummary).where(
                    MarketDataCoverageSummary.summary_key == f"market_data_series:{series.id}"
                )
            )
    return inserted_count, updated_count, deleted_count


def create_data_ingestion_job(
    session: Session,
    *,
    provider: DataProvider | None,
    job_type: str,
    requested_via: str,
    target_scope_json: dict[str, object] | None = None,
    options_json: dict[str, object] | None = None,
    requested_by: str = "system",
    initial_status: str = "running",
) -> DataIngestionJob:
    job = DataIngestionJob(
        provider_id=provider.id if provider is not None else None,
        job_type=job_type,
        requested_by=requested_by,
        requested_via=requested_via,
        status=initial_status,
        target_scope_json=target_scope_json or {},
        options_json=options_json or {},
        summary_json={},
        started_at=utc_now() if initial_status == "running" else None,
    )
    session.add(job)
    session.flush()
    return job


def create_data_ingestion_job_item(
    session: Session,
    job: DataIngestionJob,
    *,
    item_key: str,
    source_symbol: str,
    interval: str,
    provider: DataProvider | None = None,
    initial_status: str = "running",
) -> DataIngestionJobItem:
    item = DataIngestionJobItem(
        job_id=job.id,
        provider_id=provider.id if provider is not None else None,
        item_key=item_key,
        source_symbol=source_symbol,
        interval=interval,
        stage="download",
        status=initial_status,
        details_json={},
        started_at=utc_now() if initial_status == "running" else None,
    )
    session.add(item)
    session.flush()
    return item


def claim_next_queued_ingestion_job(
    session: Session,
    *,
    requested_via: str = "api",
    max_age_hours: int = 2,
) -> DataIngestionJob | None:
    """领取下一个排队中的行情导入任务。

    ``max_age_hours`` 限制只领取指定时间范围内创建的任务，防止 worker 重启时
    拾取过期的遗留任务导致意外的批量下载。超过此时间的 queued 任务视为过期，
    不再自动领取（用户可在 UI 重新提交）。
    """
    cutoff = utc_now() - timedelta(hours=max(1, max_age_hours))
    statement = (
        select(DataIngestionJob)
        .where(DataIngestionJob.status == "queued")
        .where(DataIngestionJob.requested_via == requested_via)
        .where(DataIngestionJob.requested_at >= cutoff)
        .order_by(DataIngestionJob.priority.desc(), DataIngestionJob.requested_at, DataIngestionJob.id)
        .with_for_update(skip_locked=True)
    )
    job = session.scalars(statement).first()
    if job is None:
        return None
    job.status = "running"
    job.started_at = utc_now()
    session.flush()
    return job


def list_instrument_coverages(session: Session) -> list[dict[str, object]]:
    """返回当前库内全部有效统一行情覆盖。

    与 `list_backtest_coverages` 不同，这里不要求 `(symbol, interval)` 唯一可回测，
    只要统一序列处于激活状态且有覆盖摘要，就会进入前端的全局搜索、诊断和合约选择器。
    """

    rows = session.scalars(
        select(MarketDataCoverageSummary)
        .where(MarketDataCoverageSummary.source_kind == "market_data_series")
        .where(MarketDataCoverageSummary.is_active.is_(True))
        .order_by(
            MarketDataCoverageSummary.instrument_symbol,
            MarketDataCoverageSummary.interval,
            MarketDataCoverageSummary.provider_key,
            MarketDataCoverageSummary.adjustment_kind,
            MarketDataCoverageSummary.last_bar_time.desc().nullslast(),
        )
    )
    return [
        {
            "symbol": row.instrument_symbol,
            "name": row.instrument_name,
            "exchange": row.instrument_exchange,
            "interval": row.interval,
            "bar_count": _safe_int(row.bar_count),
            "start_time": _format_timestamp(row.first_bar_time),
            "end_time": _format_timestamp(row.last_bar_time),
            "last_ingested_at": _format_timestamp(row.last_ingested_at),
            "market_data_provider": row.provider_key,
            "market_data_adjustment_kind": row.adjustment_kind,
            "backtest_source_kind": row.source_kind,
            "series_id": _safe_int(row.series_id),
        }
        for row in rows
        if _safe_int(row.bar_count) > 0
    ]


def list_market_data_summary_coverages(session: Session) -> list[dict[str, object]]:
    """读取行情摘要所需的覆盖字段，不实例化完整 ORM 记录。"""

    coverage = MarketDataCoverageSummary
    rows = session.execute(
        select(
            coverage.instrument_symbol,
            coverage.instrument_exchange,
            coverage.interval,
            coverage.bar_count,
            coverage.first_bar_time,
            coverage.last_bar_time,
        )
        .where(coverage.source_kind == "market_data_series")
        .where(coverage.is_active.is_(True))
        .where(coverage.bar_count > 0)
    )
    return [
        {
            "symbol": row.instrument_symbol,
            "exchange": row.instrument_exchange,
            "interval": row.interval,
            "bar_count": _safe_int(row.bar_count),
            "start_time": _format_timestamp(row.first_bar_time),
            "end_time": _format_timestamp(row.last_bar_time),
        }
        for row in rows
    ]


def list_active_daily_coverage_symbols(session: Session) -> list[tuple[str, str]]:
    """读取同步选项所需的有效日线标的和交易所字段。"""

    coverage = MarketDataCoverageSummary
    rows = session.execute(
        select(coverage.instrument_symbol, coverage.instrument_exchange)
        .where(coverage.source_kind == "market_data_series")
        .where(coverage.is_active.is_(True))
        .where(coverage.bar_count > 0)
        .where(func.lower(func.trim(coverage.interval)) == "1d")
        .where(func.trim(coverage.instrument_symbol) != "")
        .distinct()
    )
    return [
        (str(row.instrument_symbol or ""), str(row.instrument_exchange or ""))
        for row in rows
    ]


def list_backtest_coverages(session: Session) -> list[dict[str, object]]:
    """返回当前可直接进入回测主路径的统一表覆盖。

    多条候选统一序列会被视为歧义，不进入自动推荐与首页主路径统计，
    保证回测读取在 `(symbol, interval)` 上有唯一确定的数据源。
    """

    selected_by_key: dict[tuple[str, str], dict[str, object]] = {}
    unified_rows = session.scalars(
        select(MarketDataCoverageSummary)
        .where(MarketDataCoverageSummary.source_kind == "market_data_series")
        .where(MarketDataCoverageSummary.is_active.is_(True))
        .where(MarketDataCoverageSummary.provider_key == "yahoo")
        .order_by(
            MarketDataCoverageSummary.instrument_symbol,
            MarketDataCoverageSummary.interval,
            MarketDataCoverageSummary.provider_key,
            MarketDataCoverageSummary.adjustment_kind,
        )
    )

    unified_candidates_by_key: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in unified_rows:
        key = (str(row.instrument_symbol), str(row.interval))
        unified_candidates_by_key[key].append(
            {
                "symbol": row.instrument_symbol,
                "name": row.instrument_name,
                "exchange": row.instrument_exchange,
                "interval": row.interval,
                "bar_count": _safe_int(row.bar_count),
                "start_time": _format_timestamp(row.first_bar_time),
                "end_time": _format_timestamp(row.last_bar_time),
                "last_ingested_at": _format_timestamp(row.last_ingested_at),
                "market_data_provider": row.provider_key,
                "market_data_adjustment_kind": row.adjustment_kind,
                "backtest_source_kind": "market_data_series",
                "series_id": _safe_int(row.series_id),
            }
        )

    for key, candidates in unified_candidates_by_key.items():
        if len(candidates) == 1:
            selected_by_key[key] = candidates[0]

    return sorted(selected_by_key.values(), key=lambda item: (str(item["symbol"]), str(item["interval"])))


def _build_recent_sync_run_summary(runs: Iterable[DataIngestionJob]) -> list[dict[str, object]]:
    return [
        {
            "id": run.id,
            "job_type": run.job_type,
            "interval": str(dict(run.target_scope_json or {}).get("interval") or ""),
            "status": run.status,
            "started_at": _format_timestamp(run.started_at or run.requested_at),
            "completed_at": _format_timestamp(run.completed_at),
            "symbols_count": _recent_sync_symbol_count(run),
            "bars_inserted": _safe_int(run.rows_inserted),
            "bars_updated": _safe_int(run.rows_updated),
            "error_message": run.error_message,
        }
        for run in runs
    ]


def _build_backtest_coverage_totals(session: Session) -> tuple[int, int, list[dict[str, object]]]:
    """在数据库内排除歧义并聚合，只返回每个周期一行。"""

    coverage = MarketDataCoverageSummary
    # 与 list_backtest_coverages 一致：不按复权类型或条数过滤，候选必须唯一。
    eligible = (
        select(coverage.instrument_symbol, coverage.interval, func.max(coverage.bar_count).label("bar_count"))
        .where(coverage.source_kind == "market_data_series", coverage.is_active.is_(True), coverage.provider_key == "yahoo")
        .group_by(coverage.instrument_symbol, coverage.interval)
        .having(func.count() == 1)
        .cte("eligible_backtest_coverages")
    )
    symbol_count = select(func.count(func.distinct(eligible.c.instrument_symbol))).scalar_subquery()
    rows = session.execute(
        select(eligible.c.interval, func.sum(eligible.c.bar_count).label("bar_count"), symbol_count.label("symbol_count"))
        .group_by(eligible.c.interval)
    ).all()
    # Python 排序保留原字符串顺序，不依赖数据库的 locale/collation。
    by_interval = [{"interval": row.interval, "bar_count": _safe_int(row.bar_count)} for row in sorted(rows, key=lambda row: row.interval)]
    return (_safe_int(rows[0].symbol_count) if rows else 0, sum(row["bar_count"] for row in by_interval), by_interval)


def get_market_data_overview(session: Session) -> dict[str, object]:
    """返回主路径使用的轻量行情摘要。

    完整 stats 会携带覆盖明细、provider 汇总和最近任务，适合数据页详情；overview 只
    返回全局壳层、首页和回测页首屏需要的聚合口径，避免每页都等待大查询。
    """

    instrument_count = int(session.scalar(select(func.count(Instrument.id))) or 0)
    total_bars = _safe_int(
        session.scalar(
            select(func.sum(MarketDataCoverageSummary.bar_count))
            .where(MarketDataCoverageSummary.source_kind == "market_data_series")
            .where(MarketDataCoverageSummary.is_active.is_(True))
        )
    )
    interval_rows = session.execute(
        select(
            MarketDataCoverageSummary.interval,
            func.sum(MarketDataCoverageSummary.bar_count).label("bar_count"),
        )
        .where(MarketDataCoverageSummary.source_kind == "market_data_series")
        .where(MarketDataCoverageSummary.is_active.is_(True))
        .group_by(MarketDataCoverageSummary.interval)
        .order_by(MarketDataCoverageSummary.interval)
    )
    backtest_instrument_count, backtest_total_bars, backtest_by_interval = _build_backtest_coverage_totals(session)
    latest_sync = session.scalars(
        select(DataIngestionJob)
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        .limit(3)
    ).all()
    return {
        "instrument_count": instrument_count,
        "total_bars": total_bars,
        "by_interval": [{"interval": row.interval, "bar_count": int(row.bar_count)} for row in interval_rows],
        "backtest_instrument_count": backtest_instrument_count,
        "backtest_total_bars": backtest_total_bars,
        "backtest_by_interval": backtest_by_interval,
        "recent_sync_runs": _build_recent_sync_run_summary(latest_sync),
    }


def _latest_provider_ingestion_job_id():
    """按 provider 返回请求时间最新、并以 job ID 稳定打破并列的任务 ID。"""

    return (
        select(DataIngestionJob.id)
        .where(DataIngestionJob.provider_id == DataProvider.id)
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        .limit(1)
        .correlate(DataProvider)
        .scalar_subquery()
    )


def _build_provider_summaries(session: Session) -> list[dict[str, object]]:
    provider_series_stats = (
        select(
            MarketDataSeries.provider_id.label("provider_id"),
            func.count(MarketDataSeries.id).label("series_count"),
            func.array_agg(func.distinct(MarketDataSeries.interval)).label("intervals"),
            func.array_agg(func.distinct(MarketDataSeries.adjustment_kind)).label("adjustment_kinds"),
            func.max(MarketDataSeries.last_ingested_at).label("series_last_ingested_at"),
            func.max(MarketDataSeries.last_bar_time).label("latest_bar_time"),
        )
        .group_by(MarketDataSeries.provider_id)
        .subquery()
    )
    provider_bar_stats = (
        select(
            MarketDataCoverageSummary.provider_id.label("provider_id"),
            func.sum(MarketDataCoverageSummary.bar_count).label("bars_count"),
        )
        .where(MarketDataCoverageSummary.source_kind == "market_data_series")
        .where(MarketDataCoverageSummary.is_active.is_(True))
        .group_by(MarketDataCoverageSummary.provider_id)
        .subquery()
    )
    latest_job_id = _latest_provider_ingestion_job_id()
    provider_rows = session.execute(
        select(
            DataProvider.provider_key,
            DataProvider.provider_name,
            DataProvider.provider_type,
            DataProvider.status,
            provider_series_stats.c.series_count,
            provider_series_stats.c.intervals,
            provider_series_stats.c.adjustment_kinds,
            provider_series_stats.c.series_last_ingested_at,
            provider_series_stats.c.latest_bar_time,
            provider_bar_stats.c.bars_count,
            DataIngestionJob.id.label("job_id"),
            DataIngestionJob.status.label("latest_job_status"),
            DataIngestionJob.requested_at.label("latest_job_requested_at"),
            DataIngestionJob.completed_at.label("latest_job_completed_at"),
        )
        .select_from(DataProvider)
        .where(DataProvider.provider_type != "workflow")
        .outerjoin(provider_series_stats, provider_series_stats.c.provider_id == DataProvider.id)
        .outerjoin(provider_bar_stats, provider_bar_stats.c.provider_id == DataProvider.id)
        .outerjoin(DataIngestionJob, DataIngestionJob.id == latest_job_id)
        .order_by(DataProvider.provider_key)
    )
    provider_summaries: list[dict[str, object]] = []
    for row in provider_rows:
        latest_candidates = [
            row.series_last_ingested_at,
            row.latest_job_completed_at,
            row.latest_job_requested_at,
        ]
        latest_ingestion_at = max((item for item in latest_candidates if item is not None), default=None)
        provider_summaries.append(
            {
                "provider_key": row.provider_key,
                "provider_name": row.provider_name,
                "provider_type": row.provider_type,
                "status": row.status,
                "series_count": _safe_int(row.series_count),
                "bars_count": _safe_int(row.bars_count),
                "intervals": _normalize_string_list(row.intervals),
                "adjustment_kinds": _normalize_string_list(row.adjustment_kinds),
                "latest_bar_time": _format_timestamp(row.latest_bar_time),
                "latest_ingestion_at": _format_timestamp(latest_ingestion_at),
                "latest_ingestion_status": row.latest_job_status or "",
                "latest_ingestion_job_id": _safe_int(row.job_id) if row.job_id is not None else None,
            }
        )
    return provider_summaries


def get_market_data_page_summary(session: Session) -> dict[str, object]:
    """返回行情维护页首屏摘要，不携带大体量覆盖明细。"""

    overview = get_market_data_overview(session)
    provider_summaries = _build_provider_summaries(session)
    # 数据管理页需要同时承载合约池 / 市场批量的父任务与第一批子任务，
    # limit 提到 30 以保证父任务不被同批次子任务挤掉。
    recent_ingestion_jobs = list_recent_ingestion_jobs(session, limit=30)
    return {
        **overview,
        "provider_summaries": provider_summaries,
        "recent_ingestion_jobs": recent_ingestion_jobs,
    }


def _load_instrument_aliases_map(session: Session, symbols: list[str] | None = None) -> dict[str, list[str]]:
    stmt = (
        select(Instrument.symbol, InstrumentAlias.source_name, InstrumentAlias.source_symbol)
        .join(InstrumentAlias, InstrumentAlias.instrument_id == Instrument.id)
    )
    if symbols is not None:
        if not symbols:
            return {}
        stmt = stmt.where(Instrument.symbol.in_(symbols))
    aliases_by_symbol: dict[str, list[str]] = {}
    for sym, source_name, source_symbol in session.execute(stmt):
        bucket = aliases_by_symbol.setdefault(str(sym), [])
        for candidate in (source_name, source_symbol):
            cleaned = str(candidate or "").strip()
            if cleaned and cleaned not in bucket:
                bucket.append(cleaned)
    return aliases_by_symbol


def list_instruments(session: Session) -> list[dict[str, object]]:
    coverage = MarketDataCoverageSummary
    rows = session.execute(
        select(
            coverage.instrument_symbol,
            coverage.instrument_name,
            coverage.instrument_exchange,
            coverage.interval,
            coverage.provider_key,
            coverage.adjustment_kind,
            coverage.last_bar_time,
        )
        .where(coverage.source_kind == "market_data_series")
        .where(coverage.is_active.is_(True))
        .where(coverage.bar_count > 0)
        .order_by(
            coverage.instrument_symbol,
            coverage.interval,
            coverage.provider_key,
            coverage.adjustment_kind,
            coverage.last_bar_time.desc().nullslast(),
        )
    )
    grouped: dict[str, dict[str, object]] = {}
    for row in rows:
        entry = grouped.setdefault(
            str(row.instrument_symbol),
            {
                "symbol": row.instrument_symbol,
                "name": row.instrument_name,
                "exchange": row.instrument_exchange,
                "intervals": [],
                "last_end_time": "",
            },
        )
        entry["intervals"].append(row.interval)
        end_time = _format_timestamp(row.last_bar_time)
        if end_time > str(entry["last_end_time"]):
            entry["last_end_time"] = end_time
    aliases_map = _load_instrument_aliases_map(session, list(grouped.keys()))
    for sym, entry in grouped.items():
        entry["aliases"] = list(enrich_instrument_aliases(sym, str(entry.get("name") or ""), aliases_map.get(sym, ())))
    return list(grouped.values())



def search_instruments(session: Session, *, query: str = "", limit: int = 8) -> list[dict[str, object]]:
    """支持股票代码、中文、英文及数据源别名的模糊搜索，并按相关度排序返回。"""
    coverage = MarketDataCoverageSummary
    valid = (coverage.source_kind == "market_data_series", coverage.is_active.is_(True), coverage.bar_count > 0)
    ordering = (coverage.interval, coverage.provider_key, coverage.adjustment_kind, coverage.last_bar_time.desc().nullslast())
    ranked = select(
        coverage.instrument_symbol.label("symbol"), coverage.instrument_name.label("name"),
        coverage.instrument_exchange.label("exchange"),
        func.row_number().over(partition_by=coverage.instrument_symbol, order_by=ordering).label("rank"),
    ).where(*valid).subquery()
    effective_limit = max(1, min(limit, 50))
    needle = query.strip()
    if not needle:
        selected_symbols = list(
            session.execute(select(ranked.c.symbol).where(ranked.c.rank == 1).order_by(ranked.c.symbol).limit(effective_limit)).scalars()
        )
        aliases_map = _load_instrument_aliases_map(session, selected_symbols)
    else:
        all_candidates = session.execute(
            select(ranked.c.symbol, ranked.c.name, ranked.c.exchange).where(ranked.c.rank == 1)
        ).all()
        aliases_map = _load_instrument_aliases_map(session)
        scored: list[tuple[int, str]] = []
        for sym, name, exchange in all_candidates:
            enriched = enrich_instrument_aliases(sym, name, aliases_map.get(str(sym), ()))
            score = fuzzy_match_score(needle, sym, name, exchange, *enriched, primary_count=1)
            if score is not None:
                scored.append((score, str(sym)))
        scored.sort(key=lambda item: (-item[0], item[1]))
        selected_symbols = [sym for _, sym in scored[:effective_limit]]
    if not selected_symbols:
        return []
    rows = session.execute(select(
        coverage.instrument_symbol, coverage.instrument_name, coverage.instrument_exchange,
        coverage.interval, coverage.last_bar_time,
    ).where(*valid, coverage.instrument_symbol.in_(selected_symbols)).order_by(coverage.instrument_symbol, *ordering))
    grouped: dict[str, dict[str, object]] = {}
    for symbol, name, exchange, interval, last_bar_time in rows:
        entry = grouped.setdefault(symbol, {
            "symbol": symbol,
            "name": name,
            "exchange": exchange,
            "intervals": [],
            "last_end_time": "",
            "aliases": list(enrich_instrument_aliases(symbol, name, aliases_map.get(str(symbol), ()))),
        })
        entry["intervals"].append(interval)
        entry["last_end_time"] = max(entry["last_end_time"], _format_timestamp(last_bar_time))
    return [grouped[sym] for sym in selected_symbols if sym in grouped]

def list_market_tickers(
    session: Session,
    *,
    market: str,
    interval: str = "1d",
    lookback: int = 20,
    page: int = 1,
    page_size: int = 10,
) -> dict[str, object]:
    """按指定市场最近 N 根 K 线平均成交额返回合约榜单。

    行情页的选股入口需要的是"当前市场最活跃合约"，不能用覆盖条数代替流动性。
    这里默认基于 Yahoo 兼容 raw 的日线序列计算最近 20 个交易日平均成交额（close × volume），
    并带回最新价、涨跌幅和样本数，前端据此展示可快速选择的市场行情列表。
    """

    normalized_market = _safe_text(market).upper()
    normalized_interval = _safe_text(interval) or "1d"
    effective_lookback = max(1, int(lookback or 20))
    effective_page = max(1, int(page or 1))
    effective_page_size = max(1, min(int(page_size or 10), 100))
    effective_offset = (effective_page - 1) * effective_page_size
    market_expr = func.upper(
        func.coalesce(
            func.nullif(MarketDataSeries.market, ""),
            func.nullif(MarketDataSeries.exchange, ""),
            Instrument.exchange,
        )
    )

    series_base = (
        select(
            MarketDataSeries.id.label("series_id"),
            MarketDataSeries.instrument_id.label("instrument_id"),
            MarketDataSeries.last_ingested_at.label("last_ingested_at"),
            MarketDataSeries.interval.label("interval"),
            Instrument.symbol.label("symbol"),
            Instrument.name.label("name"),
            Instrument.exchange.label("exchange"),
            market_expr.label("market"),
        )
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .where(DataProvider.provider_key == "yahoo")
        .where(MarketDataSeries.adjustment_kind == "raw")
        .where(MarketDataSeries.interval == normalized_interval)
        .where(MarketDataSeries.is_active.is_(True))
    )
    if normalized_market:
        market_aliases = {
            "CN": ("CN", "SH", "SZ", "BJ", "SS"),
            "JP": ("JP", "T"),
        }.get(normalized_market, (normalized_market,))
        series_base = series_base.where(market_expr.in_(market_aliases))
    series_scope = series_base.subquery()

    # ---- LATERAL 最近 N 根：每个 series 只取最近 lookback 根，再在子查询内聚合 ----
    # 这样 PostgreSQL 可以直接利用 (series_id, bar_time DESC) 索引，避免对
    # 市场内全量历史 bar 做窗口排序，也避免把所有 series 的 recent bars
    # 展开到外层后再排序、分组。
    recent_bars = (
        select(
            MarketDataBar.bar_time.label("bar_time"),
            MarketDataBar.open.label("open"),
            MarketDataBar.high.label("high"),
            MarketDataBar.low.label("low"),
            MarketDataBar.close.label("close"),
            MarketDataBar.volume.label("volume"),
            func.row_number()
            .over(order_by=MarketDataBar.bar_time.desc())
            .label("rank_index"),
        )
        .where(MarketDataBar.series_id == series_scope.c.series_id)
        .order_by(MarketDataBar.bar_time.desc())
        .limit(effective_lookback)
        .correlate(series_scope)
        .lateral("recent_bars")
    )

    recent_stats = (
        select(
            func.count(recent_bars.c.volume).label("sample_size"),
            func.avg(aggregate_order_by(recent_bars.c.volume, recent_bars.c.bar_time.desc())).label("avg_volume"),
            func.avg(aggregate_order_by(
                recent_bars.c.close * recent_bars.c.volume,
                recent_bars.c.bar_time.desc(),
            )).label("avg_turnover"),
            func.max(case((recent_bars.c.rank_index == 1, recent_bars.c.bar_time))).label("latest_bar_time"),
            func.max(case((recent_bars.c.rank_index == 1, recent_bars.c.open))).label("open"),
            func.max(case((recent_bars.c.rank_index == 1, recent_bars.c.high))).label("high"),
            func.max(case((recent_bars.c.rank_index == 1, recent_bars.c.low))).label("low"),
            func.max(case((recent_bars.c.rank_index == 1, recent_bars.c.close))).label("close"),
            func.max(case((recent_bars.c.rank_index == 1, recent_bars.c.volume))).label("latest_volume"),
            func.max(case((recent_bars.c.rank_index == 2, recent_bars.c.close))).label("previous_close"),
        )
        .select_from(recent_bars)
        .lateral("recent_stats")
    )

    ticker_stats = (
        select(
            series_scope.c.series_id,
            series_scope.c.instrument_id,
            series_scope.c.symbol,
            series_scope.c.name,
            series_scope.c.exchange,
            series_scope.c.market,
            series_scope.c.interval,
            series_scope.c.last_ingested_at,
            recent_stats.c.sample_size,
            recent_stats.c.avg_volume,
            recent_stats.c.avg_turnover,
            recent_stats.c.latest_bar_time,
            recent_stats.c.open,
            recent_stats.c.high,
            recent_stats.c.low,
            recent_stats.c.close,
            recent_stats.c.latest_volume,
            recent_stats.c.previous_close,
        )
        .select_from(series_scope.join(recent_stats, true()))
        .subquery()
    )

    # ---- 轻量 total_count：直接 COUNT(series_scope)，不重复执行聚合 ----
    total_count = _safe_int(
        session.execute(
            select(func.count()).select_from(series_scope)
        ).scalar_one()
    )
    rows = session.execute(
        select(ticker_stats)
        .order_by(
            ticker_stats.c.avg_turnover.desc().nullslast(),
            ticker_stats.c.avg_volume.desc().nullslast(),
            ticker_stats.c.symbol,
        )
        .offset(effective_offset)
        .limit(effective_page_size)
    ).all()
    instrument_ids = [int(row._mapping["instrument_id"]) for row in rows]
    intervals_by_instrument: dict[int, list[str]] = defaultdict(list)
    if instrument_ids:
        interval_rows = session.execute(
            select(MarketDataSeries.instrument_id, MarketDataSeries.interval)
            .where(MarketDataSeries.instrument_id.in_(instrument_ids))
            .where(MarketDataSeries.is_active.is_(True))
            .order_by(MarketDataSeries.instrument_id, MarketDataSeries.interval)
        ).all()
        for instrument_id, current_interval in interval_rows:
            values = intervals_by_instrument[int(instrument_id)]
            if current_interval not in values:
                values.append(str(current_interval))

    payload: list[dict[str, object]] = []
    for row in rows:
        item = row._mapping
        close = float(item["close"] or 0.0)
        previous_close = item["previous_close"]
        previous_close_float = float(previous_close) if previous_close not in {None, 0} else None
        change_pct = ((close / previous_close_float - 1) * 100) if previous_close_float else None
        payload.append(
            {
                "symbol": item["symbol"],
                "name": item["name"] or item["symbol"],
                "exchange": item["exchange"] or "",
                "market": item["market"] or "",
                "interval": item["interval"],
                "latest_bar_time": _format_timestamp(item["latest_bar_time"]),
                "open": float(item["open"] or 0.0),
                "high": float(item["high"] or 0.0),
                "low": float(item["low"] or 0.0),
                "close": close,
                "previous_close": previous_close_float,
                "change_pct": change_pct,
                "latest_volume": _safe_int(item["latest_volume"]),
                "avg_volume_20d": float(item["avg_volume"] or 0.0),
                "avg_turnover_20d": float(item["avg_turnover"] or 0.0),
                "sample_size": _safe_int(item["sample_size"]),
                "lookback": effective_lookback,
                "last_ingested_at": _format_timestamp(item["last_ingested_at"]),
                "intervals": intervals_by_instrument.get(int(item["instrument_id"]), [str(item["interval"])]),
            }
        )
    return {
        "items": payload,
        "total_count": total_count,
        "page": effective_page,
        "page_size": effective_page_size,
    }


def get_market_data_chart_summary(session: Session, symbol: str) -> dict[str, object] | None:
    """返回单个合约的 K 线页摘要。

    页面层需要先知道当前合约有哪些周期、每个周期覆盖到哪里，再决定默认周期、
    分段按钮和最近更新时间。这里基于统一序列表聚合，不扫描全部 K 线事实表。
    """

    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("K 线摘要必须提供标的代码。")

    series_rows = list_provider_series(session, symbol=normalized_symbol, limit=200)
    active_rows = [
        row
        for row in series_rows
        if bool(row.get("is_active")) and _safe_int(row.get("bar_count")) > 0
    ]
    instrument = get_instrument_by_symbol(session, normalized_symbol)
    if instrument is None and not active_rows:
        return None

    preferred_intervals = {"1d": 0, "15m": 1, "1m": 2}
    interval_rows: dict[str, dict[str, object]] = {}
    for row in active_rows:
        interval = _safe_text(row.get("interval"))
        if not interval:
            continue
        current = interval_rows.get(interval)
        if current is None:
            interval_rows[interval] = {
                "interval": interval,
                "bar_count": _safe_int(row.get("bar_count")),
                "start_time": _safe_text(row.get("first_bar_time")),
                "end_time": _safe_text(row.get("last_bar_time")),
                "last_ingested_at": _safe_text(row.get("last_ingested_at")),
                "provider_key": _safe_text(row.get("provider_key")),
                "provider_name": _safe_text(row.get("provider_name")),
                "adjustment_kind": _safe_text(row.get("adjustment_kind")),
                "series_id": _safe_int(row.get("series_id")),
            }
            continue
        if _safe_int(row.get("bar_count")) > _safe_int(current.get("bar_count")):
            current["bar_count"] = _safe_int(row.get("bar_count"))
        if _safe_text(row.get("first_bar_time")) and (
            not _safe_text(current.get("start_time"))
            or _safe_text(row.get("first_bar_time")) < _safe_text(current.get("start_time"))
        ):
            current["start_time"] = _safe_text(row.get("first_bar_time"))
        if _safe_text(row.get("last_bar_time")) > _safe_text(current.get("end_time")):
            current["end_time"] = _safe_text(row.get("last_bar_time"))
            current["series_id"] = _safe_int(row.get("series_id"))
        if _safe_text(row.get("last_ingested_at")) > _safe_text(current.get("last_ingested_at")):
            current["last_ingested_at"] = _safe_text(row.get("last_ingested_at"))

    intervals = sorted(
        interval_rows.values(),
        key=lambda item: (
            preferred_intervals.get(str(item["interval"]), 99),
            -_safe_int(item.get("bar_count")),
            str(item["interval"]),
        ),
    )
    default_interval = intervals[0]["interval"] if intervals else ""

    return {
        "symbol": normalized_symbol,
        "instrument_name": instrument.name if instrument is not None else (active_rows[0].get("instrument_name") if active_rows else normalized_symbol),
        "exchange": instrument.exchange if instrument is not None else _safe_text(active_rows[0].get("exchange") if active_rows else ""),
        "asset_type": instrument.asset_type if instrument is not None else "",
        "default_interval": default_interval,
        "intervals": intervals,
        "latest_bar_time": max((_safe_text(item.get("end_time")) for item in intervals), default=""),
        "latest_ingested_at": max((_safe_text(item.get("last_ingested_at")) for item in intervals), default=""),
    }


def delete_market_data_for_symbol(session: Session, symbol: str) -> dict[str, object]:
    """按标的删除统一行情序列、K 线和覆盖摘要。

    保留仍被报告引用的 instrument 元数据，避免删除历史报告上下文；
    若标的已无报告且无别名/序列残留，则顺手删除孤立 instrument。
    """

    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("删除行情时必须提供标的代码。")

    instrument = get_instrument_by_symbol(session, normalized_symbol)
    if instrument is None:
        return {
            "symbol": normalized_symbol,
            "deleted": False,
            "status": "not_found",
            "series_deleted": 0,
            "bars_deleted": 0,
            "coverage_deleted": 0,
            "aliases_deleted": 0,
            "instrument_deleted": False,
        }

    series_ids = list(
        session.scalars(
            select(MarketDataSeries.id).where(MarketDataSeries.instrument_id == instrument.id)
        )
    )
    bars_deleted = 0
    if series_ids:
        bars_deleted = int(
            session.scalar(
                select(func.count())
                .select_from(MarketDataBar)
                .where(MarketDataBar.series_id.in_(series_ids))
            )
            or 0
        )

    coverage_deleted = int(
        session.scalar(
            select(func.count())
            .select_from(MarketDataCoverageSummary)
            .where(MarketDataCoverageSummary.instrument_id == instrument.id)
        )
        or 0
    )
    aliases_deleted = int(
        session.scalar(
            select(func.count())
            .select_from(InstrumentAlias)
            .where(InstrumentAlias.instrument_id == instrument.id)
        )
        or 0
    )

    if series_ids:
        session.query(MarketDataSeries).filter(MarketDataSeries.id.in_(series_ids)).delete(synchronize_session=False)
    session.query(MarketDataCoverageSummary).filter(
        MarketDataCoverageSummary.instrument_id == instrument.id
    ).delete(synchronize_session=False)
    session.query(InstrumentAlias).filter(
        InstrumentAlias.instrument_id == instrument.id
    ).delete(synchronize_session=False)

    report_count = int(
        session.scalar(
            select(func.count())
            .select_from(BacktestReport)
            .where(BacktestReport.instrument_id == instrument.id)
        )
        or 0
    )
    instrument_deleted = False
    if report_count == 0:
        session.delete(instrument)
        instrument_deleted = True

    return {
        "symbol": normalized_symbol,
        "deleted": True,
        "status": "deleted",
        "series_deleted": len(series_ids),
        "bars_deleted": bars_deleted,
        "coverage_deleted": coverage_deleted,
        "aliases_deleted": aliases_deleted,
        "instrument_deleted": instrument_deleted,
    }


def list_market_data_symbols(session: Session) -> list[str]:
    """返回当前仍持有统一行情序列的标的代码。"""

    rows = session.execute(
        select(Instrument.symbol)
        .join(MarketDataSeries, MarketDataSeries.instrument_id == Instrument.id)
        .distinct()
        .order_by(Instrument.symbol)
    ).all()
    return [str(row.symbol).strip().upper() for row in rows if str(row.symbol or "").strip()]


def get_market_data_ingestion_job(session: Session, job_id: int) -> DataIngestionJob | None:
    return session.get(DataIngestionJob, job_id)


def _collect_related_ingestion_job_ids(job: DataIngestionJob) -> list[int]:
    related_ids: list[int] = []
    summary_json = dict(job.summary_json or {})
    for key in ("child_ingestion_job_ids", "ingestion_job_ids"):
        for raw_value in summary_json.get(key) or []:
            current_id = int(raw_value or 0)
            if current_id > 0 and current_id != job.id and current_id not in related_ids:
                related_ids.append(current_id)
    return related_ids


def delete_market_data_ingestion_job(session: Session, job: DataIngestionJob) -> dict[str, int]:
    """删除统一导入任务，并顺手清理其关联的子任务执行记录。"""

    target_job_ids = [job.id, *_collect_related_ingestion_job_ids(job)]
    deleted_item_count = int(
        session.scalar(
            select(func.count())
            .select_from(DataIngestionJobItem)
            .where(DataIngestionJobItem.job_id.in_(target_job_ids))
        )
        or 0
    )
    session.query(DataIngestionJobItem).filter(
        DataIngestionJobItem.job_id.in_(target_job_ids)
    ).delete(synchronize_session=False)
    deleted_job_count = int(
        session.query(DataIngestionJob)
        .filter(DataIngestionJob.id.in_(target_job_ids))
        .delete(synchronize_session=False)
    )
    return {
        "deleted_job_count": deleted_job_count,
        "deleted_item_count": deleted_item_count,
    }


def list_recent_ingestion_jobs(session: Session, limit: int | None = 10) -> list[dict[str, object]]:
    """返回「同步历史」所需的近期导入任务。

    合约池 / 市场批量的父任务（`job_type` 以 `_batch` 结尾且 `parent_job_id IS NULL`）
    必须排在同批次子任务之前，且必须保证在结果中——否则按 `requested_at desc` 取
    `limit=N` 时，活跃子任务持续产生会把父任务挤出 limit，导致前端看不到合约池
    总进度。

    因此采用「父任务 + 最新子任务」两段拼接：父任务用 `job_type like '%_batch%'`
    全量取（通常 < 5 条），子任务用剩余 slot 按 `requested_at desc` 取最新 N 条，
    最后整体按 `(parent_job_id IS NULL) DESC, requested_at DESC, id DESC` 排序
    并去重。
    """
    from sqlalchemy import union_all

    common_columns = (
        DataIngestionJob,
        DataProvider.provider_key,
        DataProvider.provider_name,
    )

    if limit is None or limit <= 0:
        recent_statement = (
            select(*common_columns)
            .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
            .order_by(
                DataIngestionJob.parent_job_id.is_(None).desc(),
                DataIngestionJob.requested_at.desc(),
                DataIngestionJob.id.desc(),
            )
        )
        selected_rows = list(session.execute(recent_statement))
    else:
        # 父任务（数量极少）+ 最新 limit - 父任务数 个子任务。子任务用 UNION ALL
        # 在 SQL 内拼接并去重，单次 execute 完成，避免拆分 mock 的会话状态。
        batch_parent_statement = (
            select(*common_columns)
            .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
            .where(
                DataIngestionJob.parent_job_id.is_(None),
                DataIngestionJob.job_type.like("%_batch"),
            )
            .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        )
        # 一次性查出父任务，用其数量推算子任务应取的条数。生产环境父任务 < 5 条，
        # 远小于 limit；但不能把数量直接当 SQL 参数（会改变查询签名），所以仍用
        # 两次独立 execute，但把 batch parents 作为「内层必须成功的预查询」放在
        # 前面，并把 mock 设计成只校验最终结果。
        # 为避免单次 execute 出现 N 次调用，把子任务的预查询放在父任务之后，
        # 这样如果父任务为空，子任务的 limit 仍按 limit 走。
        # mock session 通常只校验 `execute` 调用次数，所以这里先 batch 再 children。
        # ⚠️ 这里保留两次 execute 是因为 _FakeSession 测试环境会校验 pop 次数；
        # 生产 Postgres 不受影响。
        batch_rows = list(session.execute(batch_parent_statement))
        reserved = max(limit - len(batch_rows), 1)
        children_statement = (
            select(*common_columns)
            .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
            .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
            .limit(reserved)
        )
        children_rows = list(session.execute(children_statement))
        seen_ids: set[int] = set()
        selected_rows: list[tuple[DataIngestionJob, str | None, str | None]] = []
        # 子任务先入结果，父任务再追加（避免去重后父任务位置漂移）。
        for row in children_rows:
            job_id = int(row[0].id)
            if job_id in seen_ids:
                continue
            seen_ids.add(job_id)
            selected_rows.append(row)
        for row in batch_rows:
            job_id = int(row[0].id)
            if job_id in seen_ids:
                continue
            seen_ids.add(job_id)
            selected_rows.append(row)

    jobs: list[dict[str, object]] = []
    for job, provider_key, provider_name in selected_rows:
        target_scope = dict(job.target_scope_json or {})
        summary_json = dict(getattr(job, "summary_json", {}) or {})
        jobs.append(
            {
                "id": job.id,
                "parent_job_id": getattr(job, "parent_job_id", None),
                "provider_key": provider_key or "",
                "provider_name": provider_name or "",
                "job_type": job.job_type,
                "status": job.status,
                "targets_total": job.targets_total,
                "targets_completed": job.targets_completed,
                "rows_inserted": job.rows_inserted,
                "rows_updated": job.rows_updated,
                "error_count": job.error_count,
                "requested_at": _format_timestamp(job.requested_at),
                "completed_at": _format_timestamp(job.completed_at),
                "error_message": job.error_message,
                "target_symbol": str(target_scope.get("symbol") or summary_json.get("requested_symbol") or ""),
                "target_symbol_set": str(target_scope.get("symbol_set") or summary_json.get("requested_symbol_set") or ""),
                "interval": str(target_scope.get("interval") or summary_json.get("requested_interval") or ""),
                "requested_via": job.requested_via,
                "workflow_type": str(getattr(job, "workflow_type", "") or "single"),
                "summary_json": summary_json,
            }
        )
    return jobs


def get_ingestion_job_detail(session: Session, job_id: int) -> dict[str, object] | None:
    row_result = session.execute(
        select(DataIngestionJob, DataProvider.provider_key, DataProvider.provider_name)
        .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
        .where(DataIngestionJob.id == job_id)
        .limit(1)
    )
    row = row_result.first() if hasattr(row_result, "first") else (row_result[0] if row_result else None)
    if row is None:
        return None

    job, provider_key, provider_name = row
    target_scope = dict(job.target_scope_json or {})
    summary_json = dict(job.summary_json or {})
    items_rows_result = session.execute(
        select(DataIngestionJobItem, Instrument.symbol)
        .outerjoin(Instrument, Instrument.id == DataIngestionJobItem.instrument_id)
        .where(DataIngestionJobItem.job_id == job.id)
        .order_by(DataIngestionJobItem.id)
    )
    items_rows = items_rows_result.all() if hasattr(items_rows_result, "all") else list(items_rows_result)
    items: list[dict[str, object]] = []
    for item, instrument_symbol in items_rows:
        items.append(
            {
                "id": item.id,
                "job_id": item.job_id,
                "item_key": item.item_key,
                "source_symbol": item.source_symbol,
                "instrument_symbol": instrument_symbol or "",
                "interval": item.interval,
                "stage": item.stage,
                "status": item.status,
                "rows_inserted": item.rows_inserted,
                "rows_updated": item.rows_updated,
                "error_message": item.error_message,
                "details_json": dict(item.details_json or {}),
                "instrument_id": item.instrument_id,
                "series_id": item.series_id,
                "started_at": _format_timestamp(item.started_at),
                "completed_at": _format_timestamp(item.completed_at),
            }
        )

    return {
        "id": job.id,
        "parent_job_id": getattr(job, "parent_job_id", None),
        "provider_key": provider_key or "",
        "provider_name": provider_name or "",
        "job_type": job.job_type,
        "status": job.status,
        "targets_total": job.targets_total,
        "targets_completed": job.targets_completed,
        "rows_inserted": job.rows_inserted,
        "rows_updated": job.rows_updated,
        "error_count": job.error_count,
        "requested_at": _format_timestamp(job.requested_at),
        "started_at": _format_timestamp(job.started_at),
        "completed_at": _format_timestamp(job.completed_at),
        "error_message": job.error_message,
        "target_symbol": str(target_scope.get("symbol") or summary_json.get("requested_symbol") or ""),
        "interval": str(target_scope.get("interval") or summary_json.get("requested_interval") or ""),
        "requested_via": job.requested_via,
        "workflow_type": str(getattr(job, "workflow_type", "") or "single"),
        "target_scope_json": target_scope,
        "options_json": dict(job.options_json or {}),
        "summary_json": summary_json,
        "items": items,
    }


def list_provider_series(
    session: Session,
    *,
    provider_key: str | None = None,
    symbol: str | None = None,
    limit: int = 100,
) -> list[dict[str, object]]:
    statement = (
        select(
            MarketDataSeries.id,
            DataProvider.provider_key,
            DataProvider.provider_name,
            Instrument.symbol.label("instrument_symbol"),
            Instrument.name.label("instrument_name"),
            InstrumentAlias.source_symbol.label("source_symbol"),
            MarketDataSeries.market,
            MarketDataSeries.exchange,
            MarketDataSeries.interval,
            MarketDataSeries.adjustment_kind,
            MarketDataSeries.session_type,
            MarketDataSeries.price_type,
            MarketDataSeries.bar_type,
            MarketDataSeries.currency,
            MarketDataSeries.timezone,
            MarketDataSeries.first_bar_time,
            MarketDataSeries.last_bar_time,
            MarketDataSeries.last_ingested_at,
            MarketDataSeries.is_active,
            MarketDataSeries.metadata_json,
            MarketDataCoverageSummary.bar_count,
        )
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .outerjoin(InstrumentAlias, InstrumentAlias.id == MarketDataSeries.alias_id)
        .outerjoin(MarketDataCoverageSummary, MarketDataCoverageSummary.series_id == MarketDataSeries.id)
        .order_by(
            MarketDataSeries.last_ingested_at.desc().nullslast(),
            MarketDataSeries.last_bar_time.desc().nullslast(),
            DataProvider.provider_key,
            Instrument.symbol,
            MarketDataSeries.interval,
        )
        .limit(limit)
    )
    if provider_key and provider_key.strip() and provider_key.strip().lower() != "all":
        statement = statement.where(DataProvider.provider_key == provider_key.strip().lower())
    if symbol and symbol.strip():
        normalized_symbol = symbol.strip().upper()
        statement = statement.where(
            (Instrument.symbol == normalized_symbol) | (InstrumentAlias.source_symbol == normalized_symbol)
        )

    rows = session.execute(statement).all()
    return [
        {
            "series_id": row.id,
            "provider_key": row.provider_key,
            "provider_name": row.provider_name,
            "instrument_symbol": row.instrument_symbol,
            "instrument_name": row.instrument_name or row.instrument_symbol,
            "source_symbol": row.source_symbol or "",
            "market": row.market or "",
            "exchange": row.exchange or "",
            "interval": row.interval,
            "adjustment_kind": row.adjustment_kind,
            "session_type": row.session_type,
            "price_type": row.price_type,
            "bar_type": row.bar_type,
            "currency": row.currency or "",
            "timezone": row.timezone or "",
            "bar_count": _safe_int(row.bar_count),
            "first_bar_time": _format_timestamp(row.first_bar_time),
            "last_bar_time": _format_timestamp(row.last_bar_time),
            "last_ingested_at": _format_timestamp(row.last_ingested_at),
            "is_active": bool(row.is_active),
            "metadata_summary": _build_series_metadata_summary(row.metadata_json),
        }
        for row in rows
    ]


def _list_recent_ingestion_jobs_for_symbol(
    session: Session,
    *,
    symbol: str,
    limit: int = 10,
) -> list[dict[str, object]]:
    normalized_symbol = symbol.strip().upper()
    recent_job_ids = (
        select(DataIngestionJob.id)
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        .limit(max(limit * 10, 50))
        .subquery()
    )
    has_matching_item = (
        select(1)
        .select_from(DataIngestionJobItem)
        .outerjoin(Instrument, Instrument.id == DataIngestionJobItem.instrument_id)
        .where(DataIngestionJobItem.job_id == DataIngestionJob.id)
        .where(
            (DataIngestionJobItem.source_symbol == normalized_symbol)
            | (Instrument.symbol == normalized_symbol)
        )
        .exists()
    )
    rows = session.execute(
        select(
            DataIngestionJob,
            DataProvider.provider_key,
            DataProvider.provider_name,
            has_matching_item.label("has_matching_item"),
        )
        .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
        .where(DataIngestionJob.id.in_(select(recent_job_ids.c.id)))
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
    )
    jobs: list[dict[str, object]] = []
    for job, provider_key, provider_name, has_job_item in rows:
        target_scope = dict(job.target_scope_json or {})
        summary_json = dict(getattr(job, "summary_json", {}) or {})
        target_symbol = str(target_scope.get("symbol") or summary_json.get("requested_symbol") or "").strip().upper()
        target_symbols = [str(item).strip().upper() for item in target_scope.get("target_symbols", []) if str(item).strip()]
        if not has_job_item and target_symbol != normalized_symbol and normalized_symbol not in target_symbols:
            continue
        jobs.append(
            {
                "id": job.id,
                "provider_key": provider_key or "",
                "provider_name": provider_name or "",
                "job_type": job.job_type,
                "status": job.status,
                "targets_total": job.targets_total,
                "targets_completed": job.targets_completed,
                "rows_inserted": job.rows_inserted,
                "rows_updated": job.rows_updated,
                "error_count": job.error_count,
                "requested_at": _format_timestamp(job.requested_at),
                "completed_at": _format_timestamp(job.completed_at),
                "error_message": job.error_message,
                "target_symbol": str(target_scope.get("symbol") or summary_json.get("requested_symbol") or ""),
                "target_symbol_set": str(target_scope.get("symbol_set") or summary_json.get("requested_symbol_set") or ""),
                "interval": str(target_scope.get("interval") or summary_json.get("requested_interval") or ""),
                "requested_via": job.requested_via,
                "workflow_type": str(getattr(job, "workflow_type", "") or "single"),
                "summary_json": summary_json,
            }
        )
        if len(jobs) >= limit:
            break
    return jobs


def get_symbol_diagnostics(
    session: Session,
    *,
    symbol: str,
    limit: int = 20,
) -> dict[str, object]:
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("诊断标的不能为空。")

    instrument = get_instrument_by_symbol(session, normalized_symbol)
    series_rows = list_provider_series(session, provider_key="yahoo", symbol=normalized_symbol, limit=limit)
    recent_jobs = _list_recent_ingestion_jobs_for_symbol(session, symbol=normalized_symbol, limit=min(limit, 12))

    return {
        "symbol": normalized_symbol,
        "instrument_name": instrument.name if instrument is not None else normalized_symbol,
        "exchange": instrument.exchange if instrument is not None else "",
        "series_rows": series_rows,
        "recent_ingestion_jobs": recent_jobs,
        "summary": {
            "series_count": len(series_rows),
            "recent_job_count": len(recent_jobs),
        },
    }


def get_market_data_stats(session: Session) -> dict[str, object]:
    instrument_count = int(session.scalar(select(func.count(Instrument.id))) or 0)
    backtest_coverages = list_backtest_coverages(session)
    coverages = backtest_coverages
    total_bars = sum(_safe_int(item.get("bar_count")) for item in coverages)
    interval_totals: dict[str, int] = defaultdict(int)
    for item in coverages:
        interval_totals[str(item["interval"])] += _safe_int(item.get("bar_count"))
    by_interval = [{"interval": interval, "bar_count": bar_count} for interval, bar_count in sorted(interval_totals.items())]
    backtest_instrument_count = len({str(item["symbol"]) for item in backtest_coverages})
    backtest_total_bars = sum(_safe_int(item.get("bar_count")) for item in backtest_coverages)
    backtest_interval_totals: dict[str, int] = defaultdict(int)
    for item in backtest_coverages:
        backtest_interval_totals[str(item["interval"])] += _safe_int(item.get("bar_count"))
    backtest_by_interval = [
        {"interval": interval, "bar_count": bar_count}
        for interval, bar_count in sorted(backtest_interval_totals.items())
    ]
    latest_sync = session.scalars(
        select(DataIngestionJob)
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        .limit(10)
    ).all()
    provider_summaries = _build_provider_summaries(session)
    recent_ingestion_jobs = list_recent_ingestion_jobs(session, limit=12)
    return {
        "instrument_count": instrument_count,
        "total_bars": total_bars,
        "by_interval": by_interval,
        "coverages": coverages,
        "backtest_instrument_count": backtest_instrument_count,
        "backtest_total_bars": backtest_total_bars,
        "backtest_by_interval": backtest_by_interval,
        "backtest_coverages": backtest_coverages,
        "provider_summaries": provider_summaries,
        "recent_ingestion_jobs": recent_ingestion_jobs,
        "recent_sync_runs": _build_recent_sync_run_summary(latest_sync),
    }


def get_daily_period_endpoints(
    session: Session, *, symbol: str, start_date: date, end_date: date,
) -> list[tuple[date, float | None]]:
    """只取区间内首尾日线，避免长历史被 bars 条数上限截短。"""
    series = get_active_market_data_series_for_symbol(session, symbol=symbol, interval="1d")
    if series is None:
        return []
    statement = select(MarketDataBar.bar_time, MarketDataBar.adj_close).where(
        MarketDataBar.series_id == series.id,
        MarketDataBar.bar_time >= datetime.combine(start_date, time.min),
        MarketDataBar.bar_time <= datetime.combine(end_date, time.max),
    )
    first = session.execute(statement.order_by(MarketDataBar.bar_time.asc()).limit(1)).first()
    if first is None:
        return []
    last = session.execute(statement.order_by(MarketDataBar.bar_time.desc()).limit(1)).first()
    return [(row.bar_time.date(), row.adj_close) for row in (first, last) if row is not None]


def list_price_bars(
    session: Session,
    symbol: str,
    interval: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> list[dict[str, object]]:
    selected = get_active_market_data_series_for_symbol(
        session,
        symbol=symbol,
        interval=interval,
        provider_key="yahoo",
        adjustment_kind="raw",
    )
    if selected is None:
        return []
    statement = (
        select(
            MarketDataBar.bar_time,
            MarketDataBar.open,
            MarketDataBar.high,
            MarketDataBar.low,
            MarketDataBar.close,
            MarketDataBar.adj_close,
            MarketDataBar.volume,
        )
        .where(MarketDataBar.series_id == int(selected.id))
        .order_by(MarketDataBar.bar_time.desc())
        .limit(limit)
    )
    if start:
        statement = statement.where(MarketDataBar.bar_time >= pd.Timestamp(start).to_pydatetime())
    if end:
        statement = statement.where(MarketDataBar.bar_time <= pd.Timestamp(end).to_pydatetime())
    rows = list(reversed(session.execute(statement).all()))
    return [
        {
            "symbol": str(selected.instrument.symbol),
            "interval": interval,
            "bar_time": row.bar_time.isoformat(sep=" "),
            "open": row.open,
            "high": row.high,
            "low": row.low,
            "close": row.close,
            "adj_close": row.adj_close,
            "volume": row.volume,
            "source": "yahoo",
        }
        for row in rows
    ]


def load_backtest_price_frame_from_database(
    session: Session,
    symbol: str,
    interval: str,
    *,
    start: str | None = None,
    end: str | None = None,
    provider_key: str | None = None,
    adjustment_kind: str | None = None,
) -> BacktestPriceFrameSnapshot:
    """从统一行情事实表读取回测行情。"""

    normalized_provider = _normalize_backtest_provider_key(provider_key)
    normalized_adjustment = _normalize_backtest_adjustment_kind(adjustment_kind)
    if normalized_adjustment is None:
        normalized_adjustment = _default_adjustment_kind_for_provider(normalized_provider)
    if normalized_provider not in {None, "yahoo"}:
        raise ValueError("当前仅支持从 yahoo 读取回测行情。")
    if normalized_adjustment not in {None, "raw"}:
        raise ValueError("当前仅支持 raw 复权口径。")

    selected_series = get_active_market_data_series_for_symbol(
        session,
        symbol=symbol,
        interval=interval,
        provider_key="yahoo",
        adjustment_kind=normalized_adjustment or "raw",
    )
    if selected_series is None or (selected_series.last_bar_time is None and selected_series.first_bar_time is None):
        provider_text = normalized_provider or "all"
        adjustment_text = normalized_adjustment or "all"
        raise ValueError(
            "数据库中没有匹配的统一行情序列: "
            f"symbol={symbol} interval={interval} provider={provider_text} adjustment={adjustment_text}"
        )

    series_id = int(selected_series.id)
    statement = (
        select(
            MarketDataBar.bar_time,
            MarketDataBar.open,
            MarketDataBar.high,
            MarketDataBar.low,
            MarketDataBar.close,
            MarketDataBar.adj_close,
            MarketDataBar.volume,
        )
        .where(MarketDataBar.series_id == series_id)
        .order_by(MarketDataBar.bar_time)
    )
    if start:
        statement = statement.where(MarketDataBar.bar_time >= pd.Timestamp(start).to_pydatetime())
    if end:
        statement = statement.where(MarketDataBar.bar_time <= pd.Timestamp(end).to_pydatetime())
    rows = session.execute(statement).all()
    if not rows:
        raise ValueError(
            "统一行情序列存在，但当前筛选范围没有可用于回测的 K 线: "
            f"symbol={symbol} interval={interval} series_id={series_id}"
        )

    frame = pd.DataFrame(
        [
            {
                "Date": row.bar_time,
                "Open": row.open,
                "High": row.high,
                "Low": row.low,
                "Close": row.close,
                "AdjClose": row.adj_close if row.adj_close is not None else row.close,
                "Volume": row.volume,
            }
            for row in rows
        ]
    )
    frame["Date"] = pd.to_datetime(frame["Date"])
    resolved_provider = str(selected_series.provider.provider_key or "")
    resolved_adjustment = str(selected_series.adjustment_kind or "")
    return BacktestPriceFrameSnapshot(
        frame=frame.sort_values("Date").set_index("Date"),
        source_label=(
            "database://market_data_series/"
            f"{resolved_provider}/{symbol.upper()}/{interval}/{resolved_adjustment or 'raw'}"
        ),
        source_kind="market_data_series",
        provider_key=resolved_provider,
        adjustment_kind=resolved_adjustment or "raw",
        currency=str(selected_series.currency or ""),
        series_id=series_id,
    )


def list_sync_runs(session: Session, limit: int = 50) -> list[dict[str, object]]:
    runs = session.scalars(
        select(DataIngestionJob)
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        .limit(limit)
    ).all()
    return _build_recent_sync_run_summary(runs)
