"""股票池定投任务及逐标的快照。"""
from sqlalchemy import Column, String, Integer, Float, JSON, ForeignKey, UniqueConstraint, Index
from sqlalchemy.dialects.postgresql import JSONB
from strategy_studio.persistence.engine import Base

Json = JSON().with_variant(JSONB(), "postgresql")


class DcaPoolJob(Base):
    __tablename__ = "dca_pool_jobs"
    id = Column(String(36), primary_key=True)
    mode = Column(String(16), nullable=False)
    pool_key = Column(String(128), nullable=False)
    pool_name = Column(String(256), nullable=False)
    parameters = Column(Json, nullable=False)
    status = Column(String(24), nullable=False, default="queued")
    created_at = Column(Float, nullable=False)
    updated_at = Column(Float, nullable=False)
    owner = Column(String(36), nullable=True)
    lease_until = Column(Float, nullable=False, default=0)
    __table_args__ = (Index("ix_dca_pool_jobs_queue", "status", "created_at"),)


class DcaPoolItem(Base):
    __tablename__ = "dca_pool_items"
    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(36), ForeignKey("dca_pool_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    symbol = Column(String(80), nullable=False)
    name = Column(String(256), nullable=False)
    status = Column(String(24), nullable=False, default="pending")
    progress = Column(Float, nullable=False, default=0)
    reason = Column(String(1000), nullable=True)
    result = Column(Json, nullable=True)
    snapshot = Column(Json, nullable=True)
    __table_args__ = (UniqueConstraint("job_id", "symbol", name="uq_dca_pool_item_symbol"),)
