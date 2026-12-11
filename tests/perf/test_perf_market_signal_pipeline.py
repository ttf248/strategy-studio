from __future__ import annotations

"""全市场派生规划快路径性能回归。"""

import time
import unittest
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tests.perf._base import _PerfBase
from tests.runtime_config import enabled, section

from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.domains.market_data.derivative_batches import _run_pool_derivative_batch


PERF_ENABLED = enabled("perf")


@unittest.skipUnless(PERF_ENABLED, "需要 tests/test-runtime.local.yaml 启用 perf.enabled 才跑。")
class MarketSignalPipelinePerfTests(_PerfBase):
    def test_resolved_hstech_plan_and_source_guard_remain_bounded(self) -> None:
        """固定恒科 30 只解析计划可 spawn 序列化；整桶版本锁只需一次查询。"""
        import json
        import pickle
        from unittest.mock import MagicMock
        from strategy_studio.cli.task_config import load_cli_task_plan
        from strategy_studio.application.tasks.pipeline_plan import ResolvedPipelinePlan, resolve_pipeline_runtime
        from strategy_studio.core.symbols import SymbolSpec
        from strategy_studio.domains.market_data.runtime_config import _normalize_runtime_config
        from strategy_studio.domains.market_data.source_guard import lock_derivative_sources

        root = Path(__file__).resolve().parents[2]
        plan = load_cli_task_plan(root / "config/cli-hstech-market-signal-perf-test.yaml")
        snapshot = json.loads((root / "strategy_studio/domains/symbols/symbol_pools_snapshot.json").read_text(encoding="utf-8"))
        pool = next(item for item in snapshot["pools"] if item["pool_key"] == plan.tasks[0].symbol_pool)
        targets = tuple(SymbolSpec(symbol=item["symbol"], name=item["name"], category="HK", source="snapshot",
                                   pool_key=pool["pool_key"], pool_name=pool["name"]) for item in pool["members"])
        self.assertEqual(len(targets), 30)
        runtime = _normalize_runtime_config(plan.market_data_runtime, source_path=str(plan.source_path))
        resolved = ResolvedPipelinePlan(plan.tasks[0], resolve_pipeline_runtime(plan.tasks[0], runtime), targets, plan.execution)
        started = time.perf_counter()
        for _ in range(1000):
            restored = pickle.loads(pickle.dumps(resolved))
        self.assertEqual(restored, resolved)
        self.assertLess(time.perf_counter() - started, 5.0)
        session = MagicMock()
        session.execute.return_value = [SimpleNamespace(id=i, content_revision=1, content_dirty_from=None,
            content_change_kind="clean", first_bar_time=None, last_bar_time=None) for i in range(1, 31)]
        lock_derivative_sources(session, {i: 1 for i in range(1, 31)})
        session.execute.assert_called_once()

    def test_pool_runner_dispatch_serialization_is_bounded(self) -> None:
        """合约池入口与下载并发参数可传递；性能配置仅取固定恒科模板。"""
        import pickle
        from strategy_studio.cli.task_config import load_cli_task_plan
        from strategy_studio.application.tasks.pool_backtest import (
            _execute_direct_symbol_pool_signal_backtest,
            _execute_symbol_pool_signal_backtest_item,
        )

        root = Path(__file__).resolve().parents[2]
        plan = load_cli_task_plan(root / "config/cli-hstech-market-signal-perf-test.yaml")
        runners = (_execute_direct_symbol_pool_signal_backtest, _execute_symbol_pool_signal_backtest_item)
        started = time.perf_counter()
        for _ in range(1000):
            restored = pickle.loads(pickle.dumps((runners, plan.execution)))
        self.assertEqual(restored, (runners, plan.execution))
        self.assertLess(time.perf_counter() - started, 5.0)

    def test_worker_dispatch_serialization_is_bounded(self) -> None:
        """拆分后子进程仍按模块定位 worker，沿用唯一 CLI 基线模板。"""
        import pickle
        from strategy_studio.cli.task_config import load_cli_task_plan
        from strategy_studio.application.tasks.memory_samples import _run_in_memory_sample

        root = Path(__file__).resolve().parents[2]
        plan = load_cli_task_plan(root / "config/cli-hstech-market-signal-perf-test.yaml")
        started = time.perf_counter()
        for _ in range(1000):
            worker, restored = pickle.loads(pickle.dumps((_run_in_memory_sample, plan)))
        self.assertIs(worker, _run_in_memory_sample)
        self.assertEqual(restored, plan)
        self.assertLess(time.perf_counter() - started, 5.0)

    def test_task_plan_process_serialization_is_bounded(self) -> None:
        """固定基线模板在进程分发前序列化，不引入终端展示对象。"""
        import pickle
        from strategy_studio.cli.task_config import load_cli_task_plan

        root = Path(__file__).resolve().parents[2]
        plan = load_cli_task_plan(root / "config/cli-hstech-market-signal-perf-test.yaml")
        started = time.perf_counter()
        for _ in range(1000):
            restored = pickle.loads(pickle.dumps(plan))
        self.assertEqual(restored, plan)
        self.assertLess(time.perf_counter() - started, 5.0)

    def test_fixed_pool_bootstrap_keeps_hstech_scope_and_startup_bounded(self) -> None:
        """补齐全球指数合集后，既定恒生科技模板仍只解析 30 只且重复启动不写新版本。"""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from strategy_studio.cli.task_config import load_cli_task_plan
        from strategy_studio.core.runtime_config import load_runtime_config
        from strategy_studio.domains.symbols.service import ensure_fixed_symbol_pools
        from strategy_studio.domains.market_data.targets import _resolve_yahoo_targets

        base_config = section("perf").get("market_signal_base_config")
        if not base_config:
            self.skipTest("请配置 perf.market_signal_base_config 指向隔离数据库运行配置")
        root = Path(__file__).resolve().parents[2]
        config_path = Path(str(base_config))
        if not config_path.is_absolute():
            config_path = root / config_path
        task = load_cli_task_plan(root / "config/cli-hstech-market-signal-perf-test.yaml").tasks[0]
        engine = create_engine(load_runtime_config(config_path).database.url)
        sessions = sessionmaker(engine)
        try:
            with patch("strategy_studio.domains.symbols.service.managed_session", sessions.begin):
                ensure_fixed_symbol_pools()
                started = time.perf_counter()
                result = ensure_fixed_symbol_pools()
                with sessions() as session:
                    specs = _resolve_yahoo_targets(session, symbol=None, symbol_set=task.symbol_pool, limit=None)
                self.assertEqual(result["inserted_pool_count"], 0)
                self.assertEqual(result["inserted_member_count"], 0)
                self.assertEqual(len(specs), 30)
                self.assertTrue(all(spec.symbol.endswith(".HK") for spec in specs))
                self.assertLess(time.perf_counter() - started, 10.0)
        finally:
            engine.dispose()

    def test_hstech_repeated_read_model_rebuild_preserves_rollups(self) -> None:
        """固定恒生科技输入，真实重建两次，检查汇总不重复累加。"""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        from strategy_studio.core.runtime_config import load_runtime_config
        from strategy_studio.persistence.repositories.signal_read_models import rebuild_signal_read_models_for_series
        from tests.perf.pipeline_snapshot import hstech_series_ids, snapshot_pipeline_data

        base_config = section("perf").get("market_signal_base_config")
        if not base_config:
            self.skipTest("请配置 perf.market_signal_base_config 指向隔离数据库运行配置")
        root = Path(__file__).resolve().parents[2]
        config_path = Path(str(base_config))
        if not config_path.is_absolute():
            config_path = root / config_path
        engine = create_engine(load_runtime_config(config_path).database.url)
        try:
            ids = hstech_series_ids(engine)
            previous = snapshot_pipeline_data(engine, ids)
            self.assertIn("signal_segment_pnl_rollups", previous, "隔离库必须包含正式汇总表及触发器")
            for _ in range(2):
                started = time.perf_counter()
                with Session(engine) as session, session.begin():
                    for series_id in ids:
                        rebuild_signal_read_models_for_series(session, series_id=series_id)
                self.assertLessEqual(time.perf_counter() - started, 1800)
                current = snapshot_pipeline_data(engine, ids)
                self.assertEqual(previous, current, "读模型重建改变了历史业务值或重复累加了汇总")
                previous = current
        finally:
            engine.dispose()

    def test_hstech_research_price_incremental_planning_uses_bounded_queries(self) -> None:
        from datetime import timedelta
        from sqlalchemy import create_engine, event, select
        from sqlalchemy.orm import Session
        from strategy_studio.core.runtime_config import load_runtime_config
        from strategy_studio.persistence.models import MarketDataSeries
        from strategy_studio.domains.market_data.derivatives import build_incremental_derivative_plans
        from strategy_studio.domains.market_data.runtime_config import market_data_runtime_config_from_summary
        from tests.perf.pipeline_snapshot import hstech_series_ids

        base_config = section("perf").get("market_signal_base_config")
        if not base_config:
            self.skipTest("请配置 perf.market_signal_base_config 指向隔离数据库运行配置")
        config_path = Path(str(base_config))
        if not config_path.is_absolute():
            config_path = Path(__file__).resolve().parents[2] / config_path
        engine = create_engine(load_runtime_config(config_path).database.url)
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",), period_by_interval=(("1d", ""),),
            indicator_keys=("ema",), signal_keys=("ema_cross_20_100",), source_path="perf",
        )
        runtime = market_data_runtime_config_from_summary(runtime.to_summary())
        try:
            ids = hstech_series_ids(engine)
            with Session(engine, autoflush=False) as session:
                series = list(session.scalars(select(MarketDataSeries).where(MarketDataSeries.id.in_(ids))))
                for item in series:
                    item.content_dirty_from = item.last_bar_time - timedelta(days=4)
                    item.content_change_kind = "correction"
                queries = []
                event.listen(engine, "before_cursor_execute", lambda *args: queries.append(args[2]))
                started = time.perf_counter()
                plans = build_incremental_derivative_plans(session, series=series, runtime_config=runtime)
                self.assertLess(time.perf_counter() - started, 1.0)
                self.assertLessEqual(len(queries), 4)
                self.assertEqual(len(plans), 30)
                self.assertTrue(all(plan["mode"] == "incremental" for plan in plans.values()))
                session.rollback()
        finally:
            engine.dispose()

    def test_hstech_research_price_cli_baseline(self) -> None:
        """完整与最小模块组合运行同一固定模板时，耗时上限与业务数据一致。"""
        from sqlalchemy import create_engine
        from strategy_studio.core.runtime_config import load_runtime_config
        from tests.perf.pipeline_snapshot import hstech_series_ids, snapshot_pipeline_data, assert_read_model_coverage

        root = Path(__file__).resolve().parents[2]
        base_config = section("perf").get("market_signal_base_config")
        if not base_config:
            self.skipTest("请配置 perf.market_signal_base_config 指向隔离数据库运行配置")
        config_path = Path(str(base_config))
        if not config_path.is_absolute():
            config_path = root / config_path
        engine = create_engine(load_runtime_config(config_path).database.url)
        ceiling = float(section("perf").get("market_signal_cli_max_seconds", 1800))
        try:
            series_ids = hstech_series_ids(engine)
            previous = None
            for module_args in ([], ["--modules", "market_data,symbols,indicators,signals"]):
                started = time.perf_counter()
                completed = subprocess.run(
                    [
                        sys.executable, "strategy_studio_cli.py", "--base-config", str(config_path),
                        "--config", "config/cli-hstech-market-signal-perf-test.yaml", *module_args,
                    ],
                    cwd=root, capture_output=True, timeout=ceiling,
                )
                self.assertEqual(completed.returncode, 0, completed.stdout.decode("utf-8", errors="replace")[-3000:] + completed.stderr.decode("utf-8", errors="replace")[-3000:])
                self.assertLessEqual(time.perf_counter() - started, ceiling)
                current = snapshot_pipeline_data(engine, series_ids)
                assert_read_model_coverage(self, current)
                if previous is not None:
                    for table in current:
                        self.assertEqual(previous[table], current[table], f"重复重算改变了 {table} 的业务数据")
                previous = current
        finally:
            engine.dispose()

    def test_5531_fresh_series_plan_without_bar_query(self) -> None:
        symbols = [f"{index:06d}.SZ" for index in range(5531)]
        series_by_symbol = {
            symbol: [SimpleNamespace(id=index + 1, interval="1d", content_revision=9)]
            for index, symbol in enumerate(symbols)
        }
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            source_path="perf.yaml",
        )

        class _Session:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_Session()),
            patch(
                "strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_series_metadata",
                return_value=(series_by_symbol, {}),
            ),
            patch(
                "strategy_studio.domains.market_data.derivative_batches.list_fresh_derivative_series_ids",
                return_value=set(range(1, 5532)),
            ),
            patch("strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_frames") as load_frames,
        ):
            started = time.perf_counter()
            result = _run_pool_derivative_batch(
                symbols=symbols,
                pool_key="cn",
                pool_name="CN",
                runtime_config=runtime,
                compute_workers=8,
                batch_symbols=64,
            )
            elapsed = time.perf_counter() - started

        self.assertEqual(result["symbols_derivatives_skipped_fresh"], 5531)
        self.assertEqual(result["market_data_read_queries"], 0)
        load_frames.assert_not_called()
        ceiling = float(section("perf").get("market_signal_fresh_plan_max_seconds", 1.0))
        self.assertLessEqual(elapsed, ceiling)
