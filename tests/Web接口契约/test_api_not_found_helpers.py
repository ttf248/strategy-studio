"""``api/_not_found`` 共用 helper 单元测试。

目标：验证 ``fetch_or_404`` / ``fetch_job_or_404`` / 8 个语义化包装在
``None`` / dict 两种返回下的行为，并把 "404 detail 文案" 当成
contract 一部分守住。
"""

from __future__ import annotations

import unittest

from fastapi import HTTPException

from strategy_studio.api._not_found import (
    fetch_chart_summary_or_404,
    fetch_experiment_or_404,
    fetch_ingestion_job_or_404,
    fetch_job_or_404,
    fetch_or_404,
    fetch_report_initial_or_404,
    fetch_report_or_404,
    fetch_template_or_404,
)


class FetchOr404Tests(unittest.TestCase):
    def test_returns_payload_when_present(self) -> None:
        result = fetch_or_404(lambda: {"id": 1}, detail="X 不存在。")
        self.assertEqual(result, {"id": 1})

    def test_raises_404_when_payload_is_none(self) -> None:
        with self.assertRaises(HTTPException) as ctx:
            fetch_or_404(lambda: None, detail="X 不存在。")
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.detail, "X 不存在。")


class SemanticWrappersTests(unittest.TestCase):
    def test_fetch_job_or_404_returns_dict(self) -> None:
        def fake(job_id: int):
            return {"id": job_id, "status": "queued"}

        payload = fetch_job_or_404(job_id=42, fetch_job=fake)
        self.assertEqual(payload, {"id": 42, "status": "queued"})

    def test_fetch_job_or_404_raises_404(self) -> None:
        def fake(job_id: int):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_job_or_404(job_id=99, fetch_job=fake)
        self.assertEqual(ctx.exception.status_code, 404)
        self.assertEqual(ctx.exception.detail, "任务不存在。")

    def test_fetch_report_or_404_returns_dict(self) -> None:
        def fake(report_id: int):
            return {"id": report_id}

        payload = fetch_report_or_404(report_id=7, fetch_report_detail=fake)
        self.assertEqual(payload, {"id": 7})

    def test_fetch_report_or_404_raises_404(self) -> None:
        def fake(report_id: int):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_report_or_404(report_id=999, fetch_report_detail=fake)
        self.assertEqual(ctx.exception.detail, "报告不存在。")

    def test_fetch_report_initial_or_404_raises_404(self) -> None:
        def fake(report_id: int):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_report_initial_or_404(report_id=1, fetch_report_initial_detail=fake)
        self.assertEqual(ctx.exception.detail, "报告不存在。")

    def test_fetch_template_or_404_raises_404(self) -> None:
        def fake(template_id: int):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_template_or_404(template_id=1, get_strategy_template_detail=fake)
        self.assertEqual(ctx.exception.detail, "模板不存在。")

    def test_fetch_experiment_or_404_raises_404(self) -> None:
        def fake(experiment_id: int):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_experiment_or_404(experiment_id=1, fetch_strategy_experiment_detail=fake)
        self.assertEqual(ctx.exception.detail, "策略实验不存在。")

    def test_fetch_ingestion_job_or_404_raises_404(self) -> None:
        def fake(job_id: int):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_ingestion_job_or_404(job_id=1, fetch_ingestion_job_detail=fake)
        self.assertEqual(ctx.exception.detail, "导入任务不存在。")

    def test_fetch_chart_summary_or_404_raises_404(self) -> None:
        def fake(symbol: str):
            return None

        with self.assertRaises(HTTPException) as ctx:
            fetch_chart_summary_or_404(symbol="AAPL", fetch_market_data_chart_summary=fake)
        self.assertEqual(ctx.exception.detail, "标的不存在或暂无 K 线数据。")
