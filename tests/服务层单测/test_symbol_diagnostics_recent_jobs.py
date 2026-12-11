from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select

from strategy_studio.persistence.models import (
    DataIngestionJob,
    DataIngestionJobItem,
    DataProvider,
    Instrument,
)
from strategy_studio.persistence.repositories.market_data import (
    _format_timestamp,
    _list_recent_ingestion_jobs_for_symbol,
)
from tests.服务层单测.test_recent_signal_segments import _make_sqlite_session_factory


def _seed_recent_jobs(session) -> None:
    provider = DataProvider(provider_key="yahoo", provider_name="Yahoo")
    instrument = Instrument(symbol="SPY", exchange="US", name="SPDR S&P 500 ETF", asset_type="etf")
    session.add_all([provider, instrument])
    session.flush()

    now = datetime(2026, 10, 1, tzinfo=UTC)
    jobs_by_rank: dict[int, DataIngestionJob] = {}
    for rank in reversed(range(110)):
        target_scope: dict[str, object] = {}
        summary: dict[str, object] = {}
        if rank == 2:
            target_scope = {"symbol": "spy"}
        elif rank == 4:
            target_scope = {"target_symbols": ["spy"]}
        elif rank == 3:
            summary = {"requested_symbol": "spy"}
        job = DataIngestionJob(
            provider_id=provider.id,
            job_type=f"job-{rank}",
            status="completed",
            requested_at=now - timedelta(minutes=rank),
            target_scope_json=target_scope,
            summary_json=summary,
            targets_total=rank,
            targets_completed=rank,
            rows_inserted=rank * 10,
            rows_updated=rank * 20,
            error_count=rank % 3,
            error_message=f"error-{rank}",
            requested_via="api",
            workflow_type="single",
        )
        session.add(job)
        session.flush()
        jobs_by_rank[rank] = job

    for rank, source_symbol, instrument_id in [
        (0, "SPY", None),
        (1, "OTHER", instrument.id),
        (49, "SPY", None),
        (50, "SPY", None),
        (99, "SPY", None),
        (100, "SPY", None),
    ]:
        session.add(
            DataIngestionJobItem(
                job_id=jobs_by_rank[rank].id,
                item_key=f"item-{rank}",
                source_symbol=source_symbol,
                instrument_id=instrument_id,
                status="completed",
            )
        )
    session.commit()


def _reference_recent_jobs_for_symbol(session, *, symbol: str, limit: int) -> list[dict[str, object]]:
    """Pre-optimization two-query implementation, kept as a result oracle."""
    normalized_symbol = symbol.strip().upper()
    matched_item_job_ids = {
        int(row.job_id)
        for row in session.execute(
            select(DataIngestionJobItem.job_id)
            .outerjoin(Instrument, Instrument.id == DataIngestionJobItem.instrument_id)
            .where(
                (DataIngestionJobItem.source_symbol == normalized_symbol)
                | (Instrument.symbol == normalized_symbol)
            )
            .distinct()
        ).all()
    }
    rows = session.execute(
        select(DataIngestionJob, DataProvider.provider_key, DataProvider.provider_name)
        .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
        .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        .limit(max(limit * 10, 50))
    )
    jobs: list[dict[str, object]] = []
    for job, provider_key, provider_name in rows:
        target_scope = dict(job.target_scope_json or {})
        summary_json = dict(getattr(job, "summary_json", {}) or {})
        target_symbol = str(target_scope.get("symbol") or summary_json.get("requested_symbol") or "").strip().upper()
        target_symbols = [str(item).strip().upper() for item in target_scope.get("target_symbols", []) if str(item).strip()]
        if job.id not in matched_item_job_ids and target_symbol != normalized_symbol and normalized_symbol not in target_symbols:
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


@pytest.mark.parametrize("limit", [-1, 0, 1, 3, 10])
def test_recent_jobs_match_previous_result_and_window_semantics(limit: int) -> None:
    factory = _make_sqlite_session_factory()
    with factory() as session:
        _seed_recent_jobs(session)

        expected = _reference_recent_jobs_for_symbol(session, symbol=" spy ", limit=limit)
        actual = _list_recent_ingestion_jobs_for_symbol(session, symbol=" spy ", limit=limit)

    assert actual == expected
    expected_ranks = {
        -1: [0],
        0: [0],
        1: [0],
        3: [0, 1, 2],
        10: [0, 1, 2, 3, 4, 49, 50, 99],
    }[limit]
    assert [row["job_type"] for row in actual] == [f"job-{rank}" for rank in expected_ranks]


def test_recent_jobs_use_one_sql_statement() -> None:
    factory = _make_sqlite_session_factory()
    engine = factory.kw["bind"]
    with factory() as session:
        _seed_recent_jobs(session)
        statements: list[str] = []

        def count_statement(_connection, _cursor, statement, _parameters, _context, _executemany) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", count_statement)
        try:
            result = _list_recent_ingestion_jobs_for_symbol(session, symbol="SPY", limit=10)
        finally:
            event.remove(engine, "before_cursor_execute", count_statement)

    assert len(result) == 8
    assert len(statements) == 1
