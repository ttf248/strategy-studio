"""Index the latest ingestion job lookup by provider.

Revision ID: 20261028_0002
Revises: 20261028_0001
"""

from alembic import op


revision = "20261028_0002"
down_revision = "20261028_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_data_ingestion_jobs_provider_requested_id",
        "data_ingestion_jobs",
        ["provider_id", "requested_at", "id"],
    )
    op.drop_index("ix_data_ingestion_jobs_provider_id", table_name="data_ingestion_jobs")


def downgrade() -> None:
    op.create_index("ix_data_ingestion_jobs_provider_id", "data_ingestion_jobs", ["provider_id"])
    op.drop_index(
        "ix_data_ingestion_jobs_provider_requested_id",
        table_name="data_ingestion_jobs",
    )
