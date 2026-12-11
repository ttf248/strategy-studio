"""Maintain cheap transactionally consistent Signals data versions.

Revision ID: 20261028_0001
Revises: 20261023_0001
"""

from alembic import op


revision = "20261028_0001"
down_revision = "20261023_0001"
branch_labels = None
depends_on = None


_VERSIONED_TABLES = (
    "instruments",
    "data_providers",
    "market_data_series",
    "market_data_signal_segments",
    "symbol_pools",
    "symbol_pool_members",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE signal_data_versions (
            shard SMALLINT PRIMARY KEY CHECK (shard >= 0 AND shard < 64),
            revision BIGINT NOT NULL DEFAULT 0 CHECK (revision >= 0)
        )
        """
    )
    op.execute("INSERT INTO signal_data_versions (shard) SELECT generate_series(0, 63)::smallint")
    op.execute(
        """
        CREATE FUNCTION bump_signal_data_version() RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            UPDATE signal_data_versions
            SET revision = revision + 1
            WHERE shard = mod(txid_current(), 64)::smallint;
            RETURN NULL;
        END;
        $$
        """
    )
    for table in _VERSIONED_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER signal_data_version_{table}
            AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION bump_signal_data_version()
            """
        )


def downgrade() -> None:
    for table in _VERSIONED_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS signal_data_version_{table} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS bump_signal_data_version()")
    op.drop_table("signal_data_versions")
