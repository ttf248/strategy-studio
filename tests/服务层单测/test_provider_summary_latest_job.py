from datetime import UTC, datetime

from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

from strategy_studio.persistence.engine import Base
from strategy_studio.persistence.models import DataIngestionJob, DataProvider
from strategy_studio.persistence.repositories.market_data import _latest_provider_ingestion_job_id


def test_provider_summary_uses_latest_job_by_requested_time_then_id():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            providers = [
                DataProvider(provider_key="alpha", provider_name="Alpha", provider_type="market_data"),
                DataProvider(provider_key="beta", provider_name="Beta", provider_type="market_data"),
                DataProvider(provider_key="empty", provider_name="Empty", provider_type="market_data"),
                DataProvider(provider_key="workflow", provider_name="Workflow", provider_type="workflow"),
            ]
            session.add_all(providers)
            session.flush()
            requested_at = datetime(2026, 10, 20, tzinfo=UTC)
            earlier = datetime(2026, 10, 19, tzinfo=UTC)
            jobs = [
                DataIngestionJob(
                    id=100, provider_id=providers[0].id, job_type="sync", status="failed",
                    requested_at=requested_at, completed_at=requested_at,
                ),
                # A larger ID with an older timestamp must not win over the latest request.
                DataIngestionJob(
                    id=110, provider_id=providers[0].id, job_type="sync", status="succeeded",
                    requested_at=earlier, completed_at=earlier,
                ),
                # Equal request timestamps use the larger ID as the deterministic tie break.
                DataIngestionJob(
                    id=101, provider_id=providers[0].id, job_type="sync", status="running",
                    requested_at=requested_at, completed_at=None,
                ),
                DataIngestionJob(
                    id=120, provider_id=providers[1].id, job_type="sync", status="queued",
                    requested_at=earlier, completed_at=None,
                ),
                DataIngestionJob(
                    id=130, provider_id=None, job_type="sync", status="succeeded",
                    requested_at=requested_at, completed_at=requested_at,
                ),
            ]
            session.add_all(jobs)
            session.flush()

            statement = (
                select(DataProvider.provider_key, DataIngestionJob.id, DataIngestionJob.status)
                .select_from(DataProvider)
                .outerjoin(
                    DataIngestionJob,
                    DataIngestionJob.id == _latest_provider_ingestion_job_id(),
                )
                .where(DataProvider.provider_type != "workflow")
                .order_by(DataProvider.provider_key)
            )
            statements: list[str] = []

            def record_sql(_connection, _cursor, statement, *_args):
                statements.append(statement)

            event.listen(engine, "after_cursor_execute", record_sql)
            try:
                summaries = session.execute(statement).all()
            finally:
                event.remove(engine, "after_cursor_execute", record_sql)

            assert [tuple(row) for row in summaries] == [
                ("alpha", 101, "running"),
                ("beta", 120, "queued"),
                ("empty", None, None),
            ]
            assert len(statements) == 1
            assert "ROW_NUMBER" not in statements[0].upper()
            assert "LIMIT" in statements[0].upper()
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()
