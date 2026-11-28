"""批量队列位置与原逐任务计数一致，包含列表外任务、同时间及迟到状态变化。"""
from copy import deepcopy
from datetime import datetime
from math import ceil
from unittest.mock import patch

import pytest
from sqlalchemy import delete, event, update

from strategy_studio.domains.backtests import service
from strategy_studio.persistence.models import BacktestJob
from strategy_studio.persistence.repositories.backtests import list_backtest_jobs
from tools.measure_backtest_job_reads import job_read_database
from tools.measure_workbench_templates import isolated_workbench


@pytest.mark.parametrize("count", [0, 1, 20, 1000])
@pytest.mark.parametrize("limit", [1, 100, None])
def test_batch_reads_preserve_global_queue_positions_with_bounded_queries(count, limit):
    with job_read_database(count, 0, all_queued=True) as (factory, engine):
        with factory() as session:
            expected = [service.serialize_backtest_job(job, session) for job in list_backtest_jobs(session, limit=limit)]
        queries = []
        def on_sql(_conn, _cursor, sql, *_args):
            queries.append(sql)
        event.listen(engine, "after_cursor_execute", on_sql)
        try:
            with patch.object(service, "managed_session", factory):
                actual = service.fetch_jobs(limit=limit)
            assert actual == expected
            assert len(queries) == 1 + ceil(len(actual) / 500) + bool(actual)
            queue_sql = [sql for sql in queries if "FROM backtest_jobs" in sql and "reports" not in sql and "status =" in sql]
            assert len(queue_sql) == bool(actual)
            assert all(not any(field in sql for field in ("request_payload_json", "runtime_details_json")) for sql in queue_sql)
            if len(actual) == 1:
                assert "count(" in queue_sql[0].lower(), "单个目标应聚合计数，不应把队列前缀传回应用"
            if count == 1000 and limit == 100:
                assert min(job["runtime_details"]["queue_position"] for job in actual) == 901
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)


@pytest.mark.parametrize("change", ["claimed", "deleted", "rescheduled", "enqueued", "drained"])
def test_batch_positions_use_loaded_target_keys_and_current_queue(change):
    with job_read_database(8, 0, all_queued=True) as (factory, engine), factory() as session:
        jobs = list_backtest_jobs(session, limit=3)
        original_details = [deepcopy(job.runtime_details_json) for job in jobs]
        with factory() as writer:
            if change == "claimed":
                writer.execute(update(BacktestJob).where(BacktestJob.id.in_([1, jobs[0].id])).values(status="running"))
            elif change == "deleted":
                writer.execute(delete(BacktestJob).where(BacktestJob.id.in_([1, jobs[0].id])))
            elif change == "rescheduled":
                writer.execute(update(BacktestJob).where(BacktestJob.id == jobs[0].id).values(submitted_at=datetime(2025, 1, 1)))
            elif change == "drained":
                writer.execute(update(BacktestJob).values(status="running"))
            else:
                writer.add_all([
                    BacktestJob(status="queued", submitted_at=datetime(year, 1, 1), request_payload_json={}, runtime_details_json={})
                    for year in (2025, 2027)
                ])
            writer.commit()
        expected = [service.serialize_backtest_job(job, session) for job in jobs]
        queries = []
        def on_sql(_conn, _cursor, sql, *_args):
            queries.append(sql)
        event.listen(engine, "after_cursor_execute", on_sql)
        try:
            assert service.serialize_backtest_jobs(jobs, session) == expected
            assert len(queries) == 1
            assert [job.runtime_details_json for job in jobs] == original_details
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)


def test_no_queued_targets_do_not_read_queue_or_replace_saved_details():
    with job_read_database(5, 0) as (factory, _), factory() as session, patch("strategy_studio.domains.backtests.job_runtime._utc_now", return_value=datetime(2026, 1, 2)):
        jobs = list_backtest_jobs(session, limit=None)
        for job in jobs:
            job.runtime_details_json = {**job.runtime_details_json, "queue_position": 987}
        session.flush()
        expected = [service.serialize_backtest_job(job, session) for job in jobs]
        with patch.object(session, "execute", side_effect=AssertionError("没有排队任务时不应查询")):
            assert service.serialize_backtest_jobs([], session) == []
            assert service.serialize_backtest_jobs(jobs, session) == expected
        assert all(job["runtime_details"]["queue_position"] == 987 for job in expected)


def test_queued_stage_defaults_and_queue_position_override_preserve_runtime_json():
    with job_read_database(4, 0, all_queued=True) as (factory, _), factory() as session:
        jobs = list_backtest_jobs(session, limit=None)
        for job in jobs:
            job.runtime_details_json = {"queue_position": 987, "stage_label": "自定义等待", "nested": {"value": 0}}
        session.flush()
        original = [deepcopy(job.runtime_details_json) for job in jobs]
        expected = [service.serialize_backtest_job(job, session) for job in jobs]
        actual = service.serialize_backtest_jobs(jobs, session)
        assert actual == expected
        assert sorted(job["runtime_details"]["queue_position"] for job in actual) == [1, 2, 3, 4]
        assert all(job["runtime_details"]["stage_label"] == "自定义等待" for job in actual)
        assert all(job["runtime_details"]["stage_key"] == "queued" for job in actual)
        assert [job.runtime_details_json for job in jobs] == original


@pytest.mark.parametrize("compact", [False, True])
def test_workbench_uses_batch_queue_read_and_preserves_complete_snapshot(compact):
    with job_read_database(20, 0, all_queued=True, all_tables=True) as (factory, engine), isolated_workbench(factory) as workbench:
        # 其他聚合固定；真实任务、关联报告、队列和模板查询仍通过数据库读取。
        with patch.object(workbench, "list_backtest_jobs", list_backtest_jobs):
            with patch.object(workbench, "serialize_backtest_jobs", side_effect=lambda jobs, session: [service.serialize_backtest_job(job, session) for job in jobs]):
                expected = workbench.fetch_workbench_snapshot(compact=compact)
            workbench._workbench_compact_snapshot_cache.invalidate()
            queries = []
            def on_sql(_conn, _cursor, sql, *_args):
                queries.append(sql)
            event.listen(engine, "after_cursor_execute", on_sql)
            try:
                assert workbench.fetch_workbench_snapshot(compact=compact) == expected
                assert len(queries) == 4
            finally:
                event.remove(engine, "after_cursor_execute", on_sql)
