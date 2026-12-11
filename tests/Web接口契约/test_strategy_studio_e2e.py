"""ST-12：策略工作室端到端回归测试。

本测试只覆盖 ST-01 ~ ST-10 新增端点的 happy path（不依赖数据库）；
数据库集成由运行库验证，本文件只覆盖 FastAPI 与 CLI 在内存替身上的契约。

要点：
- 使用 ``create_app()`` 构造的 FastAPI 实例 + ``TestClient``；
- 把新服务函数的依赖替换为最小替身，确保不需要 PostgreSQL；
- 校验响应字段、Content-Type / Content-Disposition、状态码；
- 测试报告 PDF / CSV 字节流可下载。
"""

from __future__ import annotations

import io
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app


def _fake_report_payload() -> dict:
    """模拟 fetch_report_detail 返回的"新 schema"报告，便于 E2E 渲染端到端联调。"""
    return {
        "id": 1,
        "job_id": 10,
        "symbol": "SPY",
        "name": "SPDR S&P 500",
        "interval": "1d",
        "strategy_kind": "dca",
        "report_name": "SPY 1d DCA",
        "dataset_start": "2024-01-02 00:00:00",
        "dataset_end": "2024-12-31 00:00:00",
        "created_at": "2026-01-01 00:00:00",
        "summary_metrics": {
            "performance": {
                "cumulative_return_pct": 12.5,
                "annual_return_pct": 18.7,
                "benchmark_return_pct": 10.0,
            },
            "risk": {"max_drawdown_pct": -5.4},
            "risk_adjusted": {"sharpe_ratio": 1.1},
            "trade_quality": {"win_rate_pct": 60.0, "trade_count": 24},
        },
        "equity_curve": [
            {"curve_time": "2024-01-02 00:00:00", "equity": 10000, "drawdown_pct": 0, "return_pct": 0},
            {"curve_time": "2024-01-03 00:00:00", "equity": 10100, "drawdown_pct": -0.5, "return_pct": 1.0},
        ],
        "trades": [],
        "events": [],
    }


def _fake_portfolio_snapshot() -> dict:
    return {
        "principal_key": "default",
        "source": "focus_report",
        "has_data": True,
        "focus_report_id": 1,
        "symbol": "SPY",
        "currency": "USD",
        "total_capital": 10000,
        "final_equity": 11250,
        "today_pnl": 100,
        "today_pnl_pct": 1.0,
        "holding_pnl": 1250,
        "holding_pnl_pct": 12.5,
        "display_message": "",
        "generated_at": datetime.now(timezone.utc).isoformat(sep=" "),
    }


class _StubShareSession:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def commit(self):
        pass

    def close(self):
        pass

    def flush(self):
        pass

    def add(self, instance):
        pass

    def scalars(self, _statement):
        # share 创建后第一次回读：返回 None；写入路径不依赖回读结果
        return SimpleNamespace(first=lambda: None, all=lambda: [])


class ReportExportEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_pdf_export_returns_pdf_bytes(self) -> None:
        with patch(
            "strategy_studio.api.routes.reports.fetch_report_detail",
            return_value=_fake_report_payload(),
        ):
            response = self.client.get("/api/reports/1/export.pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment", response.headers["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF-"))

    def test_csv_export_returns_csv_streaming(self) -> None:
        with patch(
            "strategy_studio.api.routes.reports.fetch_report_detail",
            return_value=_fake_report_payload(),
        ):
            response = self.client.get("/api/reports/1/export.csv")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["Content-Type"].startswith("text/csv"))
        body = response.content.decode("utf-8")
        self.assertIn("# section: meta", body)
        self.assertIn("# section: equity", body)

    def test_pdf_export_missing_report_returns_404(self) -> None:
        with patch("strategy_studio.api.routes.reports.fetch_report_detail", return_value=None):
            response = self.client.get("/api/reports/999/export.pdf")
        self.assertEqual(response.status_code, 404)


class ShareEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_create_share_returns_token(self) -> None:
        with patch(
            "strategy_studio.domains.reports.shares.fetch_report_detail",
            return_value=_fake_report_payload(),
        ):
            with patch(
                "strategy_studio.domains.reports.shares.open_session",
                return_value=_StubShareSession(),
            ):
                response = self.client.post("/api/reports/1/share", json={"ttl_seconds": 3600})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertIn("token", body)
        self.assertIn("url", body)
        self.assertTrue(body["url"].startswith("/api/share/"))

    def test_create_share_missing_report_returns_404(self) -> None:
        with patch(
            "strategy_studio.domains.reports.shares.fetch_report_detail",
            return_value=None,
        ):
            response = self.client.post("/api/reports/999/share", json={})
        self.assertEqual(response.status_code, 404)

    def test_fetch_shared_report_returns_payload(self) -> None:
        from strategy_studio.domains.reports import shares as report_shares

        token = "fixture-token-xyz"
        share_record = SimpleNamespace(
            share_token=token,
            report_id=1,
            principal_key="default",
            revoked_at=None,
            expires_at=datetime.now(timezone.utc).replace(year=2099),
            created_at=datetime.now(timezone.utc),
        )

        class _LookupSession:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *args):
                return None

            def scalars(self_inner, _statement):
                return SimpleNamespace(
                    first=lambda: share_record,
                    all=lambda: [share_record],
                )

            def commit(self_inner):
                pass

        with patch.object(report_shares, "open_session", return_value=_LookupSession()):
            with patch.object(report_shares, "fetch_report_detail", return_value=_fake_report_payload()):
                response = self.client.get(f"/api/share/{token}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], 1)


class PrincipalEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_get_favorites_returns_list(self) -> None:
        with patch(
            "strategy_studio.api.routes.reports.list_favorites_for_principal",
            return_value=[1, 2, 3],
        ):
            response = self.client.get("/api/principal/favorites")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["favorite_report_ids"], [1, 2, 3])

    def test_put_note_returns_body(self) -> None:
        with patch(
            "strategy_studio.api.routes.reports.upsert_note_for_report",
            return_value={
                "principal_key": "default",
                "report_id": 1,
                "body": "hello",
                "updated_at": "2026-01-01 00:00:00",
            },
        ):
            response = self.client.put("/api/reports/1/note", json={"body": "hello"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["body"], "hello")


class PortfolioSnapshotEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_post_returns_snapshot(self) -> None:
        with patch(
            "strategy_studio.application.use_cases.portfolio._domain_build_portfolio_snapshot",
            return_value=_fake_portfolio_snapshot(),
        ):
            response = self.client.post(
                "/api/principal/portfolio/snapshot",
                json={"focus_report_id": 1},
            )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["source"], "focus_report")
        self.assertTrue(body["has_data"])
        self.assertEqual(body["total_capital"], 10000)


class SearchEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_get_search_returns_categories(self) -> None:
        with patch(
            "strategy_studio.application.use_cases.search.search",
            return_value={
                "q": "spy",
                "limit": 40,
                "categories": {
                    "reports": [{"id": 1, "name": "SPY"}],
                    "templates": [],
                    "jobs": [],
                    "instruments": [],
                    "macro_series": [],
                },
            },
        ):
            response = self.client.get("/api/search?q=spy")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["q"], "spy")
        self.assertEqual(len(body["categories"]["reports"]), 1)


class PlatformOpsEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def test_cleanup_endpoint_returns_counts(self) -> None:
        with patch(
            "strategy_studio.api.routes.platform_ops.cleanup_aged_jobs",
            return_value={
                "older_than_days": 90,
                "cutoff_at": "2026-03-14 00:00:00",
                "deleted_backtest_jobs": 3,
                "deleted_ingestion_jobs": 2,
                "deleted_export_records": 1,
                "deleted_files": [],
            },
        ):
            response = self.client.post("/api/platform/jobs/cleanup?older_than_days=90")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["deleted_backtest_jobs"], 3)

    def test_queue_timeseries_returns_samples(self) -> None:
        with patch(
            "strategy_studio.api.routes.platform_ops.fetch_queue_timeseries",
            return_value={
                "window_hours": 24,
                "bucket_minutes": 60,
                "samples": [
                    {
                        "bucket_at": "2026-01-01 00:00:00",
                        "queued": 1,
                        "running": 2,
                        "failed": 0,
                        "completed": 5,
                    }
                ],
                "generated_at": "2026-01-01 00:00:00",
            },
        ):
            response = self.client.get("/api/platform/queue-timeseries")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(len(body["samples"]), 1)


if __name__ == "__main__":
    unittest.main()
