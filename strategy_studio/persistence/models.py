from __future__ import annotations

"""平台数据库模型。"""

from datetime import UTC, date, datetime

from sqlalchemy import (
    BIGINT,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from strategy_studio.persistence.engine import Base
from strategy_studio.persistence.dca_pool_models import DcaPoolJob, DcaPoolItem  # noqa: F401


def utc_now() -> datetime:
    return datetime.now(UTC)


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    exchange: Mapped[str] = mapped_column(String(16))
    asset_type: Mapped[str] = mapped_column(String(32), default="equity")
    name: Mapped[str] = mapped_column(String(128))
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    aliases: Mapped[list["InstrumentAlias"]] = relationship(back_populates="instrument")
    market_data_series: Mapped[list["MarketDataSeries"]] = relationship(back_populates="instrument")
    holder_snapshots: Mapped[list["InstrumentHolderSnapshot"]] = relationship(back_populates="instrument")
    events: Mapped[list["InstrumentEvent"]] = relationship(back_populates="instrument")


class PlatformHeartbeat(Base):
    __tablename__ = "platform_heartbeats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    service_name: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    pid: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    details_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)


class DataProvider(Base):
    """可管理的数据渠道定义。

    当前只维护 Yahoo 一个数据源；pipeline workflow 不再作为独立 provider 暴露，
    而是通过 DataIngestionJob.workflow_type 字段表达（"single" / "pipeline"）。
    旧 TDX/Tushare provider 已在迁移中清理，防止后台继续暴露已经停止维护的数据入口。
    """

    __tablename__ = "data_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider_key: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    provider_name: Mapped[str] = mapped_column(String(64))
    provider_type: Mapped[str] = mapped_column(String(32), default="market_data")
    transport: Mapped[str] = mapped_column(String(32), default="api")
    status: Mapped[str] = mapped_column(String(16), default="active")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    config_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    aliases: Mapped[list["InstrumentAlias"]] = relationship(back_populates="provider")
    market_data_series: Mapped[list["MarketDataSeries"]] = relationship(back_populates="provider")
    ingestion_jobs: Mapped[list["DataIngestionJob"]] = relationship(back_populates="provider")
    instrument_holder_snapshots: Mapped[list["InstrumentHolderSnapshot"]] = relationship(back_populates="provider")
    instrument_events: Mapped[list["InstrumentEvent"]] = relationship(back_populates="provider")


class InstrumentAlias(Base):
    """保存同一标的在不同数据源中的代码映射。"""

    __tablename__ = "instrument_aliases"
    __table_args__ = (
        UniqueConstraint("provider_id", "source_symbol", name="uq_instrument_aliases_provider_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"), index=True)
    source_symbol: Mapped[str] = mapped_column(String(64))
    source_name: Mapped[str] = mapped_column(String(128), default="")
    market: Mapped[str] = mapped_column(String(32), default="")
    exchange: Mapped[str] = mapped_column(String(32), default="")
    security_type: Mapped[str] = mapped_column(String(32), default="equity")
    currency: Mapped[str] = mapped_column(String(16), default="")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    instrument: Mapped[Instrument] = relationship(back_populates="aliases")
    provider: Mapped[DataProvider] = relationship(back_populates="aliases")
    market_data_series: Mapped[list["MarketDataSeries"]] = relationship(back_populates="alias")


class InstrumentHolderSnapshot(Base):
    """持有人结构快照。"""

    __tablename__ = "instrument_holder_snapshots"
    __table_args__ = (
        Index("ix_instrument_holder_snapshots_lookup", "instrument_id", "holder_type", "reported_at"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    alias_id: Mapped[int | None] = mapped_column(ForeignKey("instrument_aliases.id", ondelete="SET NULL"), nullable=True, index=True)
    holder_type: Mapped[str] = mapped_column(String(32), nullable=False)
    holder_name: Mapped[str] = mapped_column(String(256), default="")
    pct_held: Mapped[float | None] = mapped_column(Float, nullable=True)
    shares: Mapped[float | None] = mapped_column(Float, nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    reported_at: Mapped[date | None] = mapped_column(Date, nullable=True)
    raw_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    instrument: Mapped[Instrument] = relationship(back_populates="holder_snapshots")
    provider: Mapped[DataProvider] = relationship(back_populates="instrument_holder_snapshots")


class InstrumentEvent(Base):
    """分红、拆股、财报日历与分析师推荐等标的事件。"""

    __tablename__ = "instrument_events"
    __table_args__ = (
        UniqueConstraint(
            "provider_id",
            "instrument_id",
            "event_type",
            "event_date",
            "event_key",
            name="uq_instrument_events_scope",
        ),
        Index("ix_instrument_events_lookup", "instrument_id", "event_type", "event_date"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"), nullable=False, index=True)
    alias_id: Mapped[int | None] = mapped_column(ForeignKey("instrument_aliases.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(16), default="")
    payload_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    instrument: Mapped[Instrument] = relationship(back_populates="events")
    provider: Mapped[DataProvider] = relationship(back_populates="instrument_events")


class MarketDataSeries(Base):
    """统一描述一组可持久化 K 线序列。"""

    __tablename__ = "market_data_series"
    __table_args__ = (
        UniqueConstraint(
            "provider_id",
            "alias_id",
            "interval",
            "adjustment_kind",
            "session_type",
            "price_type",
            name="uq_market_data_series_scope",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("data_providers.id", ondelete="CASCADE"), index=True)
    alias_id: Mapped[int | None] = mapped_column(ForeignKey("instrument_aliases.id", ondelete="SET NULL"), nullable=True, index=True)
    market: Mapped[str] = mapped_column(String(32), default="")
    exchange: Mapped[str] = mapped_column(String(32), default="")
    interval: Mapped[str] = mapped_column(String(16), index=True)
    bar_type: Mapped[str] = mapped_column(String(32), default="time")
    session_type: Mapped[str] = mapped_column(String(16), default="regular")
    adjustment_kind: Mapped[str] = mapped_column(String(32), default="raw")
    price_type: Mapped[str] = mapped_column(String(32), default="trade")
    currency: Mapped[str] = mapped_column(String(16), default="")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    first_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    content_revision: Mapped[int] = mapped_column(BIGINT, default=1, server_default="1")
    content_dirty_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    content_change_kind: Mapped[str] = mapped_column(String(16), default="bootstrap", server_default="bootstrap")
    content_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    instrument: Mapped[Instrument] = relationship(back_populates="market_data_series")
    provider: Mapped[DataProvider] = relationship(back_populates="market_data_series")
    alias: Mapped[InstrumentAlias | None] = relationship(back_populates="market_data_series")
    bars: Mapped[list["MarketDataBar"]] = relationship(back_populates="series", cascade="all, delete-orphan")
    corporate_actions: Mapped[list["MarketDataCorporateAction"]] = relationship(
        back_populates="series", cascade="all, delete-orphan"
    )


class MarketDataBar(Base):
    """统一 K 线事实表。

    这里按“序列 + 时间”唯一约束保存不同来源、不同市场、不同复权口径的 K 线。
    旧 `price_bars` 已由迁移下线，回测、统计和同步都以本表为唯一事实源。
    """

    __tablename__ = "market_data_bars"
    __table_args__ = (
        UniqueConstraint("series_id", "bar_time", name="uq_market_data_bars_series_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"), index=True)
    bar_time: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    adj_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume: Mapped[int] = mapped_column(BIGINT, default=0)
    turnover_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    open_interest: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    trade_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    data_status: Mapped[str] = mapped_column(String(16), default="ready")
    payload_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    series: Mapped[MarketDataSeries] = relationship(back_populates="bars")


class MarketDataCorporateAction(Base):
    """Yahoo 日线公司行动事实，用于驱动历史复权价的增量修订。"""

    __tablename__ = "market_data_corporate_actions"
    __table_args__ = (
        UniqueConstraint("series_id", "effective_time", "action_type", name="uq_market_data_corporate_action"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"), index=True)
    effective_time: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    action_type: Mapped[str] = mapped_column(String(16))
    action_value: Mapped[float] = mapped_column(Float)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    series: Mapped[MarketDataSeries] = relationship(back_populates="corporate_actions")


class MarketDataCoverageSummary(Base):
    """页面读取用行情覆盖摘要。

    大表 K 线只负责事实明细；页面首屏统计从该读模型读取，避免每次打开页面都
    对 `market_data_bars` 做全表 count/group by。
    """

    __tablename__ = "market_data_coverage_summaries"
    __table_args__ = (
        UniqueConstraint("summary_key", name="uq_market_data_coverage_summaries_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    summary_key: Mapped[str] = mapped_column(String(128), index=True)
    source_kind: Mapped[str] = mapped_column(String(32), index=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"), nullable=True, index=True)
    instrument_symbol: Mapped[str] = mapped_column(String(32), index=True)
    instrument_name: Mapped[str] = mapped_column(String(128), default="")
    instrument_exchange: Mapped[str] = mapped_column(String(16), default="")
    interval: Mapped[str] = mapped_column(String(16), index=True)
    provider_key: Mapped[str] = mapped_column(String(32), default="")
    adjustment_kind: Mapped[str] = mapped_column(String(32), default="")
    bar_count: Mapped[int] = mapped_column(BIGINT, default=0)
    first_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class DataIngestionJob(Base):
    """统一的数据导入任务。

    Yahoo 下载和 Yahoo pipeline workflow 都映射为同一种后台任务，
    这样前端可以共用列表、状态轮询和错误追踪逻辑。

    `provider_id` 始终指向真实的 Yahoo 渠道（pipeline workflow 本身就是
    Yahoo 之上的 orchestration）；具体的执行模式由 `workflow_type`
    字段表达（`"single"` 表示单周期请求，`"pipeline"` 表示按运行时配置
    串行入队的 Yahoo workflow）。
    """

    __tablename__ = "data_ingestion_jobs"
    __table_args__ = (
        Index(
            "ix_data_ingestion_jobs_provider_requested_id",
            "provider_id",
            "requested_at",
            "id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    parent_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("data_ingestion_jobs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True)
    job_type: Mapped[str] = mapped_column(String(32), index=True)
    workflow_type: Mapped[str] = mapped_column(String(16), default="single", index=True)
    requested_by: Mapped[str] = mapped_column(String(64), default="system")
    requested_via: Mapped[str] = mapped_column(String(16), default="api")
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    target_scope_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    options_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    summary_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    targets_total: Mapped[int] = mapped_column(Integer, default=0)
    targets_completed: Mapped[int] = mapped_column(Integer, default=0)
    rows_inserted: Mapped[int] = mapped_column(BIGINT, default=0)
    rows_updated: Mapped[int] = mapped_column(BIGINT, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # 父进程领取任务时写入 lease_owner + lease_expires_at；超时由父进程回收。
    lease_owner: Mapped[str] = mapped_column(String(64), default="", index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    provider: Mapped[DataProvider | None] = relationship(back_populates="ingestion_jobs")
    items: Mapped[list["DataIngestionJobItem"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class DataIngestionJobItem(Base):
    """任务拆分到单个标的/单个序列后的执行明细。"""

    __tablename__ = "data_ingestion_job_items"
    __table_args__ = (
        UniqueConstraint("job_id", "item_key", name="uq_data_ingestion_job_items_job_item"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("data_ingestion_jobs.id", ondelete="CASCADE"), index=True)
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    instrument_id: Mapped[int | None] = mapped_column(ForeignKey("instruments.id", ondelete="SET NULL"), nullable=True, index=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("market_data_series.id", ondelete="SET NULL"), nullable=True, index=True)
    item_key: Mapped[str] = mapped_column(String(128))
    source_symbol: Mapped[str] = mapped_column(String(64), default="")
    interval: Mapped[str] = mapped_column(String(16), default="")
    stage: Mapped[str] = mapped_column(String(32), default="prepare")
    status: Mapped[str] = mapped_column(String(16), default="queued")
    rows_inserted: Mapped[int] = mapped_column(BIGINT, default=0)
    rows_updated: Mapped[int] = mapped_column(BIGINT, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    details_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    job: Mapped[DataIngestionJob] = relationship(back_populates="items")


class DataProcessingWatermark(Base):
    """跨任务复用的数据处理成功水位。

    任务表记录一次执行过程；本表记录某个业务对象是否已经在指定业务日完成处理。
    K 线同步按合约维度记录，宏观同步按序列维度记录，便于单标的、按市场和定时任务
    共用同一套跳过判断。
    """

    __tablename__ = "data_processing_watermarks"
    __table_args__ = (
        UniqueConstraint(
            "domain",
            "process_key",
            "entity_key",
            name="uq_data_processing_watermarks_scope",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    domain: Mapped[str] = mapped_column(String(32), index=True)
    process_key: Mapped[str] = mapped_column(String(64), index=True)
    entity_key: Mapped[str] = mapped_column(String(128), index=True)
    entity_label: Mapped[str] = mapped_column(String(256), default="")
    provider_key: Mapped[str] = mapped_column(String(32), default="")
    source_key: Mapped[str] = mapped_column(String(32), default="")
    market: Mapped[str] = mapped_column(String(32), default="")
    success_date: Mapped[date] = mapped_column(Date, index=True)
    last_success_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    summary_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class SymbolPool(Base):
    """指数/主题标的池定义。

    `market_data_market_universe` 保存市场全集缓存；本表保存有业务含义的指数成分股快照，
    例如纳指 100、沪深 300。成员表直接使用 Yahoo Finance 代码，方便与 K 线数据按
    `symbol + market_code` 关联。
    """

    __tablename__ = "symbol_pools"
    __table_args__ = (
        UniqueConstraint("pool_key", "version_date", name="uq_symbol_pools_key_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pool_key: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    market_code: Mapped[str] = mapped_column(String(8), default="")
    index_provider: Mapped[str] = mapped_column(String(64), default="")
    source_name: Mapped[str] = mapped_column(String(128), default="")
    source_url: Mapped[str] = mapped_column(String(512), default="")
    source_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # 同一合约池按业务日期保存成员快照；未指定版本的读取始终选择最新日期。
    version_date: Mapped[date] = mapped_column(Date, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    members: Mapped[list["SymbolPoolMember"]] = relationship(back_populates="pool", cascade="all, delete-orphan")


class SymbolPoolMember(Base):
    """标的池成员快照。

    `symbol` 是 Yahoo Finance 可下载代码；`source_symbol` 保留来源网站原始代码，
    便于后续核对来源和排查后缀转换问题。
    """

    __tablename__ = "symbol_pool_members"
    __table_args__ = (
        UniqueConstraint("pool_id", "symbol", name="uq_symbol_pool_members_pool_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pool_id: Mapped[int] = mapped_column(ForeignKey("symbol_pools.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    source_symbol: Mapped[str] = mapped_column(String(32), default="")
    name: Mapped[str] = mapped_column(String(256), default="")
    market_code: Mapped[str] = mapped_column(String(8), default="")
    exchange: Mapped[str] = mapped_column(String(32), default="")
    rank: Mapped[int] = mapped_column(Integer, default=0)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    pool: Mapped[SymbolPool] = relationship(back_populates="members")


class TaskRun(Base):
    """CLI 任务编排的一次运行记录。

    这里不替代行情 / 回测队列表，只保存一次 YAML 编排与其子任务的归属关系，
    让 CLI 能从数据库恢复总进度并约束 WorkPool 只消费本次运行的任务。
    """

    __tablename__ = "task_runs"
    __table_args__ = (UniqueConstraint("run_key", name="uq_task_runs_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    source_path: Mapped[str] = mapped_column(Text, default="")
    source_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    requested_by: Mapped[str] = mapped_column(String(64), default="cli")
    config_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    runtime_config_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    summary_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    total_items: Mapped[int] = mapped_column(Integer, default=0)
    completed_items: Mapped[int] = mapped_column(Integer, default=0)
    failed_items: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    items: Mapped[list["TaskRunItem"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class TaskRunItem(Base):
    """CLI 编排中的单个任务项，关联到真正执行的行情或回测 job。"""

    __tablename__ = "task_run_items"
    __table_args__ = (
        UniqueConstraint("run_id", "item_order", name="uq_task_run_items_order"),
        Index("ix_task_run_items_job", "job_kind", "job_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("task_runs.id", ondelete="CASCADE"), index=True)
    item_order: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0)
    stage_key: Mapped[str] = mapped_column(String(32), default="queued")
    stage_message: Mapped[str] = mapped_column(Text, default="")
    job_kind: Mapped[str] = mapped_column(String(32), default="", index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    report_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    export_path: Mapped[str] = mapped_column(Text, default="")
    config_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    result_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    run: Mapped[TaskRun] = relationship(back_populates="items")


class IndicatorCalculationRun(Base):
    """技术指标批量计算任务。

    指标是 K 线事实表的派生数据，失败时可以删除后重算；单独记录 run 是为了让页面
    能判断某个序列的指标是否已经更新到最新 K 线窗口。
    """

    __tablename__ = "indicator_calculation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running", index=True)
    indicator_keys_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    parameter_scope_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    rows_upserted: Mapped[int] = mapped_column(BIGINT, default=0)
    first_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    series: Mapped[MarketDataSeries] = relationship()


class MarketDataIndicator(Base):
    """按 K 线时间对齐的默认技术指标宽表。"""

    __tablename__ = "market_data_indicators"
    __table_args__ = (
        UniqueConstraint("series_id", "bar_time", name="uq_market_data_indicators_series_time"),
        Index("ix_market_data_indicators_series_time_desc", "series_id", "bar_time"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"))
    bar_time: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    sma6: Mapped[float | None] = mapped_column(Float, nullable=True)
    sma13: Mapped[float | None] = mapped_column(Float, nullable=True)
    sma20: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema20: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema100: Mapped[float | None] = mapped_column(Float, nullable=True)
    wma20: Mapped[float | None] = mapped_column(Float, nullable=True)
    macd_dif: Mapped[float | None] = mapped_column(Float, nullable=True)
    macd_dea: Mapped[float | None] = mapped_column(Float, nullable=True)
    macd_hist: Mapped[float | None] = mapped_column(Float, nullable=True)
    adx14: Mapped[float | None] = mapped_column(Float, nullable=True)
    plus_di14: Mapped[float | None] = mapped_column(Float, nullable=True)
    minus_di14: Mapped[float | None] = mapped_column(Float, nullable=True)
    rsi14: Mapped[float | None] = mapped_column(Float, nullable=True)
    stochastic_k: Mapped[float | None] = mapped_column(Float, nullable=True)
    stochastic_d: Mapped[float | None] = mapped_column(Float, nullable=True)
    stochastic_j: Mapped[float | None] = mapped_column(Float, nullable=True)
    cci20: Mapped[float | None] = mapped_column(Float, nullable=True)
    roc12: Mapped[float | None] = mapped_column(Float, nullable=True)
    williams_r14: Mapped[float | None] = mapped_column(Float, nullable=True)
    boll_middle20_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    boll_upper20_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    boll_lower20_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    boll_bandwidth20_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    atr14: Mapped[float | None] = mapped_column(Float, nullable=True)
    natr14: Mapped[float | None] = mapped_column(Float, nullable=True)
    donchian_upper20: Mapped[float | None] = mapped_column(Float, nullable=True)
    donchian_lower20: Mapped[float | None] = mapped_column(Float, nullable=True)
    donchian_middle20: Mapped[float | None] = mapped_column(Float, nullable=True)
    keltner_middle20_10_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    keltner_upper20_10_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    keltner_lower20_10_2: Mapped[float | None] = mapped_column(Float, nullable=True)
    obv: Mapped[float | None] = mapped_column(Float, nullable=True)
    mfi14: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_ma20: Mapped[float | None] = mapped_column(Float, nullable=True)
    volume_ratio20: Mapped[float | None] = mapped_column(Float, nullable=True)
    rolling_return20: Mapped[float | None] = mapped_column(Float, nullable=True)
    rolling_volatility20: Mapped[float | None] = mapped_column(Float, nullable=True)
    rolling_max_drawdown60: Mapped[float | None] = mapped_column(Float, nullable=True)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    series: Mapped[MarketDataSeries] = relationship()


class SignalCalculationRun(Base):
    """行情信号批量计算任务。"""

    __tablename__ = "signal_calculation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="running", index=True)
    signal_keys_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    parameter_scope_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    points_upserted: Mapped[int] = mapped_column(BIGINT, default=0)
    events_upserted: Mapped[int] = mapped_column(BIGINT, default=0)
    segments_upserted: Mapped[int] = mapped_column(BIGINT, default=0)
    first_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_bar_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    series: Mapped[MarketDataSeries] = relationship()


class MarketDataSignalPoint(Base):
    """按 K 线时间对齐的行情信号状态和输出线。"""

    __tablename__ = "market_data_signal_points"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "signal_key",
            "parameter_hash",
            "bar_time",
            name="uq_market_data_signal_points_scope_time",
        ),
        Index(
            "ix_market_data_signal_points_scope_time_desc",
            "series_id",
            "signal_key",
            "parameter_hash",
            "bar_time",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"))
    signal_key: Mapped[str] = mapped_column(String(64))
    parameter_hash: Mapped[str] = mapped_column(String(40))
    bar_time: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    state: Mapped[str] = mapped_column(String(16), default="neutral")
    label: Mapped[str] = mapped_column(String(128), default="")
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    series: Mapped[MarketDataSeries] = relationship()


class MarketDataSignalEvent(Base):
    """稀疏行情信号事件，例如 EMA 金叉/死叉。"""

    __tablename__ = "market_data_signal_events"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "signal_key",
            "parameter_hash",
            "bar_time",
            "event_type",
            name="uq_market_data_signal_events_scope_time",
        ),
        Index(
            "ix_market_data_signal_events_scope_time_desc",
            "series_id",
            "signal_key",
            "parameter_hash",
            "bar_time",
        ),
        Index(
            "ix_market_data_signal_events_recent_lookup",
            "signal_key",
            "bar_time",
            "event_type",
            "series_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"))
    signal_key: Mapped[str] = mapped_column(String(64))
    parameter_hash: Mapped[str] = mapped_column(String(40))
    bar_time: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    event_type: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(128), default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    series: Mapped[MarketDataSeries] = relationship()


class MarketDataSignalSegment(Base):
    """按 signal 1/0 状态闭合的行情信号区间。"""

    __tablename__ = "market_data_signal_segments"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "signal_key",
            "parameter_hash",
            "start_time",
            name="uq_market_data_signal_segments_scope_start",
        ),
        Index(
            "ix_market_data_signal_segments_scope_start_desc",
            "series_id",
            "signal_key",
            "parameter_hash",
            "start_time",
        ),
        Index(
            "ix_market_data_signal_segments_recent_lookup",
            "signal_key",
            "start_time",
            "signal_status",
            "signal",
            "series_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"))
    signal_key: Mapped[str] = mapped_column(String(64))
    parameter_hash: Mapped[str] = mapped_column(String(40))
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    signal: Mapped[int] = mapped_column(Integer)
    start_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    since_ret: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_gain: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    max_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    signal_status: Mapped[int] = mapped_column(Integer, default=0)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    series: Mapped[MarketDataSeries] = relationship()


class SignalSegmentReadModel(Base):
    """Signals 页面使用的可重建窄读模型。"""

    __tablename__ = "signal_segment_read_models"
    __table_args__ = (
        Index("ix_signal_segment_read_signal_date", "signal_key", "start_date", "segment_id"),
        Index(
            "ix_signal_segment_read_status_direction_date",
            "signal_key", "signal_status", "signal", "start_date",
        ),
        Index("ix_signal_segment_read_instrument_date", "instrument_id", "signal_key", "start_date"),
    )

    segment_id: Mapped[int] = mapped_column(
        ForeignKey("market_data_signal_segments.id", ondelete="CASCADE"), primary_key=True,
    )
    series_id: Mapped[int] = mapped_column(ForeignKey("market_data_series.id", ondelete="CASCADE"))
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"))
    signal_key: Mapped[str] = mapped_column(String(64))
    parameter_hash: Mapped[str] = mapped_column(String(40))
    market: Mapped[str] = mapped_column(String(8), default="")
    currency: Mapped[str] = mapped_column(String(8), default="")
    symbol: Mapped[str] = mapped_column(String(32))
    instrument_name: Mapped[str] = mapped_column(String(128), default="")
    signal: Mapped[int] = mapped_column(Integer)
    signal_status: Mapped[int] = mapped_column(Integer)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    holding_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    direction_return: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_win: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    start_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_gain: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_drawdown: Mapped[float | None] = mapped_column(Float, nullable=True)
    data_version: Mapped[int] = mapped_column(BIGINT, default=0)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SignalSegmentPoolMembership(Base):
    __tablename__ = "signal_segment_pool_memberships"
    __table_args__ = (
        UniqueConstraint("pool_key", "segment_id", name="uq_signal_segment_pool_membership"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    segment_id: Mapped[int] = mapped_column(
        ForeignKey("signal_segment_read_models.segment_id", ondelete="CASCADE"), index=True,
    )
    pool_key: Mapped[str] = mapped_column(String(64), index=True)


class SignalSegmentDailyPnl(Base):
    """单信号段逐日收益增量；API 聚合后只返回最终时间桶。"""

    __tablename__ = "signal_segment_daily_pnl"
    __table_args__ = (
        UniqueConstraint("segment_id", "trade_date", name="uq_signal_segment_daily_pnl"),
        Index("ix_signal_segment_daily_pnl_date", "trade_date"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    segment_id: Mapped[int] = mapped_column(
        ForeignKey("signal_segment_read_models.segment_id", ondelete="CASCADE"), index=True,
    )
    trade_date: Mapped[date] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(8), default="")
    pnl_delta: Mapped[float] = mapped_column(Float, default=0.0)
    return_delta: Mapped[float] = mapped_column(Float, default=0.0)
    entry_count: Mapped[int] = mapped_column(Integer, default=0)
    exit_count: Mapped[int] = mapped_column(Integer, default=0)
    buy_count: Mapped[int] = mapped_column(Integer, default=0)
    sell_count: Mapped[int] = mapped_column(Integer, default=0)
    sample_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    data_version: Mapped[int] = mapped_column(BIGINT, default=0)


class SignalReadModelVersion(Base):
    __tablename__ = "signal_read_model_versions"

    version: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    source_run_id: Mapped[int | None] = mapped_column(BIGINT, nullable=True)
    first_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="")


class SignalDataVersion(Base):
    """Signals 事实数据版本触发器维护的事务分片计数。"""

    __tablename__ = "signal_data_versions"

    shard: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    revision: Mapped[int] = mapped_column(BIGINT, default=0, server_default="0")


class MacroDataSeries(Base):
    """宏观数据序列定义。"""

    __tablename__ = "macro_data_series"
    __table_args__ = (
        UniqueConstraint("series_key", name="uq_macro_data_series_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_key: Mapped[str] = mapped_column(String(64), index=True)
    series_name: Mapped[str] = mapped_column(String(128))
    region: Mapped[str] = mapped_column(String(32), default="")
    category: Mapped[str] = mapped_column(String(32), default="")
    unit: Mapped[str] = mapped_column(String(32), default="")
    frequency: Mapped[str] = mapped_column(String(16), default="daily")
    source_key: Mapped[str] = mapped_column(String(32), default="")
    source_symbol: Mapped[str] = mapped_column(String(64), default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    last_data_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), nullable=True)
    last_ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    points: Mapped[list["MacroDataPoint"]] = relationship(back_populates="series", cascade="all, delete-orphan")


class MacroDataPoint(Base):
    """宏观日频点位事实表。"""

    __tablename__ = "macro_data_points"
    __table_args__ = (
        UniqueConstraint("series_id", "data_date", name="uq_macro_data_points_series_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(ForeignKey("macro_data_series.id", ondelete="CASCADE"), index=True)
    data_date: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    value: Mapped[float] = mapped_column(Float)
    payload_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    series: Mapped[MacroDataSeries] = relationship(back_populates="points")


class MacroDataIngestionRun(Base):
    """宏观数据同步运行记录。"""

    __tablename__ = "macro_data_ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int | None] = mapped_column(ForeignKey("macro_data_series.id", ondelete="SET NULL"), nullable=True, index=True)
    series_key: Mapped[str] = mapped_column(String(64), index=True)
    source_key: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[str] = mapped_column(String(16), default="running", index=True)
    rows_inserted: Mapped[int] = mapped_column(Integer, default=0)
    rows_updated: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)

    series: Mapped[MacroDataSeries | None] = relationship()


class BacktestJob(Base):
    __tablename__ = "backtest_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(32), default="backtest")
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    request_payload_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    progress_pct: Mapped[float] = mapped_column(Float, default=0.0)
    runtime_details_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str] = mapped_column(Text, default="")
    # 父进程领取任务时写入 lease_owner + lease_expires_at；超时由父进程回收。
    lease_owner: Mapped[str] = mapped_column(String(64), default="", index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    reports: Mapped[list["BacktestReport"]] = relationship(back_populates="job")
    # 实验运行与回测任务是一对一外键回写关系；这里显式声明双向关系，
    # 避免 SQLAlchemy 把它误判成两条彼此独立、同时写同一外键的路径，
    # 从而在 configure_mappers() 阶段抛出 overlaps/冲突告警。
    experiment_runs: Mapped[list["StrategyExperimentRun"]] = relationship(back_populates="backtest_job")


class StrategyParameterTemplate(Base):
    __tablename__ = "strategy_parameter_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    template_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    template_name: Mapped[str] = mapped_column(String(128))
    strategy_kind: Mapped[str] = mapped_column(String(64), index=True)
    interval: Mapped[str] = mapped_column(String(16), index=True)
    execution_profile: Mapped[str] = mapped_column(String(32), default="realistic")
    validation_start: Mapped[str] = mapped_column(String(32), default="")
    validation_end: Mapped[str] = mapped_column(String(32), default="")
    lookback_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    jobs: Mapped[int] = mapped_column(Integer, default=1)
    execution_overrides_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    parameter_space_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    description: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class StrategyExperiment(Base):
    __tablename__ = "strategy_experiments"
    __table_args__ = (
        UniqueConstraint("experiment_key", name="uq_strategy_experiments_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_key: Mapped[str] = mapped_column(String(64), index=True)
    experiment_name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    requested_by: Mapped[str] = mapped_column(String(64), default="api")
    experiment_kind: Mapped[str] = mapped_column(String(32), default="ad_hoc", index=True)
    symbol_pool_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    is_library_visible: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    tags_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    config_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    summary_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    runs: Mapped[list["StrategyExperimentRun"]] = relationship(back_populates="experiment", cascade="all, delete-orphan")


class StrategyExperimentRun(Base):
    __tablename__ = "strategy_experiment_runs"
    __table_args__ = (
        UniqueConstraint("experiment_id", "run_order", name="uq_strategy_experiment_runs_order"),
        UniqueConstraint("backtest_job_id", name="uq_strategy_experiment_runs_job"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[int] = mapped_column(ForeignKey("strategy_experiments.id", ondelete="CASCADE"), index=True)
    run_order: Mapped[int] = mapped_column(Integer)
    run_label: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    interval: Mapped[str] = mapped_column(String(16), index=True)
    strategy_kind: Mapped[str] = mapped_column(String(64), index=True)
    backtest_job_id: Mapped[int | None] = mapped_column(ForeignKey("backtest_jobs.id", ondelete="SET NULL"), nullable=True, index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("backtest_reports.id", ondelete="SET NULL"), nullable=True, index=True)
    request_payload_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    result_summary_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

    experiment: Mapped[StrategyExperiment] = relationship(back_populates="runs")
    # 实验运行会在回测完成后回写 backtest_job_id / report_id，两侧都需要
    # 通过 back_populates 绑定成同一条 ORM 关系，避免 mapper 配置告警。
    backtest_job: Mapped[BacktestJob | None] = relationship(back_populates="experiment_runs")
    report: Mapped["BacktestReport | None"] = relationship(back_populates="experiment_runs")


class BacktestReport(Base):
    __tablename__ = "backtest_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("backtest_jobs.id", ondelete="CASCADE"), index=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.id", ondelete="CASCADE"), index=True)
    interval: Mapped[str] = mapped_column(String(16), index=True)
    strategy_kind: Mapped[str] = mapped_column(String(64), index=True)
    backtest_mode: Mapped[str] = mapped_column(String(16), default="strategy", index=True)
    signal_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    signal_parameter_hash: Mapped[str] = mapped_column(String(40), default="", index=True)
    is_library_visible: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    report_name: Mapped[str] = mapped_column(String(128))
    dataset_start: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    dataset_end: Mapped[datetime] = mapped_column(DateTime(timezone=False))
    validation_start: Mapped[str] = mapped_column(String(32), default="")
    validation_end: Mapped[str] = mapped_column(String(32), default="")
    summary_metrics_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    parameters_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    artifacts_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    job: Mapped[BacktestJob] = relationship(back_populates="reports")
    instrument: Mapped[Instrument] = relationship()
    equity_curves: Mapped[list["BacktestEquityCurve"]] = relationship(back_populates="report", cascade="all, delete-orphan")
    trades: Mapped[list["BacktestTrade"]] = relationship(back_populates="report", cascade="all, delete-orphan")
    events: Mapped[list["BacktestEvent"]] = relationship(back_populates="report", cascade="all, delete-orphan")
    # 单份报告可能被实验运行引用；显式双向绑定后，实验结果回写 report_id
    # 时不会再触发“同一列存在冲突写路径”的 SAWarning。
    experiment_runs: Mapped[list["StrategyExperimentRun"]] = relationship(back_populates="report")


class BacktestEquityCurve(Base):
    __tablename__ = "backtest_equity_curves"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True)
    curve_time: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    equity: Mapped[float] = mapped_column(Float)
    drawdown_pct: Mapped[float] = mapped_column(Float)
    return_pct: Mapped[float] = mapped_column(Float)

    report: Mapped[BacktestReport] = relationship(back_populates="equity_curves")


class BacktestTrade(Base):
    __tablename__ = "backtest_trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True)
    trade_time: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    side: Mapped[str] = mapped_column(String(16))
    price: Mapped[float] = mapped_column(Float)
    quantity: Mapped[int] = mapped_column(Integer)
    amount: Mapped[float] = mapped_column(Float)
    fee: Mapped[float] = mapped_column(Float, default=0.0)
    slippage_cost: Mapped[float] = mapped_column(Float, default=0.0)
    trade_type: Mapped[str] = mapped_column(String(32), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    # 逐笔盈亏与累计指标：用于前端交易明细表展示每笔交易后的总体盈亏状态
    pnl: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    cumulative_pnl: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)
    cumulative_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True, default=None)

    report: Mapped[BacktestReport] = relationship(back_populates="trades")


class BacktestEvent(Base):
    __tablename__ = "backtest_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=False), index=True)
    event_type: Mapped[str] = mapped_column(String(32))
    price: Mapped[float] = mapped_column(Float, default=0.0)
    payload_json: Mapped[dict[str, object]] = mapped_column(JSONB)

    report: Mapped[BacktestReport] = relationship(back_populates="events")


# ---------------------------------------------------------------------------
# 用户级资料与分享
# ---------------------------------------------------------------------------
# 这一段集中存放报告导出、分享、收藏、备注与模板版本五张表。所有表都带
# `principal_key` 列（隐式字符串常量，详见 ``db/principal.py``），便于未来接
# 入真实身份体系；当前单租户默认值为 ``default``，由
# YAML ``principal_key`` 覆盖。所有外键默认 ``ON DELETE
# CASCADE``，避免报告 / 模板被删除时残留孤儿记录。


class ReportArtifactExport(Base):
    """记录单份报告的导出产物（PDF / CSV）。

    - ``payload_path`` 指向 ``outputs/exports/<report_id>/<format>-<ts>.<ext>``，
      实际文件落盘由服务层负责；本表只保存可追溯的元数据。
    - ``status`` 跟随 ``render_<format>`` 的执行状态，失败时记
      ``error_message`` 以便排查；本表不存二进制大对象。
    """

    __tablename__ = "report_artifacts_export"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True
    )
    principal_key: Mapped[str] = mapped_column(String(64), default="default", index=True)
    format: Mapped[str] = mapped_column(String(16))
    payload_path: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), default="completed")
    error_message: Mapped[str] = mapped_column(Text, default="")
    requested_by: Mapped[str] = mapped_column(String(64), default="default")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    report: Mapped[BacktestReport] = relationship()


class ReportShare(Base):
    """报告分享链接。

    - ``share_token`` 唯一，由 ``secrets.token_urlsafe(24)`` 生成；
    - ``expires_at`` 默认 7 天；``revoked_at`` 非空表示已撤销。
    - 公开 ``GET /api/share/<token>`` 只读返回精简版报告。
    """

    __tablename__ = "report_shares"
    __table_args__ = (
        UniqueConstraint("principal_key", "share_token", name="uq_report_shares_principal_token"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True
    )
    principal_key: Mapped[str] = mapped_column(String(64), default="default", index=True)
    share_token: Mapped[str] = mapped_column(String(64), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    report: Mapped[BacktestReport] = relationship()


class ReportFavorite(Base):
    """用户级收藏。

    - ``(principal_key, report_id)`` 唯一约束避免重复收藏；
    - 服务层用 ``INSERT ... ON CONFLICT DO NOTHING`` 实现幂等。
    """

    __tablename__ = "report_favorites"
    __table_args__ = (
        UniqueConstraint("principal_key", "report_id", name="uq_report_favorites_principal_report"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    principal_key: Mapped[str] = mapped_column(String(64), default="default", index=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    report: Mapped[BacktestReport] = relationship()


class ReportNote(Base):
    """用户级备注。

    - 每个 principal 对每份报告只保留一条备注，``(principal_key, report_id)``
      唯一；保存即 ``UPSERT``，更新 ``updated_at``。
    - ``body`` 留空等价于删除备注，便于前端"清空并保存"语义。
    """

    __tablename__ = "report_notes"
    __table_args__ = (
        UniqueConstraint("principal_key", "report_id", name="uq_report_notes_principal_report"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    principal_key: Mapped[str] = mapped_column(String(64), default="default", index=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("backtest_reports.id", ondelete="CASCADE"), index=True
    )
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

    report: Mapped[BacktestReport] = relationship()


class TemplateRevision(Base):
    """策略参数模板的版本快照。

    - ``snapshot_json`` 保存模板当前完整字段；版本号 ``version`` 由服务层
      按 ``(template_id, MAX(version)+1)`` 自增；
    - ``change_summary`` 由调用方填入，默认 ``"manual update"``。
    """

    __tablename__ = "template_revisions"
    __table_args__ = (
        UniqueConstraint(
            "template_id", "version", name="uq_template_revisions_template_version"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    template_id: Mapped[int] = mapped_column(
        ForeignKey("strategy_parameter_templates.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    snapshot_json: Mapped[dict[str, object]] = mapped_column(JSONB)
    change_summary: Mapped[str] = mapped_column(String(255), default="manual update")
    created_by: Mapped[str] = mapped_column(String(64), default="default")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    template: Mapped["StrategyParameterTemplate"] = relationship()


class MarketUniverseSnapshot(Base):
    """按市场缓存的合约发现快照。

    为"按市场同步"提供 nasdaq_100 之外的真实市场全集：service 层
    按 refreshed_at 判断是否 stale（默认 7d），refresh 走 truncate + bulk_insert
    全量替换。
    """

    __tablename__ = "market_data_market_universe"
    __table_args__ = (
        UniqueConstraint("market_code", "symbol", name="uq_market_data_market_universe_market_symbol"),
    )

    id: Mapped[int] = mapped_column(BIGINT, primary_key=True, autoincrement=True)
    market_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(256), default="")
    exchange: Mapped[str] = mapped_column(String(32), default="")
    quote_type: Mapped[str] = mapped_column(String(32), default="EQUITY")
    listing_status: Mapped[str] = mapped_column(String(16), default="active", server_default="active")
    rank: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(32), default="screener")
    refreshed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class SignalSegmentFilterPreset(Base):
    """信号预览筛选方案。

    把 ``POST /api/signals/segments/search`` 的查询条件（时间窗口、信号、市场、
    合约池、闭合状态、方向、排序等）打包成一条命名方案，方便前端做"快速切换"。

    - ``name`` 全局唯一；同名保存即覆盖。
    - ``payload_json`` 是 query 参数的一对一映射，可直接回灌到前端 state。
    - ``scope`` 字段保留扩展位（未来可接入 user / team 维度），当前只支持 ``global``。
    """

    __tablename__ = "signal_segment_filter_presets"
    __table_args__ = (UniqueConstraint("name", name="uq_signal_segment_filter_presets_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), index=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="global", server_default="global", index=True)
    payload_json: Mapped[dict[str, object]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
