"""股票池定投持久化任务。"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261028_0004"
down_revision = "20261028_0003"
branch_labels = None
depends_on = None


def upgrade():
    json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
    op.create_table("dca_pool_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("pool_key", sa.String(128), nullable=False),
        sa.Column("pool_name", sa.String(256), nullable=False),
        sa.Column("parameters", json_type, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
        sa.Column("owner", sa.String(36)),
        sa.Column("lease_until", sa.Float(), nullable=False))
    op.create_index("ix_dca_pool_jobs_queue", "dca_pool_jobs", ["status", "created_at"])
    op.create_table("dca_pool_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("job_id", sa.String(36), sa.ForeignKey("dca_pool_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("symbol", sa.String(80), nullable=False),
        sa.Column("name", sa.String(256), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(1000)),
        sa.Column("result", json_type), sa.Column("snapshot", json_type),
        sa.UniqueConstraint("job_id", "symbol", name="uq_dca_pool_item_symbol"))
    op.create_index("ix_dca_pool_items_job_id", "dca_pool_items", ["job_id"])


def downgrade():
    op.drop_table("dca_pool_items")
    op.drop_table("dca_pool_jobs")
