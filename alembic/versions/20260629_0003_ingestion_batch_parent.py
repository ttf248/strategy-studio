"""Add parent relation for per-symbol ingestion jobs.

Revision ID: 20260629_0003
Revises: 20260629_0002
"""

from alembic import op
import sqlalchemy as sa

revision = "20260629_0003"
down_revision = "20260629_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("data_ingestion_jobs", sa.Column("parent_job_id", sa.Integer(), nullable=True))
    op.create_index("ix_data_ingestion_jobs_parent_job_id", "data_ingestion_jobs", ["parent_job_id"])
    op.create_foreign_key(
        "fk_data_ingestion_jobs_parent_job_id", "data_ingestion_jobs", "data_ingestion_jobs",
        ["parent_job_id"], ["id"], ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_data_ingestion_jobs_parent_job_id", "data_ingestion_jobs", type_="foreignkey")
    op.drop_index("ix_data_ingestion_jobs_parent_job_id", table_name="data_ingestion_jobs")
    op.drop_column("data_ingestion_jobs", "parent_job_id")
