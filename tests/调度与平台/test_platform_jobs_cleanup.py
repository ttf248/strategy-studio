"""ST-06 测试：平台清理 / 队列时序服务。

覆盖：
- ``cleanup_aged_jobs`` TTL 校正（<1 / >365）；
- ``fetch_queue_timeseries`` TTL 与桶大小校正；
- 桶内计数：queued / running / failed / completed。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.domains.platform_ops import jobs_cleanup, queue_metrics


class _CleanupSession:
    def __init__(self) -> None:
        self.executed: list[object] = []
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.rollback()

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass

    def flush(self) -> None:
        pass

    def execute(self, statement) -> SimpleNamespace:
        self.executed.append(statement)
        return SimpleNamespace(rowcount=2)

    def scalars(self, _statement):
        return SimpleNamespace(all=lambda: [])


class CleanupTests(unittest.TestCase):
    def test_normalize_days_floors_to_one(self) -> None:
        self.assertEqual(jobs_cleanup._normalize_days(0), 90)
        self.assertEqual(jobs_cleanup._normalize_days(-1), 90)
        self.assertEqual(jobs_cleanup._normalize_days(1), 1)

    def test_normalize_days_ceiling_to_365(self) -> None:
        self.assertEqual(jobs_cleanup._normalize_days(500), 365)

    def test_cleanup_returns_three_counts(self) -> None:
        session = _CleanupSession()
        with patch("strategy_studio.domains.platform_ops.jobs_cleanup.open_session", return_value=session):
            result = jobs_cleanup.cleanup_aged_jobs(older_than_days=30)
        self.assertEqual(result["older_than_days"], 30)
        self.assertEqual(result["deleted_backtest_jobs"], 2)
        self.assertEqual(result["deleted_ingestion_jobs"], 2)
        self.assertIn("cutoff_at", result)

    def test_cleanup_returns_summary_and_scope(self) -> None:
        """前端"清理过期任务"弹窗依赖 summary / scope 两段聚合字段，
        否则"回测终态/导入终态/导出文件"列会显示为 — 。"""

        session = _CleanupSession()
        with patch("strategy_studio.domains.platform_ops.jobs_cleanup.open_session", return_value=session):
            result = jobs_cleanup.cleanup_aged_jobs(older_than_days=45)

        summary = result.get("summary")
        self.assertIsInstance(summary, dict)
        # 两类任务各回 rowcount=2，导出记录 0，落盘文件 0；总数应是 2+2+0=4。
        self.assertEqual(summary["deleted_jobs"], 4)
        self.assertEqual(summary["deleted_records"], 4)
        self.assertEqual(summary["deleted_files"], 0)
        # total_deleted 等于 deleted_records，确保不与已被 export_records 计入的落盘文件重复计数。
        self.assertEqual(summary["total_deleted"], summary["deleted_records"])

        scope = result.get("scope")
        self.assertIsInstance(scope, dict)
        self.assertEqual(scope["retention_days"], 45)
        # 终态枚举原样回传，避免前端再额外维护一份列表。
        self.assertEqual(scope["terminal_backtest_statuses"], list(jobs_cleanup.TERMINAL_BACKTEST_STATUSES))
        self.assertEqual(scope["terminal_ingestion_statuses"], list(jobs_cleanup.TERMINAL_INGESTION_STATUSES))
        self.assertTrue(scope["includes_report_exports"])

    def test_build_cleanup_summary_avoids_file_double_count(self) -> None:
        """直接验证 _build_cleanup_summary：deleted_files 是 deleted_export_records 的子集，
        total_deleted 必须等于 deleted_records（不能再加 deleted_files 二次计入）。"""

        summary = jobs_cleanup._build_cleanup_summary(
            deleted_backtest=3,
            deleted_ingestion=4,
            deleted_export_records=5,
            deleted_file_count=2,
        )
        self.assertEqual(summary["deleted_jobs"], 7)
        self.assertEqual(summary["deleted_records"], 12)
        self.assertEqual(summary["deleted_files"], 2)
        self.assertEqual(summary["total_deleted"], 12)  # 不是 14
        self.assertNotIn(
            summary["total_deleted"],
            (
                summary["deleted_records"] + summary["deleted_files"],
            ),
        )


class QueueTimeseriesTests(unittest.TestCase):
    def test_normalize_window_clamps(self) -> None:
        self.assertEqual(queue_metrics._normalize_window(None), 24)
        self.assertEqual(queue_metrics._normalize_window(0), 24)
        self.assertEqual(queue_metrics._normalize_window(500), 168)
        self.assertEqual(queue_metrics._normalize_window(12), 12)

    def test_normalize_bucket_clamps(self) -> None:
        self.assertEqual(queue_metrics._normalize_bucket(None), 60)
        self.assertEqual(queue_metrics._normalize_bucket(1), 5)
        self.assertEqual(queue_metrics._normalize_bucket(500), 240)
        self.assertEqual(queue_metrics._normalize_bucket(120), 120)

    def test_normalize_range_preset_falls_back_to_default(self) -> None:
        self.assertEqual(queue_metrics._normalize_range_preset(None), "24h")
        self.assertEqual(queue_metrics._normalize_range_preset("6H"), "6h")
        self.assertEqual(queue_metrics._normalize_range_preset("bad"), "24h")

    def test_build_chart_axis_uses_nice_ceiling(self) -> None:
        self.assertEqual(
            queue_metrics._build_chart_axis(184),
            {"unit": "jobs/min", "min": 0, "mid": 100, "max": 200, "ticks": [200, 100, 0]},
        )
        self.assertEqual(
            queue_metrics._build_chart_axis(0.13),
            {"unit": "jobs/min", "min": 0, "mid": 0.1, "max": 0.2, "ticks": [0.2, 0.1, 0]},
        )

    def test_fetch_returns_bucket_aggregation(self) -> None:
        from datetime import UTC, datetime, timedelta

        now = datetime.now(UTC)
        backtest_rows = [
            ("queued", now - timedelta(minutes=30), None),
            ("running", now - timedelta(minutes=20), None),
        ]
        ingestion_rows = [
            ("failed", now - timedelta(minutes=10), now),
            ("succeeded", now - timedelta(minutes=5), now),
        ]

        class _Result:
            def __init__(self, payload):
                self._payload = payload

            def all(self):
                return list(self._payload)

        # ``_accumulate`` 会调用 ``execute`` 两次：先 backtest 后 ingestion。
        call_iter = iter([_Result(backtest_rows), _Result(ingestion_rows)])

        session = _CleanupSession()

        def fake_execute(statement):
            session.executed.append(statement)
            return next(call_iter)

        session.execute = fake_execute  # type: ignore[assignment]

        with patch("strategy_studio.domains.platform_ops.queue_metrics.open_session", return_value=session):
            payload = queue_metrics.fetch_queue_timeseries(
                range_preset="6h"
            )

        self.assertEqual(payload["window_hours"], 6)
        self.assertEqual(payload["bucket_minutes"], 15)
        self.assertEqual(payload["range_preset"], "6h")
        self.assertEqual(payload["range_label"], "近 6 小时")
        self.assertIn({"value": "6h", "label": "近 6 小时", "window_hours": 6, "bucket_minutes": 15}, payload["range_options"])
        self.assertGreaterEqual(payload["max_jobs_per_minute"], 0)
        self.assertEqual(payload["chart_axis"]["unit"], "jobs/min")
        self.assertEqual(payload["chart_axis"]["ticks"][2], 0)
        self.assertGreaterEqual(payload["chart_axis"]["max"], payload["max_jobs_per_minute"])
        self.assertGreaterEqual(len(payload["samples"]), 1)
        totals = {
            key: sum(sample[key] for sample in payload["samples"])
            for key in ("queued", "running", "failed", "completed")
        }
        self.assertEqual(totals["queued"], 1)
        self.assertEqual(totals["running"], 1)
        self.assertEqual(totals["failed"], 1)
        self.assertEqual(totals["completed"], 1)


if __name__ == "__main__":
    unittest.main()
