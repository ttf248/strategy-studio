from __future__ import annotations

import unittest

from strategy_studio.persistence.models import TaskRun, TaskRunItem
from strategy_studio.persistence.repositories.task_runs import (
    create_task_run,
    create_task_run_item,
    mark_task_run_item_submitted,
    recalculate_task_run_status,
    update_task_run_item_progress,
)


class _FakeSession:
    def __init__(self) -> None:
        self.added: list[object] = []
        self.flush_count = 0

    def add(self, value: object) -> None:
        self.added.append(value)

    def flush(self) -> None:
        self.flush_count += 1


class TaskRunRepositoryTests(unittest.TestCase):
    def test_create_task_run_records_config_snapshot(self) -> None:
        session = _FakeSession()

        run = create_task_run(
            session,  # type: ignore[arg-type]
            run_key="cli-20260629-001",
            source_path="config/cli-single-instrument-signal-backtest.example.yaml",
            source_hash="abc123",
            version=1,
            config_json={"tasks": []},
            runtime_config_json={"download_intervals": ["1d"]},
        )

        self.assertIsInstance(run, TaskRun)
        self.assertEqual(run.run_key, "cli-20260629-001")
        self.assertEqual(run.status, "queued")
        self.assertEqual(run.total_items, 0)
        self.assertIn(run, session.added)
        self.assertEqual(session.flush_count, 1)

    def test_create_task_run_item_defaults_to_queued(self) -> None:
        session = _FakeSession()
        run = TaskRun(run_key="cli-20260629-001")

        item = create_task_run_item(
            session,  # type: ignore[arg-type]
            run=run,
            item_order=1,
            kind="signal_backtest",
            name="回测信号",
            config_json={"symbol": "SPY"},
        )

        self.assertIsInstance(item, TaskRunItem)
        self.assertEqual(item.kind, "signal_backtest")
        self.assertEqual(item.status, "queued")
        self.assertEqual(item.progress_pct, 0.0)
        self.assertIn(item, session.added)

    def test_mark_submitted_links_worker_job(self) -> None:
        session = _FakeSession()
        item = TaskRunItem(status="queued", progress_pct=0.0)

        mark_task_run_item_submitted(
            session,  # type: ignore[arg-type]
            item,
            job_kind="backtest",
            job_id=42,
            stage_message="回测任务已提交。",
        )

        self.assertEqual(item.status, "running")
        self.assertEqual(item.job_kind, "backtest")
        self.assertEqual(item.job_id, 42)
        self.assertGreater(item.progress_pct, 0.0)

    def test_recalculate_task_run_status_marks_failure(self) -> None:
        session = _FakeSession()
        run = TaskRun(status="running", total_items=2)
        ok = TaskRunItem(status="succeeded")
        failed = TaskRunItem(status="failed", error_message="下载失败")

        recalculate_task_run_status(session, run, [ok, failed])  # type: ignore[arg-type]

        self.assertEqual(run.status, "failed")
        self.assertEqual(run.completed_items, 1)
        self.assertEqual(run.failed_items, 1)
        self.assertEqual(run.error_message, "下载失败")

    def test_update_item_progress_stores_export_result(self) -> None:
        session = _FakeSession()
        item = TaskRunItem(status="running", progress_pct=50.0)

        update_task_run_item_progress(
            session,  # type: ignore[arg-type]
            item,
            status="succeeded",
            progress_pct=100.0,
            stage_key="succeeded",
            stage_message="报告已导出。",
            result_json={"job_id": 7},
            report_id=3,
            export_path="outputs/cli-reports/html-1.html",
        )

        self.assertEqual(item.status, "succeeded")
        self.assertEqual(item.progress_pct, 100.0)
        self.assertEqual(item.report_id, 3)
        self.assertEqual(item.export_path, "outputs/cli-reports/html-1.html")
        self.assertEqual(item.result_json["job_id"], 7)
        self.assertIsNotNone(item.completed_at)


if __name__ == "__main__":
    unittest.main()
