from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from strategy_studio.cli.main import build_parser
from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.runtime.platform import PlatformRuntime, RuntimeOptions


class PlatformRuntimeTests(unittest.TestCase):
    """统一后端只启动 WorkPool 一套组件，并能按确定顺序关闭。"""

    def setUp(self) -> None:
        warmer = patch("strategy_studio.runtime.platform.prewarm_runtime_caches")
        worker = patch("strategy_studio.application.tasks.dca_pool_worker.PoolWorker")
        self.warmer = warmer.start()
        self.dca_worker = worker.start().return_value
        self.dca_worker.thread.is_alive.return_value = False
        self.addCleanup(warmer.stop)
        self.addCleanup(worker.stop)

    def test_cli_only_exposes_unified_backend_entry(self) -> None:
        parser = build_parser()
        serve = parser.parse_args(
            [
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                "8010",
                "--max-processes",
                "4",
            ]
        )
        self.assertEqual(serve.command, "serve")
        self.assertEqual(serve.max_processes, 4)

        for removed_command in ("api", "worker", "scheduler"):
            with self.assertRaises(SystemExit):
                parser.parse_args([removed_command])

    @patch("strategy_studio.runtime.platform.shutdown_logging")
    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_start_and_stop_manage_components_once(self, work_pool_class, shutdown_logging) -> None:
        pool = MagicMock()
        work_pool_class.return_value = pool
        options = RuntimeOptions(max_processes=3, poll_interval_seconds=0.5, shutdown_timeout_seconds=0.2)

        runtime = PlatformRuntime(options)
        runtime.start()
        runtime.start()

        work_pool_class.assert_called_once_with(
            max_processes=3, poll_interval_seconds=0.5, runtime_config_path=None,
            enabled_queues=("market_data", "backtest"), module_graph=runtime.module_graph,
            runtime_config=get_runtime_config(),
        )
        self.assertIsNotNone(runtime._work_thread)

        runtime.stop()
        pool.request_stop.assert_called_once_with()
        self.dca_worker.start.assert_called_once_with()
        self.dca_worker.close.assert_called_once_with()
        shutdown_logging.assert_called_once_with()

    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_stop_before_start_is_safe(self, work_pool_class) -> None:
        runtime = PlatformRuntime(RuntimeOptions())
        runtime.stop()
        work_pool_class.return_value.request_stop.assert_not_called()

    @patch("strategy_studio.runtime.platform.shutdown_logging")
    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_stop_skips_logging_shutdown_when_work_thread_is_still_alive(
        self,
        work_pool_class,
        shutdown_logging,
    ) -> None:
        runtime = PlatformRuntime(RuntimeOptions(shutdown_timeout_seconds=0.01))
        runtime._started = True
        runtime._work_thread = MagicMock()
        runtime._work_thread.is_alive.return_value = True

        runtime.stop()

        work_pool_class.return_value.request_stop.assert_called_once_with()
        shutdown_logging.assert_not_called()
        self.assertTrue(runtime._started)
        self.assertIsNotNone(runtime._work_thread)

    @patch("strategy_studio.runtime.platform.shutdown_logging")
    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_start_failure_closes_already_started_work_pool(self, work_pool_class, shutdown_logging) -> None:
        self.warmer.side_effect = RuntimeError("warmup failed")
        runtime = PlatformRuntime(RuntimeOptions(shutdown_timeout_seconds=0.2))
        with self.assertRaisesRegex(RuntimeError, "warmup failed"):
            runtime.start()
        work_pool_class.return_value.request_stop.assert_called_once_with()
        self.assertFalse(runtime._started)
        self.assertIsNone(runtime._work_thread)
        self.dca_worker.start.assert_not_called()
        shutdown_logging.assert_called_once_with()

    @patch("strategy_studio.runtime.platform.shutdown_logging")
    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_dca_worker_start_failure_reclaims_started_host(self, work_pool_class, shutdown_logging) -> None:
        self.dca_worker.start.side_effect = RuntimeError("cannot start DCA worker")
        self.dca_worker.thread.ident = None
        runtime = PlatformRuntime(RuntimeOptions(shutdown_timeout_seconds=0.2))
        with self.assertRaisesRegex(RuntimeError, "cannot start DCA worker"):
            runtime.start()
        self.warmer.assert_called_once()
        work_pool_class.return_value.request_stop.assert_called_once()
        self.dca_worker.close.assert_not_called()  # 未启动的线程不能 join。
        self.assertFalse(runtime._started)
        self.assertIsNone(runtime._work_thread)
        self.assertIsNone(runtime._dca_worker)
        shutdown_logging.assert_called_once()

    @patch("strategy_studio.runtime.platform.shutdown_logging")
    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_slow_dca_shutdown_keeps_host_active_until_it_finishes(self, _work_pool, shutdown_logging) -> None:
        runtime = PlatformRuntime(RuntimeOptions(shutdown_timeout_seconds=0.2))
        runtime.start()
        self.dca_worker.thread.is_alive.return_value = True
        runtime.stop()
        self.assertTrue(runtime._started)
        self.assertIs(runtime._dca_worker, self.dca_worker)
        shutdown_logging.assert_not_called()
        runtime.start()
        self.dca_worker.start.assert_called_once_with()
        self.dca_worker.thread.is_alive.return_value = False
        runtime.stop()
        self.assertFalse(runtime._started)
        shutdown_logging.assert_called_once_with()

    @patch("strategy_studio.runtime.platform.shutdown_logging")
    @patch("strategy_studio.runtime.platform.WorkPool")
    def test_restart_rebuilds_closed_work_pool(self, work_pool_class, _shutdown_logging) -> None:
        runtime = PlatformRuntime(RuntimeOptions(shutdown_timeout_seconds=0.2))
        runtime.start()
        runtime.stop()
        runtime.start()
        runtime.stop()
        self.assertEqual(work_pool_class.call_count, 2)


if __name__ == "__main__":
    unittest.main()
