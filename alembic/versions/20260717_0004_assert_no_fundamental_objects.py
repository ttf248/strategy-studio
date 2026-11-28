"""Assert that the retired fundamental data layer is absent."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260717_0004"
down_revision = "20260717_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    op.execute(sa.text("""
        DO $$
        DECLARE
            forbidden text[] := ARRAY[
                'instrument_profiles',
                'instrument_quote_metrics',
                'instrument_financial_statements'
            ];
            name text;
        BEGIN
            FOREACH name IN ARRAY forbidden LOOP
                IF to_regclass(name) IS NOT NULL THEN
                    RAISE EXCEPTION 'retired fundamental table still exists: %', name;
                END IF;
            END LOOP;
            IF EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_name = 'signal_segment_read_models'
                  AND column_name IN ('sector', 'market_cap', 'trailing_pe')
            ) THEN
                RAISE EXCEPTION 'retired fundamental columns still exist on signal_segment_read_models';
            END IF;
        END $$;
    """))


def downgrade() -> None:
    raise RuntimeError("基本面数据层已永久删除，不能自动回滚。")
