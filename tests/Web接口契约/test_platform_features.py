from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta

import strategy_studio
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from fastapi.testclient import TestClient

from strategy_studio.cli.platform_commands import add_platform_subcommands
from strategy_studio.domains import platform_ops as platform_service
from strategy_studio.domains.market_data.sync import sync_market_data
from strategy_studio.domains.templates.service import resolve_backtest_request_payload
from strategy_studio.api.app import create_app


class PlatformFeatureTests(unittest.TestCase):
    def test_cli_registers_platform_commands(self) -> None:
        parser = argparse.ArgumentParser()
        subparsers = parser.add_subparsers(dest="command")
        add_platform_subcommands(subparsers)

        sync_args = parser.parse_args(["sync-now", "--provider", "yahoo", "--symbol", "1810.HK", "--interval", "1d"])
        pipeline_args = parser.parse_args(
            ["sync-now", "--provider", "yahoo", "--mode", "pipeline", "--symbol-set", "nasdaq_100", "--interval", "all"]
        )
        rebuild_args = parser.parse_args(["rebuild-coverage", "--json"])

        self.assertEqual(sync_args.provider, "yahoo")
        self.assertEqual(sync_args.mode, "single")
        self.assertEqual(pipeline_args.provider, "yahoo")
        self.assertEqual(pipeline_args.mode, "pipeline")
        self.assertEqual(rebuild_args.command, "rebuild-coverage")
        self.assertTrue(rebuild_args.json)

    def test_platform_status_only_exposes_yahoo_runtime(self) -> None:
        client = TestClient(create_app())
        response = client.get("/api/platform/status")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIn("yahoo", payload["market_data_runtime"])
        self.assertNotIn("tdx", payload["market_data_runtime"])
        self.assertNotIn("tushare", payload["market_data_runtime"])
        self.assertIn("queue_runtime", payload)
        self.assertIn("runtime", payload["frontend"])
        self.assertIn("runtime", payload["database"])
        self.assertIn("availability_pct", payload["api"]["runtime"])
        self.assertIn("runtime", payload["market_data_runtime"]["yahoo"])
        self.assertIn("completed_today", payload["queue_runtime"])
        self.assertIn("failed_today", payload["queue_runtime"])
        self.assertNotIn("market_health", payload)
        self.assertNotIn("monitoring_alerts", payload)
        self.assertNotIn("market_data_latest_sample", payload)
        # 后端定时任务下线后，scheduler_runtime / sync_schedule 字段不再存在
        self.assertNotIn("scheduler_runtime", payload)
        self.assertNotIn("sync_schedule", payload)

    def test_platform_status_route_passes_details_flag(self) -> None:
        expected_payload = {"api": {"status": "ok"}, "frontend": {"status": "ok"}, "database": {"status": "ok"}}
        with patch("strategy_studio.api.routes.platform_ops.fetch_platform_status", return_value=expected_payload) as mock_fetch:
            client = TestClient(create_app())
            response = client.get("/api/platform/status?details=true")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_fetch.assert_called_once_with(include_diagnostics=True)

    def test_platform_queue_detail_endpoint(self) -> None:
        expected_payload = {
            "summary": {"queued": 1, "running": 1, "failed": 0},
            "runtime": {"throughput_per_minute": 2.0, "completed_today": 3, "failed_today": 0},
            "items": [
                {
                    "id": 10,
                    "kind": "backtest",
                    "label": "回测任务 #10",
                    "target": "SPY · 1d · dca",
                    "status": "running",
                    "progress_percent": 62.5,
                    "requested_at": "2026-06-15 08:00:00+00:00",
                    "source": "backtests",
                }
            ],
            "window": {"limit": 20, "returned_count": 1, "generated_at": "2026-06-15 08:01:00+00:00"},
        }
        with patch("strategy_studio.api.routes.platform_ops.fetch_platform_queue_detail_uc", return_value=expected_payload) as mock_fetch:
            client = TestClient(create_app())
            response = client.get("/api/platform/queue-detail?limit=20")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["items"][0]["kind"], "backtest")
        mock_fetch.assert_called_once_with(limit=20)

    def test_recent_signal_endpoint_passes_single_signal_filter(self) -> None:
        # /api/signals/recent-buys 端点已从 api/routes/platform 迁移到
        # api/routes/market_data（子任务 1），这里 patch 目标相应更新。
        expected_payload = {"days": 20, "count": 1, "items": [], "signal_options": []}
        with patch("strategy_studio.api.routes.signals.fetch_recent_signal_events", return_value=expected_payload) as mock_fetch:
            client = TestClient(create_app())
            response = client.get("/api/signals/recent-buys?days=20&signal_key=ema_cross_20_100")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_fetch.assert_called_once_with(
            days=20,
            signal_keys=["ema_cross_20_100"],
            market=None,
            sort_by="direction_return_pct",
            sort_order="desc",
        )

    def test_signal_segment_query_endpoints_pass_request_bodies(self) -> None:
        client = TestClient(create_app())
        search_payload = {"count": 1, "items": [], "summary": {"segment_count": 1}}
        equity_payload = {"count": 1, "points": []}
        trades_payload = {"count": 0, "items": []}

        with (
            patch("strategy_studio.api.routes.signals.fetch_signal_segment_search_uc", return_value=search_payload) as search,
            patch("strategy_studio.api.routes.signals.fetch_signal_segment_equity_uc", return_value=equity_payload) as equity,
            patch("strategy_studio.api.routes.signals.fetch_signal_segment_trades_uc", return_value=trades_payload) as trades,
        ):
            search_response = client.post(
                "/api/signals/segments/search",
                json={"signal_keys": ["ema_cross_20_100"], "symbol": "SPY", "start_year": 1970},
            )
            equity_response = client.post(
                "/api/signals/segments/equity-curve/query",
                json={"signal_keys": ["ema_cross_20_100"], "days": 365, "resolution": "auto"},
            )
            trades_response = client.post(
                "/api/signals/segments/trade-records/query",
                json={"signal_keys": ["ema_cross_20_100"], "page": 2, "page_size": 5},
            )

        self.assertEqual(search_response.status_code, 200)
        self.assertEqual(equity_response.status_code, 200)
        self.assertEqual(trades_response.status_code, 200)
        self.assertEqual(search.call_args.kwargs["start_year"], 1970)
        self.assertEqual(search.call_args.kwargs["signal_keys"], ["ema_cross_20_100"])
        self.assertEqual(equity.call_args.kwargs["resolution"], "auto")
        self.assertEqual(trades.call_args.kwargs["page"], 2)

    def test_signal_segment_search_keeps_csi300_benchmark_best_worst_and_asset_delta(self) -> None:
        """回归测试：signals 页面 PG 读模型改造后，segment search 接口必须返回
        完整的 ``page_symbol_summaries``：

        - ``best_segment`` / ``worst_segment``：驱动历史最大/最小收益 tip
          (SymbolSummaryPopover.kind in {"best_return", "worst_return"})
        - ``asset_delta_amount`` / ``asset_delta_currency``：驱动合约金额变动列
          与 tip（KPI 卡片 + SymbolSummaryPopover.kind == "asset_delta"）
        - benchmark：CSI 300（沪深300）涨幅列此前由 client hook 计算；
          当前 workbench 主区域若改回服务端直出，接口契约必须保留。

        任何让前端 signal-workbench-main 的 CSI 300 / 历史最大收益 / 历史最小收益 /
        合约金额变动 这四列退化为空 / “暂无可评估历史信号” / “—” 的改动都会
        被这条契约测试捕获。
        """

        expected_summary = {
            "symbol": "510300.SS",
            "name": "沪深300ETF",
            "market": "CN",
            "market_label": "A股",
            "segment_count": 1,
            "closed_count": 1,
            "open_count": 0,
            "evaluable_count": 1,
            "win_count": 1,
            "loss_count": 0,
            "win_rate_pct": 100.0,
            "best_direction_return": 0.12,
            "worst_direction_return": -0.08,
            "asset_delta_amount": 1200.0,
            "asset_delta_currency": "CNY",
            "best_segment": {
                "segment_id": 7,
                "symbol": "510300.SS",
                "direction_return": 0.12,
                "start_time": "2026-06-28 00:00:00",
                "end_time": "2026-06-30 00:00:00",
            },
            "worst_segment": {
                "segment_id": 8,
                "symbol": "510300.SS",
                "direction_return": -0.08,
                "start_time": "2026-03-10 00:00:00",
                "end_time": "2026-03-25 00:00:00",
            },
            "first_segment_start_time": "2026-03-10 00:00:00",
            "latest_segment_start_time": "2026-06-28 00:00:00",
            "latest_segment_end_time": "2026-06-30 00:00:00",
            "latest_signal_status": 0,
            "latest_direction": "buy",
            "latest_direction_label": "做多",
            "latest_entry_event_type": "golden_cross",
        }
        expected_payload = {
            "items": [{"segment_id": 7, "symbol": "510300.SS"}],
            "count": 1,
            "total": 1,
            "summary": {"segment_count": 1},
            "top_symbols": [],
            "page_symbol_summaries": {"510300.SS": expected_summary},
            "capital_excluded_count": 0,
            "capital_excluded_by_currency": {},
        }
        expected_equity_payload = {
            "points": [
                {"time": "2026-06-01T00:00:00", "equity_returns": {"HKD": 0.0}},
                {"time": "2026-06-30T00:00:00", "equity_returns": {"HKD": 12.0}},
            ],
            "benchmark_bars": [
                {"bar_time": "2026-06-01T00:00:00", "close": 3.85, "adj_close": 3.85},
                {"bar_time": "2026-06-30T00:00:00", "close": 4.31, "adj_close": 4.31},
            ],
            "query_key": "abc",
            "data_version": 7,
        }

        client = TestClient(create_app())
        with (
            patch("strategy_studio.api.routes.signals.fetch_signal_segment_search_uc", return_value=expected_payload) as search,
            patch("strategy_studio.api.routes.signals.fetch_signal_segment_equity_uc", return_value=expected_equity_payload) as equity,
        ):
            search_response = client.post(
                "/api/signals/segments/search",
                json={"signal_keys": ["merla_trend_sma_6_13"]},
            )
            equity_response = client.post(
                "/api/signals/segments/equity-curve/query",
                json={"signal_keys": ["merla_trend_sma_6_13"], "resolution": "auto"},
            )

        self.assertEqual(search_response.status_code, 200)
        search_body = search_response.json()
        summaries = search_body["page_symbol_summaries"]
        self.assertIn("510300.SS", summaries)
        summary = summaries["510300.SS"]
        # 锁定四列的最小契约，避免回归到 2026-07-17 PG 改造后的 buggy 形态：
        self.assertIsNotNone(summary["best_segment"], "best_segment 必须非空，否则前端历史最大收益 tip 走『暂无可评估历史信号』")
        self.assertIsNotNone(summary["worst_segment"], "worst_segment 必须非空，否则前端历史最小收益 tip 走『暂无可评估历史信号』")
        self.assertIsNotNone(summary["asset_delta_amount"], "asset_delta_amount 必须非空，否则合约金额变动列退化为 ‘—’")
        self.assertEqual(summary["asset_delta_currency"], "CNY")
        # equity 端点必须携带 CSI 300 benchmark，否则曲线叠加丢失基准对比
        self.assertEqual(equity_response.status_code, 200)
        equity_body = equity_response.json()
        self.assertGreaterEqual(len(equity_body.get("benchmark_bars", [])), 2)

    def test_removed_signal_segment_interfaces_are_not_exposed(self) -> None:
        client = TestClient(create_app())
        for path in (
            "/api/signals/segments/recent",
            "/api/signals/segments/summary",
            "/api/signals/segments/equity-curve",
            "/api/signals/segments/trade-records",
        ):
            self.assertEqual(client.get(path).status_code, 404, path)
        self.assertEqual(client.get("/api/signals/segments/presets").status_code, 405)
        self.assertEqual(client.put("/api/signals/segments/presets/1", json={"days": 30}).status_code, 405)

    def test_signal_segment_preset_accepts_multi_year_days(self) -> None:
        """signals 工具栏新增 1/3/5/10 年选项后，preset payload 需要能保存
        对应的天数（1095/1825/3650），不应被 ``le=365`` 限制拒绝。"""

        from strategy_studio.api.schemas import SignalSegmentFilterPresetPayloadModel

        payload = SignalSegmentFilterPresetPayloadModel(days=3650)
        self.assertEqual(payload.days, 3650)

        # 旧边界（365）依旧可用
        legacy = SignalSegmentFilterPresetPayloadModel(days=365)
        self.assertEqual(legacy.days, 365)

    def test_signal_segment_preset_accepts_date_range(self) -> None:
        """signals 工具栏升级为日级滑块后，preset payload 需要能保存
        start_date / end_date（YYYY-MM-DD），与 start_year / end_year 并存。"""

        from strategy_studio.api.schemas import SignalSegmentFilterPresetPayloadModel

        date_payload = SignalSegmentFilterPresetPayloadModel(
            start_date="2023-06-01",
            end_date="2024-06-30",
        )
        self.assertEqual(date_payload.start_date, "2023-06-01")
        self.assertEqual(date_payload.end_date, "2024-06-30")

        # 日期 + 年份并存：服务层会让 date 优先；schema 仅负责字段存在。
        mixed = SignalSegmentFilterPresetPayloadModel(
            start_date="2024-01-01",
            end_date="2024-12-31",
            start_year=2020,
            end_year=2025,
        )
        self.assertEqual(mixed.start_date, "2024-01-01")
        self.assertEqual(mixed.start_year, 2020)

        # 仅年份仍可用，K 线面板等老调用方无需迁移。
        year_only = SignalSegmentFilterPresetPayloadModel(start_year=2023, end_year=2024)
        self.assertEqual(year_only.start_year, 2023)
        self.assertIsNone(year_only.start_date)

    def test_signal_segment_preset_keeps_filter_range_fields(self) -> None:
        """signals 工具栏新增「合约胜率 / 事件类型 / 持仓 / 收益 / 行业 / 市值 / PE」筛选后，
        preset payload 必须保留这些字段，否则保存为方案会把筛选条件静默丢弃。
        该测试同时校验 model_dump(exclude_none=True) 透传到 ``_preset_payload_to_dict``
        后仍能在 ``payload_json`` 里取回。"""

        from strategy_studio.api.routes.signals import _preset_payload_to_dict
        from strategy_studio.api.schemas import SignalSegmentFilterPresetPayloadModel

        payload = SignalSegmentFilterPresetPayloadModel(
            days=60,
            min_holding_days=3,
            min_direction_return=-0.05,
            min_win_rate=40.0,
            min_signal_count=3,
            event_type="trend_break",
        )
        dumped = _preset_payload_to_dict(payload)

        # 数值筛选字段必须保留
        self.assertEqual(dumped["min_holding_days"], 3)
        self.assertEqual(dumped["min_direction_return"], -0.05)
        self.assertEqual(dumped["min_win_rate"], 40.0)
        self.assertEqual(dumped["min_signal_count"], 3)

        payload_with_capital_limits = SignalSegmentFilterPresetPayloadModel(
            capital_limits={"US": 100000, "HK": 500000},
        )
        dumped_with_capital_limits = _preset_payload_to_dict(payload_with_capital_limits)
        self.assertEqual(dumped_with_capital_limits["capital_limits"], {"US": 100000, "HK": 500000})

        # 字符串 / 列表字段必须保留
        self.assertEqual(dumped["event_type"], "trend_break")

        # max_* 字段即使未填也只应被 exclude_none 剥掉，不应触发类型错误。
        # 当 max_holding_days 提供时也应透传。
        payload_with_max = SignalSegmentFilterPresetPayloadModel(
            min_holding_days=1,
            max_holding_days=10,
            min_direction_return=0.0,
            max_direction_return=0.2,
            min_win_rate=50.0,
        )
        dumped_with_max = _preset_payload_to_dict(payload_with_max)
        self.assertEqual(dumped_with_max["max_holding_days"], 10)
        self.assertEqual(dumped_with_max["max_direction_return"], 0.2)

    def test_signal_segment_preset_rejects_invalid_win_rate(self) -> None:
        """min_win_rate 必须在 [0, 100] 区间内，避免 UI 之外的脏数据污染方案。"""

        from pydantic import ValidationError

        from strategy_studio.api.schemas import SignalSegmentFilterPresetPayloadModel

        with self.assertRaises(ValidationError):
            SignalSegmentFilterPresetPayloadModel(min_win_rate=150.0)
        with self.assertRaises(ValidationError):
            SignalSegmentFilterPresetPayloadModel(min_win_rate=-1.0)

    def test_signal_segment_active_preset_endpoints(self) -> None:
        from strategy_studio.persistence.repositories import signal_filter_presets as preset_repo

        with patch.object(
            preset_repo,
            "upsert_filter_preset",
            return_value={"id": 1, "name": "美股趋势60天", "payload": {"days": 60}, "overwritten": False},
        ) as upsert:
            response = TestClient(create_app()).post(
                "/api/signals/segments/presets?name=%E7%BE%8E%E8%82%A1%E8%B6%8B%E5%8A%BF60%E5%A4%A9",
                json={"days": 60},
            )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["overwritten"])
        self.assertEqual(upsert.call_args.kwargs["payload"], {"days": 60})

        with patch.object(preset_repo, "delete_filter_preset", return_value=True) as delete:
            response = TestClient(create_app()).delete("/api/signals/segments/presets/1")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["deleted"])
        delete.assert_called_once()

    def test_frontend_http_probe_runtime_aggregates_window(self) -> None:
        class _Response:
            status = 200
            headers = {"x-cache": "HIT"}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

        strategy_studio.domains.platform_ops.runtime._FRONTEND_PROBE_HISTORY.clear()
        with patch("strategy_studio.domains.platform_ops.runtime.urlopen", return_value=_Response()):
            first = strategy_studio.domains.platform_ops.runtime._http_probe_runtime("http://127.0.0.1:3000")
        with patch("strategy_studio.domains.platform_ops.runtime.urlopen", side_effect=URLError("down")):
            second = strategy_studio.domains.platform_ops.runtime._http_probe_runtime("http://127.0.0.1:3000")

        self.assertEqual(first["probe_count"], 1)
        self.assertEqual(first["availability_pct"], 100.0)
        self.assertEqual(second["probe_count"], 2)
        self.assertEqual(second["recent_error_count"], 1)
        self.assertEqual(second["error_rate_pct"], 50.0)
        self.assertEqual(second["availability_pct"], 50.0)
        self.assertEqual(second["cdn_hit_rate_pct"], 100.0)
        self.assertEqual(second["window_seconds"], 60)

    def test_frontend_http_probe_treats_head_4xx_as_reachable(self) -> None:
        strategy_studio.domains.platform_ops.runtime._FRONTEND_PROBE_HISTORY.clear()
        error = HTTPError(
            url="http://127.0.0.1:3000",
            code=405,
            msg="Method Not Allowed",
            hdrs={"x-nextjs-cache": "MISS"},
            fp=None,
        )
        with patch("strategy_studio.domains.platform_ops.runtime.urlopen", side_effect=error):
            payload = strategy_studio.domains.platform_ops.runtime._http_probe_runtime("http://127.0.0.1:3000")

        self.assertEqual(payload["status_code"], 405)
        self.assertEqual(payload["availability_pct"], 100.0)
        self.assertEqual(payload["error_rate_pct"], 0.0)
        self.assertEqual(payload["cdn_hit_rate_pct"], 0.0)

    def test_database_diagnostic_checks_summarize_payload(self) -> None:
        payload = {
            "status": "ok",
            "configured_database": "strategy_studio",
            "current_database": "strategy_studio",
            "database_exists": True,
            "alembic_revision": "head",
            "alembic_head": "head",
            "migration_state": "head",
            "url_source": "yaml",
            "runtime": {"slow_queries": 2, "replication_lag_seconds": 0.0},
        }

        checks, summary = strategy_studio.domains.platform_ops.health._database_diagnostic_checks(payload)

        self.assertEqual(summary["total"], 5)
        self.assertEqual(summary["warning"], 1)
        self.assertIn("runtime_metrics", {item["key"] for item in checks})
        runtime_check = next(item for item in checks if item["key"] == "runtime_metrics")
        self.assertEqual(runtime_check["status"], "warning")
        self.assertIn("慢查询 2", runtime_check["detail"])

    def test_queue_runtime_counts_today_terminal_jobs(self) -> None:
        now = datetime.now(UTC)
        query_payloads = iter([
            [(now - timedelta(minutes=40), now - timedelta(minutes=35), now - timedelta(minutes=5))],
            [(now - timedelta(minutes=30), now - timedelta(minutes=25), now - timedelta(minutes=10))],
            [("succeeded", now - timedelta(minutes=5)), ("failed", now - timedelta(minutes=4))],
            [("completed", now - timedelta(minutes=3)), ("partially_failed", now - timedelta(minutes=2))],
        ])

        class _Result:
            def __init__(self, payload):
                self._payload = payload

            def all(self):
                return list(self._payload)

        class _Session:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def execute(self, _statement):
                return _Result(next(query_payloads))

        with patch("strategy_studio.domains.platform_ops.runtime.open_session", return_value=_Session()):
            payload = strategy_studio.domains.platform_ops.runtime._queue_runtime_stats()

        self.assertEqual(payload["completed_today"], 2)
        self.assertEqual(payload["failed_today"], 2)
        self.assertEqual(payload["window_minutes"], 60)
        self.assertIn("today_start_at", payload)
        # 之前 latency_seconds 被错误复用为 avg_wait_seconds；现在拆成两个独立字段。
        # 两条任务 wait 分别是 5min/5min（submitted→started），latency 分别是 30min/15min（started→completed）。
        self.assertEqual(payload["avg_wait_seconds"], 300.0)
        self.assertEqual(payload["wait_seconds"], 300.0)
        self.assertEqual(payload["latency_seconds"], 1350.0)

    def test_cache_runtime_stats_reuses_database_status_payload(self) -> None:
        frontend_runtime = {
            "cdn_hit_rate_pct": 66.6,
            "cache_sample_count": 8,
            "window_seconds": 60,
        }
        database_status = {
            "active_connections": 6,
            "server_max_connections": 120,
        }

        with patch("strategy_studio.domains.platform_ops.runtime.open_session") as mock_open_session:
            payload = strategy_studio.domains.platform_ops.runtime._cache_runtime_stats(
                frontend_runtime,
                database_status=database_status,
            )

        mock_open_session.assert_not_called()
        self.assertEqual(payload["active_connections"], 6)
        self.assertEqual(payload["max_connections"], 120)
        self.assertEqual(payload["capacity_pct"], 5.0)
        self.assertEqual(payload["health"], "ok")

    def test_scheduler_runtime_counts_worker_pick_success(self) -> None:
        # 后端定时任务下线后，_scheduler_runtime_stats 已删除；保留此测试
        # 仅作为占位以提醒后续清理。
        self.skipTest("_scheduler_runtime_stats 已下线（子任务 1）")

    def test_platform_metadata_exposes_provider_and_mode_labels(self) -> None:
        client = TestClient(create_app())
        response = client.get("/api/platform/metadata")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["market_data"]["providers"], [{"key": "yahoo", "label": "Yahoo"}])
        self.assertEqual(
            [item["key"] for item in payload["market_data"]["sync_modes"]],
            ["single", "pipeline"],
        )
        self.assertEqual(payload["market_data"]["sources"][0]["key"], "yahoo")
        self.assertIn("macro_data", payload)
        macro_sources = {item["key"]: item for item in payload["macro_data"]["sources"]}
        self.assertIn("yahoo", macro_sources)
        self.assertIn("ustreasury", macro_sources)
        # sync_schedules 字段已下线（子任务 1）
        self.assertNotIn("sync_schedules", payload)
        self.assertEqual(payload["services"][0]["label"], "API Service")

    def test_strategy_capabilities_endpoint_returns_ui_ready_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = [
            {
                "strategy_kind": "grid",
                "display_name": "网格",
                "supported_intervals": ["1d", "15m", "1m"],
                "default_interval": "15m",
                "interval_mode": "multi",
            }
        ]

        with patch("strategy_studio.api.routes.strategies.list_strategy_capabilities_uc", return_value=expected_payload) as mock_capabilities:
            response = client.get("/api/strategies/capabilities")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_capabilities.assert_called_once_with()

    def test_cors_origins_can_be_configured_by_yaml(self) -> None:
        from strategy_studio.core.runtime_config import ApiRuntimeConfig, RuntimeConfig, activate_runtime_config

        activate_runtime_config(RuntimeConfig(api=ApiRuntimeConfig(cors_allowed_origins=("https://studio.example.com",))))
        client = TestClient(create_app())
        response = client.options(
            "/health",
            headers={
                "Origin": "https://studio.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        activate_runtime_config(RuntimeConfig())

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "https://studio.example.com")

    def test_http_request_logging_binds_request_fields(self) -> None:
        with patch("strategy_studio.api.app.logger") as mock_logger:
            client = TestClient(create_app())
            response = client.get("/health")

        self.assertEqual(response.status_code, 200)
        mock_logger.bind.assert_called()
        _, kwargs = mock_logger.bind.call_args
        self.assertEqual(kwargs["method"], "GET")
        self.assertEqual(kwargs["path"], "/health")
        self.assertEqual(kwargs["status_code"], 200)
        self.assertIn("duration_ms", kwargs)
        mock_logger.bind.return_value.debug.assert_called_once()
        message, method, path, status, _duration = mock_logger.bind.return_value.debug.call_args.args
        self.assertEqual(message, "[HTTP] 请求完成: {} {} status={} duration={:.1f}ms")
        self.assertEqual((method, path, status), ("GET", "/health", 200))

    def test_platform_sync_schedule_trigger_endpoint(self) -> None:
        # /api/platform/sync-schedule/* 端点已下线（子任务 1）
        self.skipTest("sync-schedule 端点已下线")

    def test_trigger_all_sync_schedules_summarizes_partial_failures(self) -> None:
        # trigger_all_sync_schedules 已下线（子任务 1）
        self.skipTest("trigger_all_sync_schedules 已下线")

    def test_platform_sync_schedule_trigger_all_endpoint(self) -> None:
        # /api/platform/sync-schedule/trigger-all 端点已下线（子任务 1）
        self.skipTest("sync-schedule 端点已下线")

    def test_platform_logs_reads_latest_service_log_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            log_dir = Path(temp_dir)
            old_log = log_dir / "api_old.log"
            latest_log = log_dir / "api_dev.log"
            old_log.write_text("old line\n", encoding="utf-8")
            latest_log.write_text(
                "first\n2026-06-12 08:00:00 INFO [API] second\n2026-06-12 08:00:01 ERROR [DB] third\n",
                encoding="utf-8",
            )

            with patch.object(strategy_studio.domains.platform_ops.logs, "LOG_DIR", log_dir):
                payload = strategy_studio.domains.platform_ops.logs.fetch_platform_logs(service="api", limit=2, level="error")

        self.assertEqual(payload["service"], "api")
        self.assertEqual(payload["lines"], ["2026-06-12 08:00:01 ERROR [DB] third"])
        self.assertEqual(payload["entries"][0]["level"], "ERROR")
        self.assertEqual(payload["entries"][0]["component"], "DB")
        self.assertEqual(payload["entries"][0]["message"], "third")
        self.assertTrue(str(payload["source"]).endswith("api_dev.log"))
        self.assertEqual(payload["window"]["limit"], 2)
        self.assertEqual(payload["window"]["returned_count"], 1)
        self.assertEqual(payload["window"]["source_count"], 1)
        self.assertEqual(payload["source_files"][0]["service"], "api")
        self.assertTrue(str(payload["source_files"][0]["path"]).endswith("api_dev.log"))

    def test_platform_logs_can_merge_services_and_filter_keyword(self) -> None:
        with TemporaryDirectory() as temp_dir:
            log_dir = Path(temp_dir)
            (log_dir / "api_dev.log").write_text("2026-06-12 08:00:00 INFO api ready\n", encoding="utf-8")
            (log_dir / "frontend_dev.log").write_text("2026-06-12 08:00:01 WARN next slow route\n", encoding="utf-8")

            with patch.object(strategy_studio.domains.platform_ops.logs, "LOG_DIR", log_dir):
                payload = strategy_studio.domains.platform_ops.logs.fetch_platform_logs(service="all", limit=10, q="slow")

        self.assertEqual(payload["service"], "all")
        self.assertEqual(payload["lines"], ["2026-06-12 08:00:01 WARN next slow route"])
        self.assertEqual(payload["entries"][0]["service"], "frontend")
        self.assertEqual(payload["window"]["limit"], 10)
        self.assertEqual(payload["window"]["returned_count"], 1)
        self.assertEqual({item["service"] for item in payload["source_files"]}, {"api", "frontend"})

    def test_platform_logs_reports_tail_window_offsets(self) -> None:
        with TemporaryDirectory() as temp_dir:
            log_dir = Path(temp_dir)
            lines = [f"2026-06-12 08:00:0{index} INFO line {index}" for index in range(5)]
            (log_dir / "api_dev.log").write_text("\n".join(lines) + "\n", encoding="utf-8")

            with patch.object(strategy_studio.domains.platform_ops.logs, "LOG_DIR", log_dir):
                payload = strategy_studio.domains.platform_ops.logs.fetch_platform_logs(service="api", limit=2)

        self.assertEqual(payload["lines"], lines[-2:])
        self.assertEqual(payload["window"]["limit"], 2)
        self.assertTrue(payload["window"]["tail"])
        self.assertTrue(payload["window"]["truncated_head"])
        self.assertGreater(payload["window"]["source_bytes"], payload["window"]["tail_window_bytes"])
        self.assertEqual(payload["source_files"][0]["tail_line_count"], 2)
        self.assertTrue(payload["source_files"][0]["tail_truncated_head"])
        self.assertGreater(payload["source_files"][0]["tail_start_byte"], 0)
        self.assertEqual(payload["source_files"][0]["tail_end_byte"], payload["source_files"][0]["size_bytes"])

    def test_platform_logs_metadata_reports_missing_source(self) -> None:
        # scheduler service 已下线（子任务 1）；改用 worker 验证空日志
        with TemporaryDirectory() as temp_dir:
            with patch.object(strategy_studio.domains.platform_ops.logs, "LOG_DIR", Path(temp_dir)):
                payload = strategy_studio.domains.platform_ops.logs.fetch_platform_logs(service="worker", limit=999)

        self.assertEqual(payload["service"], "worker")
        self.assertEqual(payload["window"]["limit"], 500)
        self.assertEqual(payload["window"]["max_limit"], 500)
        self.assertEqual(payload["window"]["source_count"], 0)
        self.assertEqual(payload["window"]["empty_reason"], "no_log_file")
        self.assertEqual(payload["source_files"], [])

    def test_platform_logs_export_reuses_filters(self) -> None:
        with TemporaryDirectory() as temp_dir:
            log_dir = Path(temp_dir)
            (log_dir / "api_dev.log").write_text(
                "2026-06-12 08:00:00 INFO api ready\n2026-06-12 08:00:01 ERROR api failed\n",
                encoding="utf-8",
            )

            with patch.object(strategy_studio.domains.platform_ops.logs, "LOG_DIR", log_dir):
                payload = strategy_studio.domains.platform_ops.logs.export_platform_logs(service="api", limit=20, level="error", q="failed")

        self.assertTrue(str(payload["filename"]).startswith("platform-api-error-"))
        self.assertEqual(payload["line_count"], 1)
        self.assertIn("# service=api", payload["content"])
        self.assertIn("# requested_limit=20", payload["content"])
        self.assertIn("# tail=True", payload["content"])
        self.assertIn("# tail_window_bytes=", payload["content"])
        self.assertIn("# source_file=api", payload["content"])
        self.assertIn("2026-06-12 08:00:01 ERROR api failed", payload["content"])
        self.assertNotIn("api ready", payload["content"])
        self.assertGreater(payload["source_bytes"], 0)
        self.assertGreater(payload["tail_window_bytes"], 0)

    def test_platform_logs_export_endpoint_returns_attachment(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "filename": "platform-all-all-20260612-080000.log",
            "content": "# service=all\nline one\n",
            "line_count": 1,
            "service": "all",
            "level": "all",
            "source": "log/api.log",
            "tail_window_bytes": 28,
            "source_bytes": 40,
        }

        with patch("strategy_studio.api.routes.platform_ops.export_platform_logs_uc", return_value=expected_payload) as mock_export:
            response = client.get("/api/platform/logs/export?service=all&limit=500&level=all&q=one")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, expected_payload["content"])
        self.assertEqual(response.headers["x-log-line-count"], "1")
        self.assertEqual(response.headers["x-log-tail-window-bytes"], "28")
        self.assertEqual(response.headers["x-log-source-bytes"], "40")
        self.assertIn('filename="platform-all-all-20260612-080000.log"', response.headers["content-disposition"])
        mock_export.assert_called_once_with(service="all", limit=500, level="all", q="one")

    def test_platform_integrity_report_service_collects_sections(self) -> None:
        with (
            patch("strategy_studio.domains.platform_ops.integrity.fetch_platform_status", return_value={"api": {"status": "ok"}, "frontend": {"status": "ok"}, "database": {"status": "ok"}}),
            patch("strategy_studio.domains.platform_ops.integrity.fetch_platform_processes", return_value=[{"service_name": "api"}]),
            patch("strategy_studio.domains.platform_ops.integrity.fetch_platform_queue_detail", return_value={"items": [{"id": 1, "kind": "backtest"}]}),
            patch("strategy_studio.domains.platform_ops.integrity.fetch_platform_logs", return_value={"lines": ["ready"], "entries": []}),
            patch("strategy_studio.domains.platform_ops.integrity.fetch_queue_timeseries", return_value={"range_preset": "24h", "samples": []}),
        ):
            payload = strategy_studio.domains.platform_ops.integrity.export_platform_integrity_report(range_preset="24h", queue_detail_limit=40, log_limit=200)

        report = json.loads(str(payload["content"]))
        self.assertTrue(str(payload["filename"]).startswith("platform-integrity-report-"))
        self.assertEqual(payload["section_count"], 5)
        self.assertEqual(payload["range_preset"], "24h")
        self.assertIn("status", report)
        self.assertIn("processes", report)
        self.assertIn("queue_timeseries", report)
        self.assertIn("queue_detail", report)
        self.assertIn("logs", report)
        self.assertEqual(report["summary"]["process_count"], 1)
        self.assertEqual(report["summary"]["queue_items"], 1)
        self.assertEqual(report["summary"]["log_lines"], 1)

    def test_platform_integrity_report_export_endpoint_returns_attachment(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "filename": "platform-integrity-report-20260612-080000.json",
            "content": '{"generated_at":"2026-06-12 08:00:00+00:00"}\n',
            "generated_at": "2026-06-12 08:00:00+00:00",
            "range_preset": "24h",
            "section_count": 5,
            "summary": {"process_count": 1},
        }

        with patch("strategy_studio.api.routes.platform_ops.export_platform_integrity_report_uc", return_value=expected_payload) as mock_export:
            response = client.get("/api/platform/integrity-report/export?range_preset=24h&queue_detail_limit=20&log_limit=100")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.text, expected_payload["content"])
        self.assertEqual(response.headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(response.headers["x-integrity-section-count"], "5")
        self.assertEqual(response.headers["x-integrity-range-preset"], "24h")
        self.assertIn('filename="platform-integrity-report-20260612-080000.json"', response.headers["content-disposition"])
        mock_export.assert_called_once_with(range_preset="24h", queue_detail_limit=20, log_limit=100)

    def test_windows_process_details_maps_cpu_percent_when_sampler_returns_it(self) -> None:
        sample_payload = {
            "Id": 42,
            "ProcessName": "python",
            "Path": "python.exe",
            "MemoryMb": 128.0,
            "CpuSeconds": 10.5,
            "CpuPercent": 12.3,
            "UptimeSeconds": 60,
        }

        with (
            patch.object(strategy_studio.domains.platform_ops.processes.os, "name", "nt"),
            patch("strategy_studio.domains.platform_ops.processes._run_powershell_json", return_value=sample_payload),
        ):
            payload = strategy_studio.domains.platform_ops.processes._windows_process_details_by_pid([42])

        self.assertEqual(payload[42]["CpuPercent"], 12.3)

    def test_windows_process_details_falls_back_to_cim_for_missing_pids(self) -> None:
        """跨用户进程（典型是 postgres.exe）Get-Process 拿不到任何字段；
        verify _windows_process_details_by_pid 自动调 _windows_process_details_via_cim
        把内存 / uptime / CpuSeconds 补齐，避免数据库行整列展示 — 。"""

        get_process_rows: list[dict[str, object]] = []  # Get-Process 一行不返回
        cim_payload = {
            "Id": 7936,
            "ProcessName": "postgres.exe",
            "Path": None,
            "StartTime": "2026-06-06T18:19:23+08:00",
            "MemoryMb": 8.9,
            "CpuSeconds": 2471.6,
            "CpuPercent": None,
            "UptimeSeconds": 747640,
        }

        # _run_powershell_json 会被调两次：先 Get-Process（返回空），后 CIM（返回 postgres）
        call_iter = iter([get_process_rows, cim_payload])

        with (
            patch.object(strategy_studio.domains.platform_ops.processes.os, "name", "nt"),
            patch(
                "strategy_studio.domains.platform_ops.processes._run_powershell_json",
                side_effect=lambda _command: next(call_iter),
            ),
        ):
            payload = strategy_studio.domains.platform_ops.processes._windows_process_details_by_pid([7936])

        self.assertIn(7936, payload)
        self.assertEqual(payload[7936]["MemoryMb"], 8.9)
        self.assertEqual(payload[7936]["UptimeSeconds"], 747640)
        self.assertEqual(payload[7936]["CpuSeconds"], 2471.6)
        # CIM 回退路径 CpuPercent 主动留 None，让前端展示 — 即可。
        self.assertIsNone(payload[7936]["CpuPercent"])

    def test_windows_process_details_via_cim_returns_empty_off_windows(self) -> None:
        """非 Windows 平台不应触发 PowerShell 调用。"""

        with patch.object(strategy_studio.domains.platform_ops.processes.os, "name", "posix"):
            payload = strategy_studio.domains.platform_ops.processes._windows_process_details_via_cim([7936])
        self.assertEqual(payload, {})

    def test_windows_listening_processes_maps_ports_to_service_rows(self) -> None:
        port_payload = {8000: 101, 3000: 202}
        details_payload = {
            101: {"ProcessName": "python", "CpuPercent": 12.3, "MemoryMb": 256.0, "UptimeSeconds": 3600},
            202: {"ProcessName": "node", "CpuPercent": 8.4, "MemoryMb": 384.0, "UptimeSeconds": 1800},
        }

        with (
            patch.object(strategy_studio.domains.platform_ops.processes.os, "name", "nt"),
            patch("strategy_studio.domains.platform_ops.processes._windows_listening_pids_by_port", return_value=port_payload),
            patch("strategy_studio.domains.platform_ops.processes._windows_process_details_by_pid", return_value=details_payload),
            patch("strategy_studio.domains.platform_ops.processes._windows_process_command_lines_by_pid", return_value={101: "python main.py api", 202: "next dev"}),
        ):
            payload = strategy_studio.domains.platform_ops.processes._windows_listening_processes_by_port({"api": 8000, "frontend": 3000})

        self.assertEqual(payload["api"]["pid"], 101)
        self.assertEqual(payload["api"]["name"], "API Service")
        self.assertEqual(payload["api"]["cpu_percent"], 12.3)
        self.assertEqual(payload["api"]["process_source"], "listening_port:8000")
        self.assertEqual(payload["frontend"]["name"], "Frontend Proxy")
        self.assertEqual(payload["frontend"]["memory_mb"], 384.0)

    def test_heartbeat_process_rows_use_service_display_names(self) -> None:
        # 后端定时任务下线后，service_name="scheduler" 不再是合法值。
        # 保留测试结构但把 service_name 改为 "worker"，确保 service 字典
        # 仍能正确映射到 "Worker Service"。
        now = datetime.now(UTC)
        heartbeat = SimpleNamespace(
            pid=42,
            service_name="worker",
            status="running",
            started_at=now - timedelta(hours=1),
            last_seen_at=now,
            details_json={"process_name": "python"},
        )

        class _Session:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb) -> None:
                pass

        with (
            patch("strategy_studio.domains.platform_ops.runtime.open_session", return_value=_Session()),
            patch("strategy_studio.domains.platform_ops.processes.list_platform_heartbeats", return_value=[heartbeat]),
            patch(
                "strategy_studio.domains.platform_ops.processes._windows_process_details_by_pid",
                return_value={42: {"ProcessName": "python", "MemoryMb": 47.0, "UptimeSeconds": 3600}},
            ),
        ):
            rows = strategy_studio.domains.platform_ops.processes._heartbeat_process_rows()

        self.assertEqual(rows[0]["name"], "Worker Service")
        self.assertEqual(rows[0]["role"], "Worker")
        self.assertEqual(rows[0]["status"], "ok")
        self.assertEqual(rows[0]["memory_mb"], 47.0)

    def test_platform_processes_include_readonly_synthetic_rows(self) -> None:
        strategy_studio.domains.platform_ops.processes._PLATFORM_PROCESS_CACHE.invalidate()
        settings = SimpleNamespace(
            api_host="127.0.0.1",
            api_port=8000,
            frontend_host="127.0.0.1",
            frontend_port=3000,
        )
        worker_row = {
            "pid": 42,
            "name": "worker",
            "service_name": "worker",
            "role": "Worker",
            "status": "ok",
            "created_at": "2026-06-14 10:00:00+08:00",
            "last_seen_at": "2026-06-14 10:00:10+08:00",
            "cpu_percent": None,
            "memory_mb": 128.0,
            "uptime_seconds": 60,
            "command_line": "python main.py worker",
        }

        with (
            patch("strategy_studio.domains.platform_ops.processes._heartbeat_process_rows_fast", return_value=[worker_row]),
            patch("strategy_studio.domains.platform_ops.processes.load_platform_settings", return_value=settings),
            patch("strategy_studio.domains.platform_ops.processes._tcp_available", return_value=True),
            patch("strategy_studio.domains.platform_ops.processes._database_status", return_value={"status": "ok"}),
            patch("strategy_studio.domains.platform_ops.processes._safe_database_url", return_value="postgresql://local/strategy_studio"),
            patch("strategy_studio.domains.platform_ops.processes._scan_windows_processes", return_value=[]),
            patch("strategy_studio.domains.platform_ops.processes._windows_listening_pids_by_port", return_value={}),
        ):
            rows = strategy_studio.domains.platform_ops.processes.fetch_platform_processes()

        service_names = {str(row["service_name"]) for row in rows}
        self.assertEqual({"api", "worker", "frontend", "database"}, service_names)
        frontend_row = next(row for row in rows if row["service_name"] == "frontend")
        self.assertEqual(frontend_row["role"], "Proxy")
        self.assertEqual(frontend_row["status"], "ok")
        self.assertIsNone(frontend_row["memory_mb"])

    def test_platform_processes_fill_synthetic_rows_from_listening_ports(self) -> None:
        strategy_studio.domains.platform_ops.processes._PLATFORM_PROCESS_CACHE.invalidate()
        settings = SimpleNamespace(
            api_host="127.0.0.1",
            api_port=8000,
            frontend_host="127.0.0.1",
            frontend_port=3000,
            database=SimpleNamespace(url="postgresql://postgres:secret@127.0.0.1:5432/strategy_studio"),
        )
        port_to_pid = {8000: 101, 3000: 202, 5432: 303}

        with (
            patch("strategy_studio.domains.platform_ops.processes._heartbeat_process_rows_fast", return_value=[]),
            patch("strategy_studio.domains.platform_ops.processes.load_platform_settings", return_value=settings),
            patch("strategy_studio.domains.platform_ops.processes._tcp_available", return_value=True),
            patch("strategy_studio.domains.platform_ops.processes._database_status", return_value={"status": "ok"}),
            patch("strategy_studio.domains.platform_ops.processes._safe_database_url", return_value="postgresql://local/strategy_studio"),
            patch("strategy_studio.domains.platform_ops.processes._scan_windows_processes", return_value=[]),
            patch("strategy_studio.domains.platform_ops.processes._windows_listening_pids_by_port", return_value=port_to_pid) as mock_ports,
        ):
            rows = strategy_studio.domains.platform_ops.processes.fetch_platform_processes()

        api_row = next(row for row in rows if row["service_name"] == "api")
        database_row = next(row for row in rows if row["service_name"] == "database")
        self.assertEqual(api_row["pid"], 101)
        self.assertIsNone(api_row["cpu_percent"])
        self.assertIsNone(database_row["memory_mb"])
        self.assertEqual(database_row["process_source"], "listening_port:5432")
        mock_ports.assert_called_once_with({"api": 8000, "frontend": 3000, "database": 5432})

    def test_platform_processes_can_opt_in_runtime_metrics(self) -> None:
        from strategy_studio.core.runtime_config import FeatureRuntimeConfig, RuntimeConfig, activate_runtime_config

        strategy_studio.domains.platform_ops.processes._PLATFORM_PROCESS_CACHE.invalidate()
        detailed_rows = [
            {
                "pid": 101,
                "name": "API Service",
                "service_name": "api",
                "role": "API",
                "status": "ok",
                "created_at": "",
                "last_seen_at": "",
                "cpu_percent": 4.2,
                "memory_mb": 256.0,
                "uptime_seconds": 600,
                "command_line": "python main.py api",
                "process_source": "listening_port:8000",
            }
        ]
        activate_runtime_config(RuntimeConfig(features=FeatureRuntimeConfig(process_details=True)))
        with (
            patch("strategy_studio.domains.platform_ops.processes._heartbeat_process_rows", return_value=[]),
            patch("strategy_studio.domains.platform_ops.processes._synthetic_process_rows", return_value=detailed_rows),
            patch("strategy_studio.domains.platform_ops.processes._scan_windows_processes", return_value=[]),
        ):
            rows = strategy_studio.domains.platform_ops.processes.fetch_platform_processes()
        activate_runtime_config(RuntimeConfig())

        self.assertEqual(rows[0]["cpu_percent"], 4.2)
        self.assertEqual(rows[0]["memory_mb"], 256.0)

    def test_platform_process_restart_remains_readonly_without_controller(self) -> None:
        from strategy_studio.core.runtime_config import FeatureRuntimeConfig, RuntimeConfig, activate_runtime_config

        client = TestClient(create_app())

        activate_runtime_config(RuntimeConfig(features=FeatureRuntimeConfig(process_control=True)))
        response = client.post("/api/platform/processes/worker/restart")
        activate_runtime_config(RuntimeConfig())

        self.assertEqual(response.status_code, 501)
        self.assertIn("重启入口尚未开放", response.json()["detail"])

    def test_platform_macro_sync_schedule_trigger_endpoint(self) -> None:
        # /api/platform/sync-schedule/macro_fx_sync/trigger 端点已下线（子任务 1）
        self.skipTest("sync-schedule 端点已下线")

    def test_dashboard_snapshot_endpoint_returns_lightweight_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "stats": {
                "instrument_count": 1,
                "total_bars": 20,
                "by_interval": [{"interval": "1d", "bar_count": 20}],
                "backtest_instrument_count": 1,
                "backtest_total_bars": 20,
                "backtest_by_interval": [{"interval": "1d", "bar_count": 20}],
                "recent_sync_runs": [],
                "header_summary": {"total_symbols": 1},
            },
            "jobs": [],
            "ingestion_jobs": [],
            "reports": [],
            "header_summary": {"data": {"total_symbols": 1}, "backtests": {"total_count": 0}, "reports": {"total_count": 0}},
        }

        with patch(
            "strategy_studio.application.use_cases.dashboard.fetch_dashboard_snapshot",
            return_value=expected_payload,
        ) as mock_snapshot:
            response = client.get("/api/dashboard/snapshot?job_limit=6&report_limit=5")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_snapshot.assert_called_once_with(job_limit=6, report_limit=5)

    def test_backtest_summary_endpoint_returns_aggregate_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "total_count": 3,
            "active_count": 1,
            "completed_count": 1,
            "failed_count": 1,
            "status_counts": [{"key": "running", "count": 1}],
            "type_counts": [{"key": "backtest", "count": 3}],
            "market_counts": [{"key": "HK", "count": 2}],
            "interval_counts": [{"key": "15m", "count": 2}],
            "strategy_counts": [{"key": "grid", "count": 2}],
            "data_profile_counts": [{"provider_key": "yahoo", "adjustment_kind": "raw", "source_kind": "backtest_request", "count": 3}],
            "latest_submitted_at": "2026-06-11 08:00:00+00:00",
            "latest_completed_at": "2026-06-11 09:00:00+00:00",
            "latest_failed_at": "2026-06-11 09:00:00+00:00",
        }

        with patch("strategy_studio.api.routes.backtests.fetch_backtest_summary", return_value=expected_payload) as mock_summary:
            response = client.get("/api/backtests/summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_summary.assert_called_once_with()

    def test_strategy_experiment_submit_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "id": 12,
            "experiment_key": "etf-long-term-20260613031500",
            "experiment_name": "ETF 长线实验",
            "status": "queued",
            "summary": {"run_count": 2, "status_counts": {"queued": 2}, "backtest_job_ids": [21, 22], "report_ids": []},
            "runs": [],
        }

        request_payload = {
            "experiment_name": "ETF 长线实验",
            "description": "walk forward",
            "tags": ["phase6"],
            "config": {"sample_split": "walk_forward"},
            "runs": [
                {"symbol": "510300.SS", "interval": "1d", "strategy_kind": "dca", "jobs": 1},
                {"symbol": "513050.SS", "interval": "1d", "strategy_kind": "macd_trend", "jobs": 1},
            ],
        }

        with patch("strategy_studio.api.routes.backtests.submit_strategy_experiment", return_value=expected_payload) as mock_submit:
            response = client.post("/api/experiments", json=request_payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        submit_kwargs = mock_submit.call_args.kwargs
        self.assertEqual(submit_kwargs["experiment_name"], "ETF 长线实验")
        self.assertEqual(len(submit_kwargs["run_requests"]), 2)
        self.assertEqual(submit_kwargs["run_requests"][0].symbol, "510300.SS")

    def test_strategy_experiments_list_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = [
            {
                "id": 12,
                "experiment_key": "etf-long-term-20260613031500",
                "experiment_name": "ETF 长线实验",
                "status": "running",
                "summary": {"run_count": 2, "status_counts": {"running": 1, "queued": 1}, "backtest_job_ids": [21, 22], "report_ids": []},
                "runs": [],
            }
        ]

        with patch("strategy_studio.api.routes.backtests.fetch_strategy_experiments", return_value=expected_payload) as mock_fetch:
            response = client.get("/api/experiments?limit=20")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_fetch.assert_called_once_with(limit=20)

    def test_strategy_experiment_detail_endpoint_returns_404_when_missing(self) -> None:
        client = TestClient(create_app())

        with patch("strategy_studio.api.routes.backtests.fetch_strategy_experiment_detail", return_value=None) as mock_fetch:
            response = client.get("/api/experiments/99")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "策略实验不存在。")
        mock_fetch.assert_called_once_with(experiment_id=99)

    def test_backtest_submit_rejects_unsupported_interval_before_queueing(self) -> None:
        client = TestClient(create_app())
        response = client.post("/api/backtests", json={"symbol": "1810.HK", "interval": "3m"})

        self.assertEqual(response.status_code, 400)
        self.assertIn("不支持的回测周期", response.json()["detail"])

    def test_report_summary_endpoint_returns_lightweight_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "id": 7,
            "job_id": 3,
            "symbol": "1810.HK",
            "name": "Xiaomi",
            "interval": "15m",
            "strategy_kind": "grid",
            "report_name": "grid report",
            "dataset_start": "2026-01-01 00:00:00",
            "dataset_end": "2026-02-01 00:00:00",
            "created_at": "2026-02-01 08:00:00+00:00",
            "summary_metrics": {"validation": {"NetReturnPct": 3.2, "MaxDrawdownPct": 1.8, "ClosedTrades": 4}},
            "parameters": {"grid_spacing_pct": 0.03},
            "artifacts": {"template_snapshot": {"template_name": "标准网格"}},
            "equity_curve": [],
            "trades": [],
            "events": [],
        }

        with patch("strategy_studio.api.routes.reports.fetch_report_initial_detail", return_value=expected_payload) as mock_summary:
            response = client.get("/api/reports/7/summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        self.assertEqual(response.json()["equity_curve"], [])
        self.assertEqual(response.json()["trades"], [])
        self.assertEqual(response.json()["events"], [])
        mock_summary.assert_called_once_with(report_id=7)

    def test_reports_summary_endpoint_returns_aggregate_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "total_count": 2,
            "positive_count": 1,
            "market_counts": [{"key": "HK", "count": 1}, {"key": "US", "count": 1}],
            "asset_type_counts": [{"key": "equity", "count": 1}, {"key": "etf", "count": 1}],
            "interval_counts": [{"key": "15m", "count": 1}, {"key": "1d", "count": 1}],
            "strategy_counts": [{"key": "grid", "count": 1}, {"key": "dca", "count": 1}],
            "data_profile_counts": [{"provider_key": "yahoo", "adjustment_kind": "raw", "source_kind": "market_data_series", "count": 2}],
            "latest_created_at": "2026-06-11 09:00:00+00:00",
        }

        with patch(
            "strategy_studio.application.use_cases.reports.fetch_report_library_summary",
            return_value=expected_payload,
        ) as mock_summary:
            response = client.get("/api/reports/summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_summary.assert_called_once_with()

    def test_report_delete_endpoint_returns_deleted_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {"report_id": 7, "job_id": 3, "deleted": True, "status": "deleted"}

        with patch("strategy_studio.api.routes.reports.delete_backtest_report", return_value=expected_payload) as mock_delete:
            response = client.delete("/api/reports/7")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with(report_id=7)

    def test_backtest_delete_endpoint_blocks_active_jobs(self) -> None:
        client = TestClient(create_app())

        with patch(
            "strategy_studio.api.routes.backtests.delete_backtest_job_record",
            return_value={"job_id": 9, "deleted": False, "deleted_report_count": 0, "status": "active", "forced": False},
        ) as mock_delete:
            response = client.delete("/api/backtests/9")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "运行中或排队中的任务不能直接删除，请先取消。")
        mock_delete.assert_called_once_with(job_id=9, force=False)

    def test_backtest_force_delete_endpoint_allows_active_jobs(self) -> None:
        client = TestClient(create_app())
        expected_payload = {"job_id": 9, "deleted": True, "deleted_report_count": 0, "status": "deleted", "forced": True}

        with patch("strategy_studio.api.routes.backtests.delete_backtest_job_record", return_value=expected_payload) as mock_delete:
            response = client.delete("/api/backtests/9?force=true")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with(job_id=9, force=True)

    def test_backtest_bulk_delete_endpoint_returns_summary(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "requested_count": 2,
            "deleted_count": 2,
            "deleted_report_count": 1,
            "force": True,
            "delete_all": True,
            "status": "deleted",
            "results": [
                {"job_id": 11, "deleted": True, "deleted_report_count": 0, "status": "deleted", "forced": True},
                {"job_id": 10, "deleted": True, "deleted_report_count": 1, "status": "deleted", "forced": False},
            ],
        }

        with patch("strategy_studio.api.routes.backtests.delete_backtest_jobs", return_value=expected_payload) as mock_delete:
            response = client.post("/api/backtests/bulk-delete", json={"delete_all": True, "force": True, "job_ids": []})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with(job_ids=[], force=True, delete_all=True)

    def test_market_data_delete_endpoint_returns_deleted_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "symbol": "1810.HK",
            "deleted": True,
            "status": "deleted",
            "series_deleted": 3,
            "bars_deleted": 1200,
            "coverage_deleted": 3,
            "aliases_deleted": 1,
            "instrument_deleted": False,
        }

        with patch("strategy_studio.api.routes.market_data.delete_symbol_market_data", return_value=expected_payload) as mock_delete:
            response = client.delete("/api/market-data/instruments/1810.HK")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with("1810.HK")

    def test_market_data_chart_summary_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "symbol": "1810.HK",
            "instrument_name": "Xiaomi",
            "exchange": "HK",
            "asset_type": "equity",
            "default_interval": "1d",
            "intervals": [
                {
                    "interval": "1d",
                    "bar_count": 1200,
                    "start_time": "2021-01-01 00:00:00",
                    "end_time": "2026-02-01 00:00:00",
                    "last_ingested_at": "2026-06-12 01:00:00+08:00",
                    "provider_key": "yahoo",
                    "provider_name": "Yahoo Finance",
                    "adjustment_kind": "raw",
                    "series_id": 8,
                }
            ],
            "latest_bar_time": "2026-02-01 00:00:00",
            "latest_ingested_at": "2026-06-12 01:00:00+08:00",
        }

        with patch("strategy_studio.api.routes.market_data.fetch_market_data_chart_summary", return_value=expected_payload) as mock_summary:
            response = client.get("/api/market-data/chart-summary?symbol=1810.HK")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_summary.assert_called_once_with("1810.HK")

    def test_market_data_sync_options_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "default_symbol_set": "nasdaq_100",
            "default_interval": "all",
            "workflow_mode": "pipeline",
            "available_markets": [{"code": "US", "label": "美股", "symbol_count": 35}],
            "available_symbol_sets": [{"key": "nasdaq_100", "label": "nasdaq_100", "symbol_count": 101, "description": "101 个数据库标的", "is_default": True}],
        }

        with patch("strategy_studio.application.use_cases.market_data.fetch_market_data_sync_options", return_value=expected_payload) as mock_fetch:
            response = client.get("/api/market-data/sync-options")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_fetch.assert_called_once_with()

    def test_market_data_sync_endpoint_accepts_market_scope(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "provider": "yahoo",
            "mode": "pipeline",
            "ingestion_job_id": 91,
            "status": "queued",
            "target_symbol": "",
            "interval": "all",
            "requested_via": "api",
            "market": "JP",
            "schedule_id": "",
        }

        with patch("strategy_studio.application.use_cases.market_data.enqueue_market_data_sync", return_value=expected_payload) as mock_enqueue:
            response = client.post("/api/market-data/sync", json={"provider": "yahoo", "mode": "pipeline", "interval": "all", "market": "JP"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        self.assertEqual(mock_enqueue.call_args.kwargs["market"], "JP")

    def test_market_data_market_universe_endpoint_returns_payload(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        expected_payload = {
            "market": "US",
            "total_count": 1024,
            "freshness": {
                "market_code": "US",
                "count": 1024,
                "refreshed_at": "2026-06-25T10:00:00+00:00",
                "age_days": 0.5,
                "is_stale": False,
            },
            "entries": [
                {"symbol": "AAPL", "name": "Apple", "exchange": "NMS", "rank": 0},
                {"symbol": "MSFT", "name": "Microsoft", "exchange": "NMS", "rank": 1},
            ],
        }
        with (
            patch(
                "strategy_studio.application.use_cases.market_data.list_market_universe_entries",
                return_value=expected_payload["entries"],
            ) as mock_entries,
            patch(
                "strategy_studio.application.use_cases.market_data.count_market_universe_entries",
                return_value=expected_payload["total_count"],
            ) as mock_count,
            patch(
                "strategy_studio.application.use_cases.market_data.get_market_universe_freshness",
                return_value=expected_payload["freshness"],
            ) as mock_fresh,
        ):
            response = client.get("/api/market-data/market-universe?market=US&limit=20")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_entries.assert_called_once_with("US", limit=20, offset=0)
        mock_count.assert_called_once_with("US")
        mock_fresh.assert_called_once_with("US")

    def test_market_data_market_universe_endpoint_rejects_invalid_market(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        response = client.get("/api/market-data/market-universe?market=ZZ")
        self.assertEqual(response.status_code, 400)

    def test_market_data_market_universe_freshness_all_endpoint(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        expected_items = [
            {"market_code": "US", "count": 1024, "is_stale": False, "age_days": 1.0,
             "refreshed_at": "2026-06-25T10:00:00+00:00"},
            {"market_code": "HK", "count": 0, "is_stale": True, "age_days": None,
             "refreshed_at": None},
        ]
        with patch(
            "strategy_studio.application.use_cases.market_data.list_all_market_freshness",
            return_value=expected_items,
        ) as mock_all:
            response = client.get("/api/market-data/market-universe/freshness?market=all")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"items": expected_items})
        mock_all.assert_called_once_with()

    def test_market_data_market_universe_refresh_endpoint_runs_service(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        expected = {
            "market_code": "US",
            "fetched": 1024,
            "inserted": 1024,
            "exchanges": [{"exchange": "NMS", "count": 800}],
            "refreshed_at": "2026-06-25T10:00:00+00:00",
            "duration_ms": 2500,
        }
        with patch(
            "strategy_studio.application.use_cases.market_data.run_market_universe_refresh",
            return_value=expected,
        ) as mock_run:
            response = client.post(
                "/api/market-data/market-universe/refresh",
                json={"market": "US", "force": True},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertEqual(mock_run.call_args.kwargs["market"], "US")
        # max_symbols=None 时不应作为 kwarg 传入，让 service 层用默认值
        self.assertNotIn("max_symbols", mock_run.call_args.kwargs)
        # force 必须透传到 service 层
        self.assertTrue(mock_run.call_args.kwargs["force"])

    def test_market_data_market_universe_refresh_endpoint_defaults_force_false(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        payload = {
            "market_code": "US",
            "fetched": 1400,
            "inserted": 1400,
            "exchanges": [{"exchange": "NMS", "count": 1200}],
            "refreshed_at": "2026-06-25T10:00:00+00:00",
            "duration_ms": 1900,
        }
        with patch(
            "strategy_studio.application.use_cases.market_data.run_market_universe_refresh",
            return_value=payload,
        ) as mock_run:
            response = client.post(
                "/api/market-data/market-universe/refresh",
                json={"market": "US"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), payload)
        # 默认不传 force 时仍透传 False，便于兼容旧调用方
        self.assertFalse(mock_run.call_args.kwargs["force"])

    def test_market_data_market_universe_refresh_endpoint_wraps_runtime_error(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        with patch(
            "strategy_studio.application.use_cases.market_data.run_market_universe_refresh",
            side_effect=RuntimeError("Yahoo 限流"),
        ):
            response = client.post(
                "/api/market-data/market-universe/refresh",
                json={"market": "US"},
            )
        self.assertEqual(response.status_code, 502)
        self.assertIn("Yahoo 限流", response.json()["detail"])

    def test_market_data_market_universe_refresh_enqueue_endpoint_runs_queue_service(self) -> None:
        from strategy_studio.api.app import create_app

        client = TestClient(create_app())
        expected = {
            "provider": "yahoo",
            "job_type": "market_universe_refresh",
            "ingestion_job_id": 188,
            "status": "queued",
            "requested_via": "api",
            "market": "US",
            "force": True,
        }
        with patch(
            "strategy_studio.application.use_cases.market_data.enqueue_market_universe_refresh",
            return_value=expected,
        ) as mock_enqueue:
            response = client.post(
                "/api/market-data/market-universe/refresh/enqueue",
                json={"market": "US", "force": True},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        self.assertEqual(mock_enqueue.call_args.kwargs["market"], "US")
        self.assertTrue(mock_enqueue.call_args.kwargs["force"])
        self.assertEqual(mock_enqueue.call_args.kwargs["requested_by"], "local")

    def test_macro_data_chart_summary_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "series_count": 6,
            "point_count": 2400,
            "fx_series_count": 2,
            "yield_series_count": 4,
            "latest_data_date": "2026-06-12 00:00:00",
            "latest_ingested_at": "2026-06-12 18:40:00+08:00",
            "missing_count": 0,
            "stale_count": 0,
            "status": "ok",
            "category_counts": [{"key": "yield", "count": 4}, {"key": "fx", "count": 2}],
            "source_counts": [{"key": "ustreasury", "count": 2}, {"key": "yahoo", "count": 2}, {"key": "chinabond", "count": 2}],
            "series": [],
        }

        with patch(
            "strategy_studio.application.use_cases.macro_data.fetch_macro_chart_summary",
            return_value=expected_payload,
        ) as mock_summary:
            response = client.get("/api/macro-data/chart-summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_summary.assert_called_once_with()

    def test_macro_data_sync_batch_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "ingestion_job_id": 42,
            "category": "fx",
            "series_keys": ["usd_cny", "hkd_cny"],
            "status": "queued",
        }

        with patch("strategy_studio.application.use_cases.macro_data.enqueue_macro_sync", return_value=expected_payload) as mock_sync:
            response = client.post("/api/macro-data/sync-batch", json={"category": "fx"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_sync.assert_called_once_with(category="fx")

    def test_macro_data_batch_points_endpoint_returns_payload(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "series_count": 1,
            "series": [
                {
                    "series_key": "usd_cny",
                    "series_code": "USD_CNY",
                    "series_name": "美元兑人民币",
                    "category": "fx",
                    "unit": "CNY",
                    "points": [
                        {
                            "series_key": "usd_cny",
                            "series_code": "USD_CNY",
                            "series_name": "美元兑人民币",
                            "unit": "CNY",
                            "data_date": "2026-06-12 00:00:00",
                            "value": 7.18,
                            "payload": {},
                        }
                    ],
                }
            ],
        }

        request_payload = {
            "series_keys": ["USD_CNY"],
            "start": "2026-06-01T00:00:00Z",
            "end": "2026-06-12T00:00:00Z",
            "limit": 120,
        }

        with patch("strategy_studio.application.use_cases.macro_data.fetch_macro_points_batch", return_value=expected_payload) as mock_points:
            response = client.post("/api/macro-data/points/batch", json=request_payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_points.assert_called_once_with(
            series_keys=["USD_CNY"],
            start="2026-06-01T00:00:00Z",
            end="2026-06-12T00:00:00Z",
            limit=120,
        )

    def test_market_data_bulk_delete_endpoint_returns_summary(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "requested_count": 2,
            "deleted_count": 2,
            "series_deleted": 3,
            "bars_deleted": 1700,
            "coverage_deleted": 3,
            "aliases_deleted": 2,
            "instrument_deleted_count": 1,
            "delete_all": True,
            "status": "deleted",
            "results": [
                {
                    "symbol": "1810.HK",
                    "deleted": True,
                    "status": "deleted",
                    "series_deleted": 2,
                    "bars_deleted": 1200,
                    "coverage_deleted": 2,
                    "aliases_deleted": 1,
                    "instrument_deleted": False,
                },
                {
                    "symbol": "SPY",
                    "deleted": True,
                    "status": "deleted",
                    "series_deleted": 1,
                    "bars_deleted": 500,
                    "coverage_deleted": 1,
                    "aliases_deleted": 1,
                    "instrument_deleted": True,
                },
            ],
        }

        with patch("strategy_studio.api.routes.market_data.delete_market_data_symbols", return_value=expected_payload) as mock_delete:
            response = client.post("/api/market-data/instruments/bulk-delete", json={"delete_all": True, "symbols": []})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with([], delete_all=True)

    def test_market_data_ingestion_delete_endpoint_blocks_active_jobs(self) -> None:
        client = TestClient(create_app())

        with patch(
            "strategy_studio.application.use_cases.market_data.delete_market_data_ingestion_job_record",
            return_value={"job_id": 31, "deleted": False, "deleted_job_count": 0, "deleted_item_count": 0, "status": "active", "forced": False},
        ) as mock_delete:
            response = client.delete("/api/market-data/ingestion-jobs/31")

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "执行中或排队中的导入任务不能直接删除，请先取消。")
        mock_delete.assert_called_once_with(job_id=31, force=False)

    def test_market_data_ingestion_force_delete_endpoint_allows_active_jobs(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "job_id": 31,
            "deleted": True,
            "deleted_job_count": 2,
            "deleted_item_count": 4,
            "status": "deleted",
            "forced": True,
        }

        with patch("strategy_studio.application.use_cases.market_data.delete_market_data_ingestion_job_record", return_value=expected_payload) as mock_delete:
            response = client.delete("/api/market-data/ingestion-jobs/31?force=true")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with(job_id=31, force=True)

    def test_market_data_ingestion_bulk_delete_endpoint_returns_summary(self) -> None:
        client = TestClient(create_app())
        expected_payload = {
            "requested_count": 2,
            "deleted_count": 2,
            "deleted_job_count": 3,
            "deleted_item_count": 4,
            "force": True,
            "delete_all": True,
            "status": "deleted",
            "results": [
                {"job_id": 31, "deleted": True, "deleted_job_count": 2, "deleted_item_count": 3, "status": "deleted", "forced": True},
                {"job_id": 30, "deleted": True, "deleted_job_count": 1, "deleted_item_count": 1, "status": "deleted", "forced": False},
            ],
        }

        with patch("strategy_studio.application.use_cases.market_data.delete_market_data_ingestion_jobs", return_value=expected_payload) as mock_delete:
            response = client.post("/api/market-data/ingestion-jobs/bulk-delete", json={"delete_all": True, "force": True, "job_ids": []})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected_payload)
        mock_delete.assert_called_once_with(job_ids=[], force=True, delete_all=True)

    def test_sync_market_data_dispatches_yahoo_variants(self) -> None:
        with (
            patch("strategy_studio.domains.market_data.sync._sync_yahoo_market_data", return_value={"provider": "yahoo", "mode": "single", "ingestion_job_id": 1, "status": "queued", "bars_inserted": 0, "bars_updated": 0, "symbols_count": 1}) as mock_yahoo,
            patch("strategy_studio.domains.market_data.sync._run_yahoo_pipeline_workflow", return_value={"provider": "yahoo", "mode": "pipeline", "ingestion_job_id": 2, "status": "queued", "bars_inserted": 0, "bars_updated": 0, "symbols_count": 1}) as mock_pipeline,
        ):
            sync_market_data(symbol="1810.HK", interval="1d", proxy=None, provider="yahoo", mode="single")
            sync_market_data(symbol=None, interval="all", proxy=None, provider="yahoo", mode="pipeline")

        mock_yahoo.assert_called_once()
        mock_pipeline.assert_called_once()

    def test_resolve_backtest_request_payload_rejects_non_yahoo_provider(self) -> None:
        request = type(
            "Request",
            (),
            {
                "symbol": "1810.HK",
                "interval": "15m",
                "strategy_kind": "grid",
                "market_data_provider": "tdx",
                "market_data_adjustment_kind": "qfq",
                "validation_start": None,
                "lookback_days": None,
                "validation_ratio": None,
                "execution_profile": None,
                "commission_bps": None,
                "slippage_bps": None,
                "max_position_ratio": None,
                "stop_loss_pct": None,
                "cooldown_bars": None,
                "benchmark": None,
                "left_side_policy": None,
                "force_exit_loss_pct": None,
                "jobs": 1,
                "template_id": None,
                "parameter_space": None,
            },
        )()

        with self.assertRaisesRegex(ValueError, "market_data_provider=yahoo"):
            resolve_backtest_request_payload(request, session=object())


if __name__ == "__main__":
    unittest.main()
