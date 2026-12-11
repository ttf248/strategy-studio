"""任务列表报告投影：完整响应、队列顺序与批量删除使用真实 ORM 验证。"""
from datetime import datetime
from unittest.mock import patch

import pytest
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import selectinload

from strategy_studio.domains.backtests import service
from strategy_studio.persistence.models import BacktestJob, BacktestReport
from strategy_studio.persistence.repositories.backtests import get_backtest_job, list_backtest_jobs
from tools.measure_backtest_job_reads import job_read_database


@pytest.mark.parametrize("count", [0, 6, 120])
@pytest.mark.parametrize("limit", [0, 1, 100, None])
def test_job_list_matches_full_report_loading_without_report_json(count, limit):
    with job_read_database(count, 128) as (factory, engine), patch("strategy_studio.domains.backtests.job_runtime._utc_now", return_value=datetime(2026, 1, 2)):
        with factory() as session:
            statement = select(BacktestJob).options(selectinload(BacktestJob.reports)).order_by(BacktestJob.submitted_at.desc())
            if limit is not None:
                statement = statement.limit(limit)
            expected = [service.serialize_backtest_job(job, session) for job in session.scalars(statement)]
        statements = []
        def on_sql(_conn, _cursor, statement, *_args):
            statements.append(statement)
        event.listen(engine, "after_cursor_execute", on_sql)
        try:
            with patch.object(service, "managed_session", factory):
                actual = service.fetch_jobs(limit=limit)
            assert actual == expected
            assert len(statements) == 1 + bool(actual) + any(row["status"] == "queued" for row in actual)
            report_sql = [sql for sql in statements if "FROM backtest_reports" in sql]
            assert all(not any(field in sql for field in ("summary_metrics_json", "parameters_json", "artifacts_json")) for sql in report_sql)
            # 报告可见性和模式不参与任务的报告集合筛选；隐藏报告也必须保留。
            if count and limit is None:
                assert any(report["backtest_mode"] == "signal" for job in actual for report in job["reports"])
                assert any(not job["reports"] for job in actual)
                queued = [job for job in actual if job["status"] == "queued"]
                assert [job["runtime_details"]["queue_position"] for job in queued] == list(range(len(queued), 0, -1))
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)


def test_single_job_detail_still_loads_report_json():
    with job_read_database(1, 128) as (factory, _), factory() as session:
        report = get_backtest_job(session, 1).reports[0]
        assert not {"summary_metrics_json", "parameters_json", "artifacts_json"}.intersection(inspect(report).unloaded)
        assert report.artifacts_json == {"unused": "a" * 128}


def test_loaded_reports_can_be_read_after_session_closes():
    with job_read_database(3, 128) as (factory, _):
        with factory() as session:
            jobs = list_backtest_jobs(session, limit=None)
        assert [report.id for job in jobs for report in job.reports]
        assert all(report.interval and report.strategy_kind for job in jobs for report in job.reports)


@pytest.mark.parametrize("force", [False, True])
def test_bulk_delete_preserves_active_policy_and_report_counts(force):
    with job_read_database(6, 128, all_tables=True) as (factory, _):
        with patch.object(service, "managed_session", factory), patch.object(service, "invalidate_summary_cache"):
            result = service.delete_backtest_jobs([], delete_all=True, force=force)
        assert result["requested_count"] == 6
        assert result["deleted_count"] == (6 if force else 3)
        assert result["deleted_report_count"] == (9 if force else 6)
        assert result["status"] == ("deleted" if force else "partial")
        assert sum(row["forced"] for row in result["results"]) == (3 if force else 0)
        with factory() as session:
            remaining = list(session.scalars(select(BacktestJob)))
            assert {job.status for job in remaining} == (set() if force else {"running", "cancel_requested", "queued"})
            assert len(list(session.scalars(select(BacktestReport)))) == (0 if force else 3)
