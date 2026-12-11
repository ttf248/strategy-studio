from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import time
import unittest
from unittest.mock import patch

import pandas as pd

from strategy_studio.domains.market_data import service, sync, yahoo_sync, pipeline, job_lifecycle, job_summary
from strategy_studio.domains.market_data.adapters.yahoo import YahooDownloadError
from strategy_studio.domains.market_data.runtime_config import (
    MarketDataRuntimeConfig,
    clear_market_data_runtime_config_cache,
    load_market_data_runtime_config,
    market_data_runtime_config_from_summary,
)
from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config


class _SessionContext(AbstractContextManager):
    def __init__(self, session: object) -> None:
        self.session = session

    def __enter__(self) -> object:
        return self.session

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


def _managed_session_factory(session: object):
    """返回一个工厂函数，每次调用创建新的 _SessionContext。"""
    def _factory():
        return _SessionContext(session)
    return _factory


class _ScalarResultDouble:
    def __init__(self, rows: list[object]) -> None:
        self.rows = list(rows)

    def all(self) -> list[object]:
        return list(self.rows)

    def __iter__(self):
        return iter(self.rows)


_DERIVATIVE_PROGRESS_EVENTS: list[dict[str, object]] = []


def _capture_derivative_progress(_symbol: str, _done: int, _total: int, details: dict[str, object]) -> None:
    _DERIVATIVE_PROGRESS_EVENTS.append(dict(details))


def _recalculate_derivatives_with_progress(series_id: int, **kwargs: object) -> dict[str, object]:
    _DERIVATIVE_PROGRESS_EVENTS.clear()
    frame = kwargs.get("market_data_frame")
    assert series_id == 5001
    assert isinstance(frame, pd.DataFrame)
    assert len(frame) == 1
    on_progress = kwargs.get("on_progress")
    assert callable(on_progress)
    on_progress(
        {
            "kind": "signal",
            "key": "volume_breakout_20",
            "display_name": "放量突破",
            "index": 1,
            "total": 7,
        }
    )
    return {
        "status": "succeeded",
        "series_id": 5001,
        "rows_upserted": 12,
        "indicator_calculation": {"rows_upserted": 10},
        "signal_calculation": {"points_upserted": 2, "events_upserted": 0},
        "timing": {"frame_seconds": 0.0, "indicator_seconds": 0.2, "signal_seconds": 0.3},
        "frame_source": "memory_cache",
        "frame_rows": 1,
    }


class _SessionDouble:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.job_rows: list[object] = []
        self.market_data_symbols: list[str] = []
        self.scalar_batches: list[list[object]] = []
        self.registry: dict[tuple[type[object], int], object] = {}

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def register(self, row: object) -> object:
        row_id = getattr(row, "id", None)
        if isinstance(row_id, int):
            self.registry[(type(row), row_id)] = row
        return row

    def get(self, model: type[object], row_id: int) -> object | None:
        return self.registry.get((model, row_id))

    def scalar(self, _statement):
        return None

    def scalars(self, _statement) -> object:
        if self.scalar_batches:
            rows = self.scalar_batches.pop(0)
            return _ScalarResultDouble(list(rows))
        rows = self.job_rows or self.market_data_symbols
        return _ScalarResultDouble(list(rows))


class _ExpiringQueueJob:
    """模拟 SQLAlchemy commit 后属性过期，防止 Worker 把 ORM 对象带出会话。"""

    _guarded_fields = {
        "id",
        "parent_job_id",
        "job_type",
        "workflow_type",
        "requested_via",
        "target_scope_json",
        "options_json",
    }

    def __init__(self) -> None:
        self.id = 20419
        self.parent_job_id = None
        self.job_type = "yahoo_pipeline_request"
        self.workflow_type = "pipeline"
        self.requested_via = "cli-task"
        self.target_scope_json = {"symbol": "SPY", "interval": "all", "provider": "yahoo", "mode": "pipeline"}
        self.options_json = {"force": False}
        self.summary_json = {}
        self.status = "running"
        self.started_at = None
        self._expired = False

    def __getattribute__(self, name: str):
        if name in object.__getattribute__(self, "_guarded_fields") and object.__getattribute__(self, "_expired"):
            raise AssertionError(f"commit 后不应再访问队列任务 ORM 字段：{name}")
        return object.__getattribute__(self, name)


class _ExpiringSession(_SessionDouble):
    def __init__(self, job: _ExpiringQueueJob) -> None:
        super().__init__()
        self.job = job

    def commit(self) -> None:
        super().commit()
        self.job._expired = True


class MarketDataServiceTests(unittest.TestCase):
    def setUp(self):
        # 本文件隔离服务编排；实际来源锁由 test_derivative_source_versions 覆盖。
        for target in ("strategy_studio.persistence.repositories.market_data.lock_series_for_raw_write",
                       "strategy_studio.domains.market_data.derivative_batches.lock_derivative_sources"):
            mock = patch(target, side_effect=(lambda session, series: setattr(series, "content_revision", 1)) if target.endswith("lock_series_for_raw_write") else None)
            mock.start()
            self.addCleanup(mock.stop)

    def tearDown(self) -> None:
        clear_market_data_runtime_config_cache()

    def test_yahoo_pipeline_skips_download_but_recalculates_derivatives_for_processed_symbols(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=909,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
                workflow_type="",
            )
        )
        specs = [
            SimpleNamespace(symbol="SPY", name="SPDR S&P 500 ETF"),
            SimpleNamespace(symbol="QQQ", name="Invesco QQQ"),
        ]

        with (
            patch("strategy_studio.domains.market_data.pipeline.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.pipeline.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.pipeline._resolve_yahoo_targets", return_value=specs),
            patch("strategy_studio.domains.market_data.pipeline.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
            patch("strategy_studio.domains.market_data.pipeline.list_already_processed_entities", return_value={"SPY", "QQQ"}) as mock_processed,
            patch("strategy_studio.domains.market_data.pipeline.create_data_ingestion_job", return_value=job),
            patch(
                "strategy_studio.domains.market_data.pipeline.create_data_ingestion_job_item",
                side_effect=lambda *args, **kwargs: SimpleNamespace(status="queued"),
            ),
            patch("strategy_studio.domains.market_data.pipeline._sync_yahoo_market_data") as mock_sync_child,
            patch(
                "strategy_studio.domains.market_data.pipeline.recalculate_all_derivatives_for_symbol",
                return_value={"status": "succeeded"},
            ) as mock_recalculate,
        ):
            payload = pipeline._run_yahoo_pipeline_workflow(
                symbol=None,
                symbol_set=None,
                market="US",
                interval="all",
                proxy=None,
                limit=2,
                force=False,
                requested_via="api",
                skip_derivative_calculation=False,
            )

        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["symbols_download_skipped_by_watermark"], 2)
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(job.summary_json["symbols_download_skipped_by_watermark"], 2)
        self.assertEqual(
            mock_processed.call_args.kwargs["summary_matches"],
            {"requested_interval": "1d"},
        )
        mock_sync_child.assert_not_called()
        self.assertEqual(mock_recalculate.call_count, 2)

    def test_execute_next_market_data_job_uses_snapshot_after_commit(self) -> None:
        job = _ExpiringQueueJob()
        session = _ExpiringSession(job)

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.sync.claim_next_queued_ingestion_job", return_value=job),
            patch(
                "strategy_studio.domains.market_data.sync.sync_market_data",
                return_value={"status": "completed", "workflow_results": [{"step": "daily"}]},
            ) as mock_sync,
            patch("strategy_studio.domains.market_data.sync._finalize_enqueued_market_data_job_success") as mock_success,
            patch("strategy_studio.domains.market_data.sync._finalize_enqueued_market_data_job_failure") as mock_failure,
        ):
            executed_job_id = sync.execute_next_market_data_job(worker_name="work-child-0")

        self.assertEqual(executed_job_id, 20419)
        self.assertEqual(mock_sync.call_args.kwargs["mode"], "pipeline")
        mock_success.assert_called_once()
        mock_failure.assert_not_called()

    def test_reconcile_stale_market_data_runtime_closes_stale_job_and_run(self) -> None:
        session = _SessionDouble()
        started_at = datetime(2026, 6, 10, 10, 0, tzinfo=UTC)
        now = datetime(2026, 6, 10, 16, 30, tzinfo=UTC)
        stale_job = SimpleNamespace(
            id=121,
            status="running",
            completed_at=None,
            started_at=started_at,
            targets_total=121,
            targets_completed=120,
            rows_inserted=119,
            rows_updated=443064,
            error_count=1,
            error_message="",
            summary_json={},
        )
        stale_job_items = [
            SimpleNamespace(status="succeeded", stage="completed", error_message="", completed_at=now),
            SimpleNamespace(status="failed", stage="failed", error_message="Yahoo 返回空数据", completed_at=now),
            SimpleNamespace(status="running", stage="download", error_message="", completed_at=None),
        ]
        session.scalar_batches = [
            [stale_job],
            stale_job_items,
        ]

        with patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)):
            payload = job_lifecycle.reconcile_stale_market_data_runtime(now=now)

        self.assertEqual(payload["stale_ingestion_jobs"], 1)
        self.assertEqual(payload["stale_ingestion_items"], 1)
        self.assertEqual(stale_job.status, "partially_failed")
        self.assertEqual(stale_job.targets_completed, 3)
        self.assertEqual(stale_job.error_count, 2)
        self.assertEqual(stale_job_items[-1].status, "failed")
        self.assertTrue(stale_job_items[-1].error_message.startswith("任务已连续运行约"))
        self.assertEqual(session.commits, 1)

    def test_fetch_market_data_page_summary_reconciles_stale_runtime_before_query(self) -> None:
        session = _SessionDouble()
        expected_summary = {"instrument_count": 1, "provider_summaries": [], "recent_ingestion_jobs": []}

        with (
            patch("strategy_studio.domains.market_data.service.reconcile_stale_market_data_runtime") as mock_reconcile,
            patch(
                "strategy_studio.domains.macro_data.service.fetch_macro_chart_summary",
                return_value={
                    "series_count": 0,
                    "point_count": 0,
                    "fx_series_count": 0,
                    "yield_series_count": 0,
                    "latest_data_date": "",
                    "latest_ingested_at": "",
                    "missing_count": 0,
                    "stale_count": 0,
                    "status": "ok",
                    "category_counts": [],
                    "source_counts": [],
                },
            ),
            patch("strategy_studio.domains.market_data.service.open_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.service.get_market_data_page_summary", return_value=expected_summary),
            patch("strategy_studio.domains.market_data.service.list_instrument_coverages", return_value=[]),
            patch("strategy_studio.domains.market_data.service.list_market_universe_counts", return_value=[]),
            patch("strategy_studio.domains.market_data.service.list_recent_ingestion_jobs", return_value=[]),
        ):
            payload = service.fetch_market_data_page_summary()

        mock_reconcile.assert_called_once_with()
        self.assertIn("header_summary", payload)
        self.assertIn("management_overview", payload)

    def test_fetch_dashboard_market_data_summary_uses_narrow_coverage_projection(self) -> None:
        session = _SessionDouble()
        expected_summary = {"instrument_count": 1, "provider_summaries": [], "recent_ingestion_jobs": []}
        projected_rows = [
            {
                "symbol": "AAA.US",
                "exchange": "US",
                "interval": "1d",
                "bar_count": 100,
                "start_time": "2026-01-01 00:00:00",
                "end_time": "2026-10-27 00:00:00",
            }
        ]
        service.invalidate_market_data_page_summary_cache()
        try:
            with (
                patch("strategy_studio.domains.market_data.service._reconcile_market_data_runtime_if_due"),
                patch(
                    "strategy_studio.domains.macro_data.service.fetch_macro_chart_summary",
                    return_value={"series_count": 0, "point_count": 0, "status": "ok"},
                ),
                patch("strategy_studio.domains.market_data.service.open_session", return_value=_SessionContext(session)),
                patch(
                    "strategy_studio.domains.market_data.service.get_market_data_page_summary",
                    return_value=expected_summary,
                ),
                patch(
                    "strategy_studio.domains.market_data.service.list_market_data_summary_coverages",
                    return_value=projected_rows,
                ) as projected,
                patch("strategy_studio.domains.market_data.service.list_instrument_coverages", side_effect=AssertionError),
                patch("strategy_studio.domains.market_data.service.list_market_universe_counts", return_value=[]),
                patch("strategy_studio.domains.market_data.service.list_recent_ingestion_jobs", return_value=[]),
            ):
                payload = service.fetch_dashboard_market_data_summary()

            self.assertEqual(payload["coverages"], [])
            self.assertEqual(payload["header_summary"]["total_symbols"], 1)
            self.assertEqual(payload["management_overview"]["price_summary"]["total_symbols"], 1)
            projected.assert_called_once_with(session)
        finally:
            service.invalidate_market_data_page_summary_cache()

    def test_fetch_market_tickers_uses_20_day_average_volume_defaults(self) -> None:
        session = _SessionDouble()
        expected_rows = {
            "items": [
                {
                    "symbol": "SPY",
                    "market": "US",
                    "avg_volume_20d": 12000000.0,
                    "sample_size": 20,
                }
            ],
            "total_count": 1,
            "page": 1,
            "page_size": 10,
        }

        with (
            patch("strategy_studio.domains.market_data.service.open_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.service.list_market_tickers", return_value=expected_rows) as mock_list,
        ):
            payload = service.fetch_market_tickers("US")

        self.assertEqual(payload, expected_rows)
        mock_list.assert_called_once_with(session, market="US", interval="1d", lookback=20, page=1, page_size=10)

    def test_fetch_instruments_cache_single_flights_concurrent_reads_and_invalidates(self) -> None:
        session = _SessionDouble()
        payload = [{"symbol": "AAA", "intervals": ["1d"], "last_end_time": "2026-10-28 00:00:00"}]
        refreshed_payload = [{"symbol": "BBB", "intervals": ["1d"], "last_end_time": "2026-10-28 00:00:00"}]
        list_calls: list[object] = []

        def load_instruments(current_session: object) -> list[dict[str, object]]:
            list_calls.append(current_session)
            if len(list_calls) == 1:
                time.sleep(0.02)
                return payload
            return refreshed_payload

        service.invalidate_market_data_page_summary_cache()
        try:
            with (
                patch(
                    "strategy_studio.domains.market_data.service.open_session",
                    side_effect=_managed_session_factory(session),
                ),
                patch(
                    "strategy_studio.domains.market_data.service.list_instruments",
                    side_effect=load_instruments,
                ),
            ):
                barrier = Barrier(8)

                def fetch_concurrently() -> list[dict[str, object]]:
                    barrier.wait()
                    return service.fetch_instruments()

                with ThreadPoolExecutor(max_workers=8) as executor:
                    responses = list(executor.map(lambda _index: fetch_concurrently(), range(8)))

                self.assertTrue(all(response is payload for response in responses))
                self.assertEqual(list_calls, [session])

                service.invalidate_market_data_page_summary_cache()
                updated = service.fetch_instruments()

            self.assertIs(updated, refreshed_payload)
            self.assertEqual(list_calls, [session, session])
        finally:
            service.invalidate_market_data_page_summary_cache()

    def test_fetch_price_bars_cache_single_flights_uses_full_key_and_invalidates(self) -> None:
        session = _SessionDouble()
        payload = [{"symbol": "AAA", "interval": "1d", "bar_time": "2026-10-28 00:00:00", "close": 10.0}]
        refreshed_payload = [{"symbol": "AAA", "interval": "1d", "bar_time": "2026-10-28 00:00:00", "close": 11.0}]
        base = {"symbol": "AAA", "interval": "1d", "start": None, "end": None, "limit": 2}
        calls: list[dict[str, object]] = []

        def load_bars(_current_session: object, **kwargs: object) -> list[dict[str, object]]:
            calls.append(kwargs)
            if kwargs == base:
                if sum(call == base for call in calls) == 1:
                    time.sleep(0.02)
                    return payload
                return refreshed_payload
            return [{**payload[0], "symbol": str(kwargs["symbol"]), "interval": str(kwargs["interval"])}]

        service.invalidate_market_data_page_summary_cache()
        try:
            with (
                patch(
                    "strategy_studio.domains.market_data.service.open_session",
                    side_effect=_managed_session_factory(session),
                ),
                patch(
                    "strategy_studio.domains.market_data.service.list_price_bars",
                    side_effect=load_bars,
                ),
            ):
                barrier = Barrier(8)

                def fetch_concurrently() -> list[dict[str, object]]:
                    barrier.wait()
                    return service.fetch_price_bars(**base)

                with ThreadPoolExecutor(max_workers=8) as executor:
                    responses = list(executor.map(lambda _index: fetch_concurrently(), range(8)))

                self.assertTrue(all(response is payload for response in responses))
                self.assertEqual(sum(call == base for call in calls), 1)

                variants = (
                    {"symbol": "BBB"},
                    {"interval": "1wk"},
                    {"start": "2024-01-01"},
                    {"end": "2024-12-31"},
                    {"limit": 3},
                )
                for variant in variants:
                    service.fetch_price_bars(**{**base, **variant})
                self.assertEqual(len(calls), 6)

                service.invalidate_market_data_page_summary_cache()
                updated = service.fetch_price_bars(**base)

            self.assertIs(updated, refreshed_payload)
            self.assertEqual(len(calls), 7)
        finally:
            service.invalidate_market_data_page_summary_cache()

    def test_fetch_price_bars_cache_invalidation_does_not_reinsert_inflight_stale_result(self) -> None:
        session = _SessionDouble()
        stale_payload = [{"symbol": "AAA", "interval": "1d", "close": 10.0}]
        fresh_payload = [{"symbol": "AAA", "interval": "1d", "close": 11.0}]
        load_started = Event()
        release_stale_load = Event()
        load_calls = 0

        def load_bars(_current_session: object, **_kwargs: object) -> list[dict[str, object]]:
            nonlocal load_calls
            load_calls += 1
            if load_calls == 1:
                load_started.set()
                if not release_stale_load.wait(timeout=5):
                    raise TimeoutError("test did not release the stale bars load")
                return stale_payload
            return fresh_payload

        service.invalidate_market_data_page_summary_cache()
        try:
            with (
                patch(
                    "strategy_studio.domains.market_data.service.open_session",
                    side_effect=_managed_session_factory(session),
                ),
                patch(
                    "strategy_studio.domains.market_data.service.list_price_bars",
                    side_effect=load_bars,
                ),
                ThreadPoolExecutor(max_workers=1) as executor,
            ):
                stale_future = executor.submit(service.fetch_price_bars, "AAA", "1d", None, None, 2)
                self.assertTrue(load_started.wait(timeout=2))
                service.invalidate_market_data_page_summary_cache()
                fresh = service.fetch_price_bars("AAA", "1d", limit=2)
                release_stale_load.set()
                stale = stale_future.result(timeout=2)
                cached = service.fetch_price_bars("AAA", "1d", limit=2)

            self.assertIs(stale, stale_payload)
            self.assertIs(fresh, fresh_payload)
            self.assertIs(cached, fresh_payload)
            self.assertEqual(load_calls, 2)
        finally:
            release_stale_load.set()
            service.invalidate_market_data_page_summary_cache()

    def test_allow_skip_yahoo_no_data_only_for_batch_requests(self) -> None:
        self.assertFalse(
            yahoo_sync._allow_skip_yahoo_no_data(
                requested_symbol="2940.HK",
                requested_symbol_set=None,
                symbols_count=1,
            )
        )
        self.assertTrue(
            yahoo_sync._allow_skip_yahoo_no_data(
                requested_symbol=None,
                requested_symbol_set="nasdaq_100",
                symbols_count=1,
            )
        )
        self.assertTrue(
            yahoo_sync._allow_skip_yahoo_no_data(
                requested_symbol=None,
                requested_symbol_set=None,
                symbols_count=20,
            )
        )

    def test_sync_yahoo_market_data_skips_intraday_no_data_in_batch_mode(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=202,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
            )
        )
        ingestion_items: list[object] = []

        def create_ingestion_item(_session: object, _job: object, **kwargs: object) -> object:
            item = session.register(
                SimpleNamespace(
                    id=2000 + len(ingestion_items) + 1,
                    status="running",
                    stage="download",
                    error_message="",
                    completed_at=None,
                    details_json={},
                    instrument_id=None,
                    series_id=None,
                    rows_inserted=0,
                    rows_updated=0,
                    **kwargs,
                )
            )
            ingestion_items.append(item)
            return item

        def build_instrument(_session: object, *, symbol: str, name: str) -> object:
            return SimpleNamespace(id=3000 + len(symbol), symbol=symbol, name=name, exchange="US", asset_type="etf", timezone="UTC")

        def build_alias(_session: object, **_kwargs: object) -> object:
            return SimpleNamespace(id=4001)

        def build_series(_session: object, **_kwargs: object) -> object:
            return SimpleNamespace(id=5001)

        bars = pd.DataFrame(
            {
                "Date": ["2026-06-11 09:30:00"],
                "Open": [100.0],
                "High": [101.0],
                "Low": [99.5],
                "Close": [100.5],
                "Volume": [1000],
            }
        )

        with (
            patch("strategy_studio.domains.market_data.yahoo_sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.yahoo_sync.ensure_data_provider", return_value=provider),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync._resolve_yahoo_targets",
                return_value=[
                    SimpleNamespace(symbol="2940.HK", name="HK Symbol"),
                    SimpleNamespace(symbol="SPY", name="SPDR S&P 500 ETF"),
                ],
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy="http://127.0.0.1:7897", source="env")),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job_item", side_effect=create_ingestion_item),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_latest_local_bar_time", return_value=None),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync.download_price_bars",
                side_effect=[
                    YahooDownloadError(
                        "Yahoo 行情下载失败，流程已停止: Yahoo 当前未提供该标的的 1m 数据。",
                        code="no_intraday_data",
                        no_data=True,
                        skippable=True,
                    ),
                    bars,
                ],
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument", side_effect=build_instrument),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument_alias", side_effect=build_alias),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_market_data_series", side_effect=build_series),
            patch("strategy_studio.domains.market_data.yahoo_sync.replace_market_data_frame_window", return_value=(10, 2, 0)),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync.recalculate_all_derivatives_for_series_id",
                side_effect=_recalculate_derivatives_with_progress,
            ) as mock_recalculate_derivatives,
        ):
            payload = yahoo_sync._sync_yahoo_market_data(
                symbol=None,
                interval="1m",
                proxy=None,
                period="7d",
                limit=2,
                symbol_set="nasdaq_100",
                market=None,
                force=False,
                requested_via="scheduler",
                on_progress=_capture_derivative_progress,
            )

        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["run_id"], job.id)
        mock_recalculate_derivatives.assert_called_once()
        self.assertEqual(mock_recalculate_derivatives.call_args.args[0], 5001)
        self.assertIsNone(mock_recalculate_derivatives.call_args.kwargs["affected_start"])
        self.assertIsInstance(mock_recalculate_derivatives.call_args.kwargs["market_data_frame"], pd.DataFrame)
        self.assertTrue(
            any(
                "计算信号 1/7: volume_breakout_20 (放量突破)" in str(event.get("stage_message") or "")
                for event in _DERIVATIVE_PROGRESS_EVENTS
            )
        )
        self.assertEqual(job.status, "succeeded")
        self.assertEqual(job.targets_completed, 2)
        self.assertEqual(job.error_count, 0)
        self.assertEqual(job.summary_json["symbols_skipped"], 1)
        self.assertEqual(job.summary_json["symbols_processed"], 2)
        self.assertEqual(job.summary_json["symbols_remaining"], 0)
        self.assertEqual(job.summary_json["current_symbol"], "")
        self.assertEqual(job.summary_json["last_completed_symbol"], "SPY")
        self.assertEqual(job.summary_json["eta_seconds"], 0)
        self.assertEqual(ingestion_items[0].status, "skipped")
        self.assertEqual(ingestion_items[1].status, "succeeded")

    def test_sync_yahoo_market_data_skips_daily_missing_timezone_for_batch_child(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=203,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
            )
        )
        ingestion_items: list[object] = []

        def create_ingestion_item(_session: object, _job: object, **kwargs: object) -> object:
            item = session.register(
                SimpleNamespace(
                    id=2100 + len(ingestion_items) + 1,
                    status="running",
                    stage="download",
                    error_message="",
                    completed_at=None,
                    details_json={},
                    instrument_id=None,
                    series_id=None,
                    rows_inserted=0,
                    rows_updated=0,
                    **kwargs,
                )
            )
            ingestion_items.append(item)
            return item

        token = sync._OUTER_PARENT_JOB_ID.set(999)
        try:
            with (
                patch("strategy_studio.domains.market_data.yahoo_sync.managed_session", return_value=_SessionContext(session)),
                patch("strategy_studio.domains.market_data.yahoo_sync.ensure_data_provider", return_value=provider),
                patch(
                    "strategy_studio.domains.market_data.yahoo_sync._resolve_yahoo_targets",
                    return_value=[SimpleNamespace(symbol="600837.SS", name="ST 海通")],
                ),
                patch("strategy_studio.domains.market_data.yahoo_sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
                patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job", return_value=job),
                patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job_item", side_effect=create_ingestion_item),
                patch("strategy_studio.domains.market_data.yahoo_sync.get_latest_local_bar_time", return_value=None),
                patch(
                    "strategy_studio.domains.market_data.yahoo_sync.download_price_bars",
                    side_effect=YahooDownloadError(
                        "Yahoo 行情下载失败，流程已停止: Yahoo 当前未提供该标的的 1d 数据。",
                        code="no_yahoo_data",
                        no_data=True,
                        skippable=True,
                    ),
                ),
                patch("strategy_studio.domains.market_data.yahoo_sync.recalculate_all_derivatives_for_series_id") as mock_recalculate_derivatives,
            ):
                payload = yahoo_sync._sync_yahoo_market_data(
                    symbol="600837.SS",
                    interval="1d",
                    proxy=None,
                    period="max",
                    limit=None,
                    symbol_set=None,
                    market=None,
                    force=False,
                    requested_via="cli-task",
                )
        finally:
            sync._OUTER_PARENT_JOB_ID.reset(token)

        self.assertEqual(payload["status"], "skipped")
        self.assertEqual(payload["run_id"], job.id)
        mock_recalculate_derivatives.assert_not_called()
        self.assertEqual(job.status, "skipped")
        self.assertEqual(job.targets_completed, 1)
        self.assertEqual(job.error_count, 0)
        self.assertEqual(job.summary_json["symbols_skipped"], 1)
        self.assertEqual(job.summary_json["symbols_failed"], 0)
        self.assertEqual(job.summary_json["symbols_remaining"], 0)
        self.assertEqual(job.summary_json["last_completed_symbol"], "600837.SS")
        self.assertEqual(ingestion_items[0].status, "skipped")
        self.assertEqual(ingestion_items[0].details_json["skip_reason_code"], "no_yahoo_data")

    def test_sync_yahoo_market_data_keeps_bars_when_derivatives_fail(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=222,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
            )
        )
        ingestion_items: list[object] = []

        def create_ingestion_item(_session: object, _job: object, **kwargs: object) -> object:
            item = session.register(
                SimpleNamespace(
                    id=2200 + len(ingestion_items) + 1,
                    status="running",
                    stage="download",
                    error_message="",
                    completed_at=None,
                    details_json={},
                    instrument_id=None,
                    series_id=None,
                    rows_inserted=0,
                    rows_updated=0,
                    **kwargs,
                )
            )
            ingestion_items.append(item)
            return item

        bars = pd.DataFrame(
            {
                "Date": ["2026-06-11"],
                "Open": [100.0],
                "High": [101.0],
                "Low": [99.5],
                "Close": [100.5],
                "Volume": [1000],
            }
        )
        migration_error = "数据库迁移未完成，缺少派生数据表：signal_calculation_runs。请先执行 py -3.13 main.py init-db。"
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", "1mo"),),
            indicator_keys=(),
            signal_keys=(),
            source_path="test-runtime.yaml",
        )

        with (
            patch("strategy_studio.domains.market_data.yahoo_sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.yahoo_sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.yahoo_sync._resolve_yahoo_targets", return_value=[SimpleNamespace(symbol="SPY", name="SPDR S&P 500 ETF")]),
            patch("strategy_studio.domains.market_data.yahoo_sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job_item", side_effect=create_ingestion_item),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_latest_local_bar_time", return_value=None),
            patch("strategy_studio.domains.market_data.yahoo_sync.download_price_bars", return_value=bars),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument",
                return_value=SimpleNamespace(id=3003, symbol="SPY", name="SPDR S&P 500 ETF", exchange="US", asset_type="etf", timezone="UTC"),
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument_alias", return_value=SimpleNamespace(id=4003)),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_market_data_series", return_value=SimpleNamespace(id=5003)),
            patch("strategy_studio.domains.market_data.yahoo_sync.replace_market_data_frame_window", return_value=(3, 0, 0)),
            patch("strategy_studio.domains.market_data.yahoo_sync.recalculate_all_derivatives_for_series_id", side_effect=RuntimeError(migration_error)),
            patch("strategy_studio.domains.market_data.yahoo_sync.mark_entity_processed") as mock_mark_processed,
        ):
            payload = yahoo_sync._sync_yahoo_market_data(
                symbol="SPY",
                interval="1d",
                proxy=None,
                period="1mo",
                limit=None,
                symbol_set=None,
                market=None,
                force=False,
                requested_via="api",
            )

        self.assertEqual(payload["status"], "partially_failed")
        self.assertEqual(payload["run_id"], job.id)
        self.assertEqual(job.status, "partially_failed")
        self.assertEqual(job.error_count, 1)
        self.assertEqual(job.rows_inserted, 3)
        self.assertIn("指标/信号派生失败", job.error_message)
        self.assertEqual(job.summary_json["derivative_failed"], 1)
        self.assertEqual(ingestion_items[0].status, "partially_failed")
        self.assertIn("signal_calculation_runs", ingestion_items[0].error_message)
        self.assertEqual(ingestion_items[0].details_json["derivative_calculation"]["status"], "failed")
        self.assertEqual(session.rollbacks, 0)
        mock_mark_processed.assert_called_once()
        self.assertEqual(mock_mark_processed.call_args.kwargs["entity_key"], "SPY")
        self.assertEqual(mock_mark_processed.call_args.kwargs["summary_json"]["requested_interval"], "1d")
        self.assertEqual(mock_mark_processed.call_args.kwargs["summary_json"]["workflow_type"], "raw_sync")

    def test_sync_yahoo_market_data_stops_after_download_when_cancel_requested(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=232,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
            )
        )
        ingestion_items: list[object] = []

        def create_ingestion_item(_session: object, _job: object, **kwargs: object) -> object:
            item = session.register(
                SimpleNamespace(
                    id=2300 + len(ingestion_items) + 1,
                    status="running",
                    stage="download",
                    error_message="",
                    completed_at=None,
                    details_json={},
                    instrument_id=None,
                    series_id=None,
                    rows_inserted=0,
                    rows_updated=0,
                    **kwargs,
                )
            )
            ingestion_items.append(item)
            return item

        bars = pd.DataFrame(
            {
                "Date": ["2026-06-11"],
                "Open": [100.0],
                "High": [101.0],
                "Low": [99.5],
                "Close": [100.5],
                "Volume": [1000],
            }
        )

        with (
            patch("strategy_studio.domains.market_data.yahoo_sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.yahoo_sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.yahoo_sync._resolve_yahoo_targets", return_value=[SimpleNamespace(symbol="SPY", name="SPDR S&P 500 ETF")]),
            patch("strategy_studio.domains.market_data.yahoo_sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job_item", side_effect=create_ingestion_item),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_latest_local_bar_time", return_value=None),
            patch("strategy_studio.domains.market_data.yahoo_sync.download_price_bars", return_value=bars),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync._is_current_enqueued_market_data_job_cancel_requested",
                side_effect=[False, True],
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument") as mock_instrument,
            patch("strategy_studio.domains.market_data.yahoo_sync.replace_market_data_frame_window") as mock_replace,
            patch("strategy_studio.domains.market_data.yahoo_sync.recalculate_all_derivatives_for_series_id") as mock_recalculate,
        ):
            payload = yahoo_sync._sync_yahoo_market_data(
                symbol="SPY",
                interval="1d",
                proxy=None,
                period="1mo",
                limit=None,
                symbol_set=None,
                market=None,
                force=False,
                requested_via="api",
            )

        self.assertEqual(payload["status"], "cancelled")
        self.assertEqual(job.status, "cancelled")
        self.assertEqual(job.targets_completed, 0)
        self.assertEqual(job.summary_json["symbols_processed"], 0)
        self.assertEqual(ingestion_items[0].status, "cancelled")
        self.assertEqual(ingestion_items[0].stage, "cancelled")
        self.assertEqual(ingestion_items[0].details_json["cancelled_after_stage"], "download")
        self.assertEqual(ingestion_items[0].details_json["derivative_calculation"]["status"], "cancelled")
        mock_instrument.assert_not_called()
        mock_replace.assert_not_called()
        mock_recalculate.assert_not_called()
        self.assertEqual(session.rollbacks, 0)

    def test_sync_yahoo_market_data_stops_before_derivatives_when_cancel_requested(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=242,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
            )
        )
        ingestion_items: list[object] = []

        def create_ingestion_item(_session: object, _job: object, **kwargs: object) -> object:
            item = session.register(
                SimpleNamespace(
                    id=2400 + len(ingestion_items) + 1,
                    status="running",
                    stage="download",
                    error_message="",
                    completed_at=None,
                    details_json={},
                    instrument_id=None,
                    series_id=None,
                    rows_inserted=0,
                    rows_updated=0,
                    **kwargs,
                )
            )
            ingestion_items.append(item)
            return item

        bars = pd.DataFrame(
            {
                "Date": ["2026-06-11"],
                "Open": [100.0],
                "High": [101.0],
                "Low": [99.5],
                "Close": [100.5],
                "Volume": [1000],
            }
        )

        with (
            patch("strategy_studio.domains.market_data.yahoo_sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.yahoo_sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.yahoo_sync._resolve_yahoo_targets", return_value=[SimpleNamespace(symbol="SPY", name="SPDR S&P 500 ETF")]),
            patch("strategy_studio.domains.market_data.yahoo_sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job_item", side_effect=create_ingestion_item),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_latest_local_bar_time", return_value=None),
            patch("strategy_studio.domains.market_data.yahoo_sync.download_price_bars", return_value=bars),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument",
                return_value=SimpleNamespace(id=3003, symbol="SPY", name="SPDR S&P 500 ETF", exchange="US", asset_type="etf", timezone="UTC"),
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument_alias", return_value=SimpleNamespace(id=4003)),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_market_data_series", return_value=SimpleNamespace(id=5003)),
            patch("strategy_studio.domains.market_data.yahoo_sync.replace_market_data_frame_window", return_value=(3, 0, 0)) as mock_replace,
            patch(
                "strategy_studio.domains.market_data.yahoo_sync._is_current_enqueued_market_data_job_cancel_requested",
                side_effect=[False, False, True],
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.recalculate_all_derivatives_for_series_id") as mock_recalculate,
            patch("strategy_studio.domains.market_data.yahoo_sync.mark_entity_processed"),
        ):
            payload = yahoo_sync._sync_yahoo_market_data(
                symbol="SPY",
                interval="1d",
                proxy=None,
                period="1mo",
                limit=None,
                symbol_set=None,
                market=None,
                force=False,
                requested_via="api",
            )

        self.assertEqual(payload["status"], "cancelled")
        self.assertEqual(job.status, "cancelled")
        self.assertEqual(job.targets_completed, 1)
        self.assertEqual(job.rows_inserted, 3)
        self.assertEqual(job.summary_json["symbols_processed"], 1)
        self.assertEqual(ingestion_items[0].status, "cancelled")
        self.assertEqual(ingestion_items[0].rows_inserted, 3)
        self.assertEqual(ingestion_items[0].details_json["cancelled_after_stage"], "raw_sync")
        self.assertEqual(ingestion_items[0].details_json["derivative_calculation"]["status"], "cancelled")
        mock_replace.assert_called_once()
        mock_recalculate.assert_not_called()
        self.assertEqual(session.rollbacks, 0)

    def test_delete_symbol_market_data_commits_and_returns_payload(self) -> None:
        session = _SessionDouble()
        expected = {
            "symbol": "1810.HK",
            "deleted": True,
            "status": "deleted",
            "series_deleted": 3,
            "bars_deleted": 1200,
            "coverage_deleted": 3,
            "aliases_deleted": 1,
            "instrument_deleted": False,
        }

        with (
            patch("strategy_studio.domains.market_data.service.open_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.service.delete_market_data_for_symbol", return_value=expected) as mock_delete,
        ):
            payload = service.delete_symbol_market_data("1810.HK")

        self.assertEqual(payload, expected)
        mock_delete.assert_called_once_with(session, "1810.HK")
        self.assertEqual(session.commits, 1)

    def test_delete_market_data_ingestion_job_record_returns_deleted_payload(self) -> None:
        session = _SessionDouble()
        job = SimpleNamespace(id=21, status="failed")

        with (
            patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.market_data.job_lifecycle.get_market_data_ingestion_job", return_value=job),
            patch(
                "strategy_studio.domains.market_data.job_lifecycle.delete_market_data_ingestion_job",
                return_value={"deleted_job_count": 2, "deleted_item_count": 4},
            ) as mock_delete,
        ):
            payload = job_lifecycle.delete_market_data_ingestion_job_record(21)

        self.assertEqual(
            payload,
            {
                "job_id": 21,
                "deleted": True,
                "deleted_job_count": 2,
                "deleted_item_count": 4,
                "status": "deleted",
                "forced": False,
            },
        )
        mock_delete.assert_called_once_with(session, job)
        self.assertEqual(session.commits, 1)

    def test_delete_market_data_ingestion_job_record_blocks_active_job(self) -> None:
        session = _SessionDouble()
        job = SimpleNamespace(id=22, status="running")

        with (
            patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.market_data.job_lifecycle.get_market_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.job_lifecycle.delete_market_data_ingestion_job") as mock_delete,
        ):
            payload = job_lifecycle.delete_market_data_ingestion_job_record(22)

        self.assertEqual(
            payload,
            {
                "job_id": 22,
                "deleted": False,
                "deleted_job_count": 0,
                "deleted_item_count": 0,
                "status": "active",
                "forced": False,
            },
        )
        mock_delete.assert_not_called()
        self.assertEqual(session.commits, 0)

    def test_delete_market_data_ingestion_jobs_delete_all_tracks_force_summary(self) -> None:
        session = _SessionDouble()
        session.job_rows = [
            SimpleNamespace(id=31, status="cancel_requested", requested_via="api"),
            SimpleNamespace(id=30, status="failed", requested_via="platform_schedule"),
            SimpleNamespace(id=29, status="succeeded", requested_via="api"),
        ]

        with (
            patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.market_data.job_lifecycle.delete_market_data_ingestion_job") as mock_delete,
        ):
            mock_delete.side_effect = [
                {"deleted_job_count": 2, "deleted_item_count": 3},
                {"deleted_job_count": 1, "deleted_item_count": 1},
                {"deleted_job_count": 0, "deleted_item_count": 0},
            ]
            payload = job_lifecycle.delete_market_data_ingestion_jobs([], force=True, delete_all=True)

        self.assertEqual(payload["requested_count"], 3)
        self.assertEqual(payload["deleted_count"], 3)
        self.assertEqual(payload["deleted_job_count"], 3)
        self.assertEqual(payload["deleted_item_count"], 4)
        self.assertEqual(payload["status"], "deleted")
        self.assertTrue(payload["force"])
        self.assertTrue(payload["delete_all"])
        self.assertEqual(
            payload["results"][0],
            {
                "job_id": 31,
                "deleted": True,
                "deleted_job_count": 2,
                "deleted_item_count": 3,
                "status": "deleted",
                "forced": True,
            },
        )
        self.assertEqual(
            payload["results"][1],
            {
                "job_id": 30,
                "deleted": True,
                "deleted_job_count": 1,
                "deleted_item_count": 1,
                "status": "deleted",
                "forced": False,
            },
        )
        self.assertEqual(mock_delete.call_count, 3)
        self.assertEqual(session.commits, 1)

    def test_cancel_market_data_ingestion_job_allows_scheduler_job(self) -> None:
        session = _SessionDouble()
        job = SimpleNamespace(
            id=41,
            status="running",
            requested_via="scheduler",
            completed_at=None,
            error_message="",
            summary_json={},
            parent_job_id=None,
        )
        session.get = lambda _model, row_id: job if row_id == 41 else None

        with patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)):
            payload = job_lifecycle.cancel_market_data_ingestion_job(41)

        self.assertEqual(payload, {"job_id": 41, "status": "cancel_requested", "changed": True})
        self.assertEqual(job.status, "cancel_requested")
        self.assertEqual(job.summary_json["worker_stage"], "cancel_requested")
        self.assertEqual(session.commits, 1)

    def test_cancel_market_data_ingestion_job_propagates_to_batch_children(self) -> None:
        session = _SessionDouble()
        parent = SimpleNamespace(
            id=51,
            status="waiting",
            requested_via="api",
            completed_at=None,
            error_message="",
            summary_json={"child_ingestion_job_ids": [52, 53]},
            parent_job_id=None,
        )
        queued_child = SimpleNamespace(
            id=52,
            status="queued",
            requested_via="api",
            completed_at=None,
            error_message="",
            summary_json={},
            parent_job_id=51,
        )
        running_child = SimpleNamespace(
            id=53,
            status="running",
            requested_via="api",
            completed_at=None,
            error_message="",
            summary_json={},
            parent_job_id=51,
        )
        row_map = {51: parent, 52: queued_child, 53: running_child}
        session.get = lambda _model, row_id: row_map.get(row_id)

        with (
            patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.market_data.job_lifecycle._refresh_ingestion_parent"),
        ):
            payload = job_lifecycle.cancel_market_data_ingestion_job(51)

        self.assertEqual(payload, {"job_id": 51, "status": "cancel_requested", "changed": True})
        self.assertEqual(parent.status, "cancel_requested")
        self.assertEqual(queued_child.status, "cancelled")
        self.assertEqual(running_child.status, "cancel_requested")
        self.assertEqual(session.commits, 1)

    def test_cancel_market_data_ingestion_job_refreshes_finished_batch_parent(self) -> None:
        session = _SessionDouble()
        started_at = datetime(2026, 6, 30, tzinfo=UTC)
        parent = SimpleNamespace(
            id=61,
            status="running",
            workflow_type="pipeline",
            requested_via="api",
            completed_at=None,
            started_at=started_at,
            error_message="",
            summary_json={"child_ingestion_job_ids": [62, 63]},
            parent_job_id=None,
            targets_total=0,
            targets_completed=0,
            rows_inserted=0,
            rows_updated=0,
            error_count=0,
        )
        first_child = SimpleNamespace(
            id=62,
            status="succeeded",
            rows_inserted=10,
            rows_updated=1,
            parent_job_id=61,
        )
        second_child = SimpleNamespace(
            id=63,
            status="skipped",
            rows_inserted=0,
            rows_updated=0,
            parent_job_id=61,
        )
        row_map = {61: parent, 62: first_child, 63: second_child}
        session.get = lambda _model, row_id: row_map.get(row_id)
        session.job_rows = [first_child, second_child]

        with patch("strategy_studio.domains.market_data.job_lifecycle.managed_session", side_effect=_managed_session_factory(session)):
            payload = job_lifecycle.cancel_market_data_ingestion_job(61)

        self.assertEqual(payload, {"job_id": 61, "status": "succeeded", "changed": True})
        self.assertEqual(parent.status, "succeeded")
        self.assertEqual(parent.targets_completed, 2)
        self.assertEqual(parent.error_count, 0)
        self.assertEqual(session.commits, 1)

    def test_normalize_child_job_ids_deduplicates_invalid_values(self) -> None:
        self.assertEqual(job_summary.normalize_child_job_ids([1, "2", 2, "", None, "bad", 3]), [1, 2, 3])

    def test_delete_market_data_symbols_delete_all_tracks_totals(self) -> None:
        session = _SessionDouble()
        session.market_data_symbols = ["1810.HK", "SPY"]

        with (
            patch("strategy_studio.domains.market_data.service.open_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.service.list_market_data_symbols", return_value=session.market_data_symbols),
            patch("strategy_studio.domains.market_data.service.delete_market_data_for_symbol") as mock_delete,
        ):
            mock_delete.side_effect = [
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
            ]
            payload = service.delete_market_data_symbols([], delete_all=True)

        self.assertEqual(payload["requested_count"], 2)
        self.assertEqual(payload["deleted_count"], 2)
        self.assertEqual(payload["series_deleted"], 3)
        self.assertEqual(payload["bars_deleted"], 1700)
        self.assertEqual(payload["coverage_deleted"], 3)
        self.assertEqual(payload["aliases_deleted"], 2)
        self.assertEqual(payload["instrument_deleted_count"], 1)
        self.assertTrue(payload["delete_all"])
        self.assertEqual(payload["status"], "deleted")
        self.assertEqual(mock_delete.call_count, 2)
        self.assertEqual(session.commits, 1)

    def test_runtime_config_defaults_to_daily_only_pipeline(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            payload = load_market_data_runtime_config()

        self.assertEqual(payload.download_intervals, ("1d",))
        self.assertEqual(payload.period_for_interval("1d"), None)
        self.assertEqual(payload.period_for_interval("15m"), "60d")
        self.assertGreater(len(payload.indicator_keys), 0)
        self.assertGreater(len(payload.signal_keys), 0)
        self.assertFalse(payload.include_short_segments)

    def test_runtime_config_reads_yaml_payload_and_overrides_defaults(self) -> None:
        activate_runtime_config(
            RuntimeConfig(
                market_data_runtime={
                    "download_intervals": ["1d", "15m"],
                    "period_by_interval": {"15m": "45d", "1m": "5d"},
                    "derivative": {
                        "indicator_keys": ["ema", "rsi"],
                        "signal_keys": ["macd_cross_12_26_9"],
                        "signal_parameters": {"macd_cross_12_26_9": {"fast": 10, "slow": 30, "signal": 8}},
                        "include_short_segments": True,
                    },
                }
            )
        )
        payload = load_market_data_runtime_config()
        activate_runtime_config(RuntimeConfig())

        self.assertEqual(payload.download_intervals, ("1d", "15m"))
        self.assertEqual(payload.period_for_interval("15m"), "45d")
        self.assertEqual(payload.period_for_interval("1m"), "5d")
        self.assertEqual(payload.indicator_keys, ("ema", "rsi"))
        self.assertEqual(payload.signal_keys, ("macd_cross_12_26_9",))
        self.assertEqual(payload.signal_parameters_for("macd_cross_12_26_9"), {"fast": 10, "slow": 30, "signal": 8})
        self.assertTrue(payload.include_short_segments)

    def test_runtime_config_reads_yaml_market_data_runtime_node(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = f"{temp_dir}/strategy-cli.yaml"
            Path(config_path).write_text(
                "\n".join(
                    [
                        "version: 1",
                        "market_data_runtime:",
                        "  download_intervals:",
                        "    - 1d",
                        "    - 15m",
                        "  period_by_interval:",
                        "    15m: 45d",
                        "    1m: 5d",
                        "  derivative:",
                        "    indicator_keys:",
                        "      - ema",
                        "    signal_keys:",
                        "      - macd_cross_12_26_9",
                        "    include_short_segments: true",
                        "tasks:",
                        "  - kind: instrument_pipeline",
                        "    name: 下载 SPY",
                        "    symbol: SPY",
                    ]
                ),
                encoding="utf-8",
            )
            activate_runtime_config(
                RuntimeConfig(
                    source_path=Path(config_path),
                    market_data_runtime={
                        "download_intervals": ["1d", "15m"],
                        "period_by_interval": {"15m": "45d", "1m": "5d"},
                        "derivative": {
                            "indicator_keys": ["ema"],
                            "signal_keys": ["macd_cross_12_26_9"],
                            "signal_parameters": {"macd_cross_12_26_9": {"fast": 10, "slow": 30, "signal": 8}},
                            "include_short_segments": True,
                        },
                    },
                )
            )
            payload = load_market_data_runtime_config()
            activate_runtime_config(RuntimeConfig())

        self.assertEqual(payload.download_intervals, ("1d", "15m"))
        self.assertEqual(payload.period_for_interval("15m"), "45d")
        self.assertEqual(payload.period_for_interval("1m"), "5d")
        self.assertEqual(payload.indicator_keys, ("ema",))
        self.assertEqual(payload.signal_keys, ("macd_cross_12_26_9",))
        self.assertEqual(payload.signal_parameters_for("macd_cross_12_26_9"), {"fast": 10, "slow": 30, "signal": 8})
        self.assertTrue(payload.include_short_segments)

    def test_runtime_config_snapshot_round_trips_task_signal_keys(self) -> None:
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""), ("15m", "60d"), ("1m", "7d")),
            indicator_keys=("ema",),
            signal_keys=("merla_trend_sma_6_13",),
            signal_parameters_by_key=(("merla_trend_sma_6_13", (("fast_window", 6), ("slow_window", 13))),),
            include_short_segments=True,
            source_path="task.yaml",
        )

        restored = market_data_runtime_config_from_summary(runtime.to_summary())

        self.assertIsNotNone(restored)
        assert restored is not None
        self.assertEqual(restored.download_intervals, ("1d",))
        self.assertEqual(restored.indicator_keys, ("ema",))
        self.assertEqual(restored.signal_keys, ("merla_trend_sma_6_13",))
        self.assertEqual(restored.signal_parameters_for("merla_trend_sma_6_13"), {"fast_window": 6, "slow_window": 13})
        self.assertTrue(restored.include_short_segments)
        self.assertEqual(restored.source_path, "task.yaml")

    def test_yahoo_pipeline_uses_runtime_configured_intervals(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=909,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
                workflow_type="",
            )
        )
        specs = [SimpleNamespace(symbol="SPY", name="SPDR S&P 500 ETF")]

        activate_runtime_config(RuntimeConfig(market_data_runtime={"download_intervals": ["1d", "15m"], "derivative": {}}))
        with (
            patch("strategy_studio.domains.market_data.pipeline.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.pipeline.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.pipeline._resolve_yahoo_targets", return_value=specs),
            patch("strategy_studio.domains.market_data.pipeline.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
            patch("strategy_studio.domains.market_data.pipeline.list_already_processed_entities", return_value=set()),
            patch("strategy_studio.domains.market_data.pipeline.create_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.pipeline.create_data_ingestion_job_item", side_effect=lambda *args, **kwargs: SimpleNamespace(status="queued")),
            patch(
                "strategy_studio.domains.market_data.pipeline._sync_yahoo_market_data",
                return_value={
                    "status": "completed",
                    "bars_inserted": 0,
                    "bars_updated": 0,
                    "symbols_count": 1,
                    "failed_symbols": 0,
                    "skipped_symbols": 0,
                    "derivative_failed_symbols": 0,
                    "timing": {
                        "download_seconds": 1.0,
                        "raw_sync_seconds": 2.0,
                        "derivative_seconds": 3.0,
                        "total_seconds": 6.0,
                    },
                },
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.mark_entity_processed"),
        ):
            payload = pipeline._run_yahoo_pipeline_workflow(
                symbol="SPY",
                symbol_set=None,
                market=None,
                interval="all",
                proxy=None,
                limit=1,
                force=False,
                requested_via="api",
            )
        activate_runtime_config(RuntimeConfig())

        self.assertEqual(job.targets_total, 2)
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(job.summary_json["configured_intervals"], ["1d", "15m"])
        self.assertEqual(job.summary_json["skipped_intervals"], ["1m"])
        self.assertEqual(payload["pipeline_timing"]["download_seconds"], 2.0)
        self.assertEqual(payload["pipeline_timing"]["raw_sync_seconds"], 4.0)
        self.assertEqual(payload["pipeline_timing"]["derivative_seconds"], 6.0)

    def test_resolve_yahoo_targets_filters_symbol_pool_by_market(self) -> None:
        specs = [
            SimpleNamespace(symbol="SPY", name="SPDR"),
            SimpleNamespace(symbol="1810.HK", name="小米"),
            SimpleNamespace(symbol="7203.T", name="Toyota"),
        ]

        with patch("strategy_studio.domains.market_data.targets.list_symbol_pool_members_as_specs", return_value=specs):
            result = sync._resolve_yahoo_targets(
                object(),
                symbol=None,
                symbol_set="default",
                market="HK",
                limit=None,
            )

        self.assertEqual([item.symbol for item in result], ["1810.HK"])

    def test_enqueue_market_data_sync_records_market_scope(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=7, provider_key="yahoo")
        parent_job = session.register(
            SimpleNamespace(
                id=301,
                summary_json={},
                workflow_type="",
                targets_total=0,
            )
        )
        child_job = SimpleNamespace(
            id=302,
            summary_json={},
            workflow_type="",
            targets_total=0,
            parent_job_id=None,
        )

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="system")),
            patch(
                "strategy_studio.domains.market_data.sync._resolve_yahoo_targets",
                return_value=[
                    SimpleNamespace(
                        symbol="7203.T",
                        category="日经 225",
                        pool_key="nikkei_225",
                        pool_name="日经 225",
                    )
                ],
            ),
            patch(
                "strategy_studio.domains.market_data.sync.create_data_ingestion_job",
                side_effect=[parent_job, child_job],
            ) as mock_create_job,
        ):
            payload = sync.enqueue_market_data_sync(
                symbol=None,
                symbol_set=None,
                market="JP",
                interval="all",
                proxy=None,
                period=None,
                provider="yahoo",
                mode="pipeline",
            )

        self.assertEqual(payload["market"], "JP")
        self.assertEqual(payload["ingestion_job_id"], 301)
        self.assertEqual(payload["child_ingestion_job_ids"], [302])
        self.assertEqual(parent_job.summary_json["symbols_total"], 1)
        self.assertEqual(child_job.parent_job_id, 301)
        child_scope = mock_create_job.call_args_list[1].kwargs["target_scope_json"]
        self.assertEqual(child_scope["source_pool_key"], "nikkei_225")
        self.assertEqual(child_scope["source_pool_name"], "日经 225")
        self.assertEqual(session.commits, 1)

    def test_enqueue_pipeline_prechecks_watermark_and_groups_derivatives_by_pool(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=7, provider_key="yahoo")
        parent_job = session.register(SimpleNamespace(id=501, summary_json={}, workflow_type="", targets_total=0))
        first_pool_job = SimpleNamespace(id=502, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        second_pool_job = SimpleNamespace(id=503, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=(),
            signal_keys=(),
            source_path="test-runtime.yaml",
        )
        specs = [
            SimpleNamespace(symbol="300308.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
            SimpleNamespace(symbol="002281.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
            SimpleNamespace(symbol="600570.SS", pool_key="bull", pool_name="牛市热门股", category="牛市热门股"),
        ]

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="system")),
            patch("strategy_studio.domains.market_data.sync._resolve_yahoo_targets", return_value=specs),
            patch(
                "strategy_studio.domains.market_data.sync.list_already_processed_entities",
                return_value={spec.symbol for spec in specs},
            ) as mock_watermarks,
            patch(
                "strategy_studio.domains.market_data.sync.list_symbols_with_market_data_bars",
                return_value={spec.symbol for spec in specs},
            ) as mock_existing_bars,
            patch(
                "strategy_studio.domains.market_data.sync.create_data_ingestion_job",
                side_effect=[parent_job, first_pool_job, second_pool_job],
            ) as mock_create_job,
        ):
            payload = sync.enqueue_market_data_sync(
                symbol=None,
                symbol_set="all",
                market="CN",
                interval="all",
                proxy=None,
                period=None,
                provider="yahoo",
                mode="pipeline",
                runtime_config=runtime,
            )

        self.assertEqual(mock_watermarks.call_count, 1)
        self.assertEqual(
            mock_watermarks.call_args.kwargs["summary_matches"],
            {"requested_interval": "1d"},
        )
        mock_existing_bars.assert_called_once()
        self.assertEqual(payload["child_ingestion_job_ids"], [502, 503])
        child_calls = mock_create_job.call_args_list[1:]
        self.assertEqual(
            [call.kwargs["job_type"] for call in child_calls],
            [sync.POOL_DERIVATIVE_RECALC_JOB_TYPE, sync.POOL_DERIVATIVE_RECALC_JOB_TYPE],
        )
        self.assertEqual(child_calls[0].kwargs["target_scope_json"]["symbols"], ["300308.SZ", "002281.SZ"])
        self.assertEqual(first_pool_job.targets_total, 2)
        self.assertEqual(second_pool_job.targets_total, 1)
        self.assertEqual(parent_job.summary_json["symbols_download_skipped_by_watermark"], 3)
        self.assertEqual(parent_job.summary_json["derivative_pool_jobs"], 2)

    def test_enqueue_pipeline_splits_watermark_derivatives_by_requested_shards(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=7, provider_key="yahoo")
        parent_job = session.register(SimpleNamespace(id=601, summary_json={}, workflow_type="", targets_total=0))
        first_pool_job = SimpleNamespace(id=602, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        second_pool_job = SimpleNamespace(id=603, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        specs = [
            SimpleNamespace(symbol="0700.HK", pool_key="hstech", pool_name="恒生科技", category="恒生科技"),
            SimpleNamespace(symbol="9988.HK", pool_key="hstech", pool_name="恒生科技", category="恒生科技"),
            SimpleNamespace(symbol="3690.HK", pool_key="hstech", pool_name="恒生科技", category="恒生科技"),
        ]

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="system")),
            patch("strategy_studio.domains.market_data.sync._resolve_yahoo_targets", return_value=specs),
            patch(
                "strategy_studio.domains.market_data.sync.list_already_processed_entities",
                return_value={spec.symbol for spec in specs},
            ),
            patch(
                "strategy_studio.domains.market_data.sync.list_symbols_with_market_data_bars",
                return_value={spec.symbol for spec in specs},
            ),
            patch(
                "strategy_studio.domains.market_data.sync.create_data_ingestion_job",
                side_effect=[parent_job, first_pool_job, second_pool_job],
            ) as mock_create_job,
        ):
            payload = sync.enqueue_market_data_sync(
                symbol=None,
                symbol_set="hstech",
                market=None,
                interval="all",
                proxy=None,
                period=None,
                provider="yahoo",
                mode="pipeline",
                derivative_pool_shards=2,
            )

        self.assertEqual(payload["child_ingestion_job_ids"], [602, 603])
        child_calls = mock_create_job.call_args_list[1:]
        self.assertEqual(child_calls[0].kwargs["target_scope_json"]["symbols"], ["0700.HK", "9988.HK"])
        self.assertEqual(child_calls[1].kwargs["target_scope_json"]["symbols"], ["3690.HK"])
        self.assertEqual(first_pool_job.summary_json["pool_shard_index"], 1)
        self.assertEqual(first_pool_job.summary_json["pool_shard_total"], 2)
        self.assertEqual(second_pool_job.summary_json["source_pool_shard_key"], "hstech#2")
        self.assertEqual(parent_job.summary_json["derivative_pool_jobs"], 1)

    def test_enqueue_pipeline_redownloads_watermarked_symbols_without_local_bars(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=7, provider_key="yahoo")
        parent_job = session.register(SimpleNamespace(id=701, summary_json={}, workflow_type="", targets_total=0))
        first_download_job = SimpleNamespace(id=702, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        second_download_job = SimpleNamespace(id=703, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        derivative_job = SimpleNamespace(id=704, summary_json={}, workflow_type="", targets_total=0, parent_job_id=None)
        specs = [
            SimpleNamespace(symbol="600837.SS", pool_key="broker", pool_name="券商", category="券商"),
            SimpleNamespace(symbol="600705.SS", pool_key="broker", pool_name="券商", category="券商"),
            SimpleNamespace(symbol="600570.SS", pool_key="software", pool_name="软件", category="软件"),
        ]

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="system")),
            patch("strategy_studio.domains.market_data.sync._resolve_yahoo_targets", return_value=specs),
            patch(
                "strategy_studio.domains.market_data.sync.list_already_processed_entities",
                return_value={spec.symbol for spec in specs},
            ),
            patch(
                "strategy_studio.domains.market_data.sync.list_symbols_with_market_data_bars",
                return_value={"600570.SS"},
            ),
            patch(
                "strategy_studio.domains.market_data.sync.create_data_ingestion_job",
                side_effect=[parent_job, first_download_job, second_download_job, derivative_job],
            ) as mock_create_job,
        ):
            payload = sync.enqueue_market_data_sync(
                symbol=None,
                symbol_set="all",
                market="CN",
                interval="all",
                proxy=None,
                period=None,
                provider="yahoo",
                mode="pipeline",
            )

        self.assertEqual(payload["child_ingestion_job_ids"], [702, 703, 704])
        child_calls = mock_create_job.call_args_list[1:]
        self.assertEqual(child_calls[0].kwargs["target_scope_json"]["symbol"], "600837.SS")
        self.assertEqual(child_calls[1].kwargs["target_scope_json"]["symbol"], "600705.SS")
        self.assertEqual(child_calls[2].kwargs["job_type"], sync.POOL_DERIVATIVE_RECALC_JOB_TYPE)
        self.assertEqual(child_calls[2].kwargs["target_scope_json"]["symbols"], ["600570.SS"])
        self.assertEqual(parent_job.summary_json["symbols_download_required"], 2)
        self.assertEqual(parent_job.summary_json["symbols_download_skipped_by_watermark"], 1)

    def test_pool_derivative_job_reuses_session_and_commits_once(self) -> None:
        session = _SessionDouble()
        session.begin_nested = nullcontext
        series_a = SimpleNamespace(id=11)
        series_b = SimpleNamespace(id=12)
        frame = pd.DataFrame(
            [{"Date": "2026-01-02", "Open": 1, "High": 2, "Low": 1, "Close": 2, "Volume": 10}]
        )
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="task.yaml",
        )

        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_SessionContext(session)),
            patch(
                "strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_series_metadata",
                return_value=({"300308.SZ": [series_a], "002281.SZ": [series_b]}, {}),
            ),
            patch(
                "strategy_studio.domains.market_data.derivative_batches.list_fresh_derivative_series_ids",
                return_value=set(),
            ),
            patch(
                "strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_frames",
                return_value=([("300308.SZ", series_a, frame), ("002281.SZ", series_b, frame)], []),
            ) as mock_load,
            patch(
                "strategy_studio.domains.market_data.derivative_batches.calculate_derivative_payload_for_series",
                return_value={
                    "indicator_keys": ["ema"],
                    "signal_keys": ["ema_cross_20_100"],
                    "signal_parameters_by_key": {"ema_cross_20_100": {"fast_span": 20, "slow_span": 100}},
                    "indicator_payloads": [],
                    "signal_payloads": [],
                    "frame_rows": 1,
                    "timing": {"indicator_seconds": 0.1, "signal_seconds": 0.2},
                },
            ) as mock_calculate,
            patch(
                "strategy_studio.domains.market_data.derivative_batches.persist_calculated_derivatives_for_series",
                return_value={"rows_upserted": 3},
            ) as mock_persist,
            patch("strategy_studio.domains.market_data.derivative_batches._publish_pool_derivative_progress") as mock_progress,
        ):
            result = sync._execute_pool_derivative_recalculation_job(
                700,
                target_scope_json={
                    "symbols": ["300308.SZ", "002281.SZ"],
                    "source_pool_key": "ai",
                    "source_pool_name": "AI产业链",
                },
                options_json={"runtime_config": runtime.to_summary()},
            )

        mock_load.assert_called_once()
        self.assertIs(mock_load.call_args.args[0], session)
        self.assertEqual(mock_load.call_args.kwargs["symbols"], ["300308.SZ", "002281.SZ"])
        self.assertEqual(mock_load.call_args.kwargs["interval"], "1d")
        self.assertFalse(mock_load.call_args.kwargs["force_full_recalculation"])
        self.assertEqual(mock_calculate.call_count, 2)
        self.assertEqual(mock_persist.call_count, 2)
        self.assertEqual(session.commits, 1)
        self.assertEqual(mock_progress.call_count, 2)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["symbols_derivatives_recalculated"], 2)

    def test_sync_yahoo_market_data_raw_only_skips_derivative_calculation(self) -> None:
        session = _SessionDouble()
        series = SimpleNamespace(
            id=5001,
            metadata_json={
                "yahoo_daily_schema_version": 3,
                "yahoo_daily_full_audit_at": datetime.now(UTC).isoformat(),
            },
        )
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=202,
                status="running",
                completed_at=None,
                targets_total=0,
                targets_completed=0,
                rows_inserted=0,
                rows_updated=0,
                error_count=0,
                error_message="",
                summary_json={},
            )
        )
        item = session.register(
            SimpleNamespace(
                id=2001,
                status="running",
                stage="download",
                error_message="",
                completed_at=None,
                details_json={},
                instrument_id=None,
                series_id=None,
                rows_inserted=0,
                rows_updated=0,
            )
        )
        bars = pd.DataFrame(
            [{"Date": "2026-06-11 09:30:00", "Open": 1.0, "High": 1.2, "Low": 0.9, "Close": 1.1, "Volume": 10}]
        )

        with (
            patch("strategy_studio.domains.market_data.yahoo_sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.yahoo_sync.ensure_data_provider", return_value=provider),
            patch(
                "strategy_studio.domains.market_data.yahoo_sync._resolve_yahoo_targets",
                return_value=[SimpleNamespace(symbol="SPY", name="SPY")],
            ),
            patch("strategy_studio.domains.market_data.yahoo_sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="none")),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job", return_value=job),
            patch("strategy_studio.domains.market_data.yahoo_sync.create_data_ingestion_job_item", return_value=item),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_latest_local_bar_time", return_value=datetime(2026, 6, 10)),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_active_market_data_series_for_symbol", return_value=series),
            patch("strategy_studio.domains.market_data.yahoo_sync.download_price_bars", return_value=bars) as mock_download,
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument", return_value=SimpleNamespace(id=1, exchange="US", asset_type="etf", timezone="UTC")),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_instrument_alias", return_value=SimpleNamespace(id=2)),
            patch("strategy_studio.domains.market_data.yahoo_sync.get_or_create_market_data_series", return_value=series),
            patch("strategy_studio.domains.market_data.yahoo_sync.replace_market_data_frame_window", return_value=(1, 0, 0)),
            patch("strategy_studio.domains.market_data.yahoo_sync.mark_entity_processed"),
            patch("strategy_studio.domains.market_data.yahoo_sync.recalculate_all_derivatives_for_series_id") as mock_recalculate,
        ):
            payload = yahoo_sync._sync_yahoo_market_data(
                symbol=None,
                interval="1d",
                proxy=None,
                period=None,
                limit=1,
                symbol_set="default",
                market=None,
                requested_via="cli-direct",
                runtime_config=MarketDataRuntimeConfig(
                    download_intervals=("1d",),
                    period_by_interval=(("1d", ""), ("15m", "60d"), ("1m", "7d")),
                    indicator_keys=("ema",),
                    signal_keys=("ema_cross_20_100",),
                    source_path="task.yaml",
                ),
                skip_derivative_calculation=True,
            )

        mock_recalculate.assert_not_called()
        self.assertEqual(series.metadata_json["yahoo_daily_schema_version"], 3)
        self.assertEqual(mock_download.call_args.kwargs["start_date"], "2026-04-26")
        self.assertIsNone(mock_download.call_args.kwargs["period"])
        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(int(payload.get("derivative_failed") or 0), 0)

    def test_enqueue_raw_only_batch_marks_parent_skipped_when_all_symbols_hit_watermark(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=7, provider_key="yahoo")
        parent_job = session.register(
            SimpleNamespace(
                id=801,
                summary_json={},
                workflow_type="",
                targets_total=0,
                targets_completed=0,
                status="waiting",
                completed_at=None,
            )
        )
        specs = [
            SimpleNamespace(symbol="300308.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
            SimpleNamespace(symbol="002281.SZ", pool_key="ai", pool_name="AI产业链", category="AI产业链"),
        ]

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.market_data.sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.sync.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy=None, source="system")),
            patch("strategy_studio.domains.market_data.sync._resolve_yahoo_targets", return_value=specs),
            patch(
                "strategy_studio.domains.market_data.sync.list_already_processed_entities",
                return_value={spec.symbol for spec in specs},
            ),
            patch(
                "strategy_studio.domains.market_data.sync.list_symbols_with_market_data_bars",
                return_value={spec.symbol for spec in specs},
            ),
            patch("strategy_studio.domains.market_data.sync.create_data_ingestion_job", return_value=parent_job),
        ):
            payload = sync.enqueue_market_data_sync(
                symbol=None,
                symbol_set="all",
                market="CN",
                interval="1d",
                proxy=None,
                period=None,
                provider="yahoo",
                mode="single",
                runtime_config=MarketDataRuntimeConfig(
                    download_intervals=("1d",),
                    period_by_interval=(("1d", ""), ("15m", "60d"), ("1m", "7d")),
                    indicator_keys=(),
                    signal_keys=(),
                    source_path="task.yaml",
                ),
                skip_derivative_calculation=True,
            )

        self.assertEqual(payload["status"], "skipped")
        self.assertEqual(payload["child_ingestion_job_ids"], [])
        self.assertEqual(parent_job.status, "skipped")
        self.assertEqual(parent_job.targets_completed, 2)

    def test_enqueue_market_universe_refresh_records_market_scope(self) -> None:
        session = _SessionDouble()
        provider = SimpleNamespace(id=8, provider_key="yahoo")
        job = session.register(
            SimpleNamespace(
                id=401,
                summary_json={},
                workflow_type="",
                targets_total=0,
            )
        )

        with (
            patch("strategy_studio.domains.market_data.sync.managed_session", side_effect=_managed_session_factory(session)),
            patch("strategy_studio.domains.market_data.sync.ensure_data_provider", return_value=provider),
            patch("strategy_studio.domains.market_data.sync.create_data_ingestion_job", return_value=job),
        ):
            payload = sync.enqueue_market_universe_refresh(
                market="US",
                force=True,
                max_symbols=1500,
            )

        self.assertEqual(payload["market"], "US")
        self.assertTrue(payload["force"])
        self.assertEqual(job.summary_json["requested_market"], "US")
        self.assertEqual(session.commits, 1)

    def test_execute_market_universe_refresh_job_returns_succeeded_status(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.sync.refresh_market_universe",
            return_value={
                "market_code": "US",
                "fetched": 1800,
                "inserted": 1800,
                "exchanges": [{"exchange": "NMS", "count": 1500}],
                "refreshed_at": "2026-06-25T10:00:00+00:00",
                "duration_ms": 2100,
            },
        ) as mock_refresh:
            payload = sync._execute_market_universe_refresh_job(
                target_scope_json={"market": "US"},
                options_json={"force": False, "max_symbols": 0},
            )

        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["error_message"], "")
        mock_refresh.assert_called_once_with(market="US", force=False, max_symbols=None, create_job_record=False)

if __name__ == "__main__":
    unittest.main()
