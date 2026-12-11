"""Add ``(segment_id)`` index on ``signal_segment_pnl_rollups``.

``signal_segment_pnl_rollups`` currently only has a composite index on
``(bucket_kind, segment_id, bucket_date)`` plus the primary key on
``(bucket_kind, segment_id, bucket_date, currency)``.

When ``signal_segment_read_models`` is deleted, the FK CASCADE triggers a
per-row ``DELETE FROM signal_segment_pnl_rollups WHERE segment_id = X``
check.  Without a ``segment_id``-leading index the planner falls back to a
Seq Scan of the 3M+ row table, which made a single series rebuild take
30+ seconds even when no rollup rows referenced the deleted parent.

This migration adds ``ix_signal_segment_pnl_rollups_segment_id`` so the FK
cascade and the ``WHERE bucket_kind = ? AND segment_id = ANY(?)`` coverage
check used by the equity-curve fast path can both use an index-only scan.

The rebuild pipeline (``rebuild_signal_read_models_for_series``) explicitly
deletes child rows by segment_id while keeping triggers enabled.  This
index supports those deletes, cascade checks and equity-curve coverage
probes.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260717_0005"
down_revision = "20260717_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute(sa.text(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS "
            "ix_signal_segment_pnl_rollups_segment_id "
            "ON signal_segment_pnl_rollups USING btree (segment_id)"
        ))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute(sa.text(
            "DROP INDEX CONCURRENTLY IF EXISTS ix_signal_segment_pnl_rollups_segment_id"
        ))
