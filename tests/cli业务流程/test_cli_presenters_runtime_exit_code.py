"""cli._presenters.runtime_exit_code 单测。

把 cli/platform_commands.py::_runtime_exit_code 抽到共享 presenter。
判定口径：

- database.status == 'ok'；
- market_data_runtime 下每个子项 status == 'ok'；
- heartbeats 至少要包含 'worker' 且 running；
- 全部满足返回 0，否则 1。
"""

from __future__ import annotations

import unittest


class RuntimeExitCodeTests(unittest.TestCase):
    def test_returns_zero_when_all_sections_ok(self) -> None:
        from strategy_studio.cli._presenters import runtime_exit_code

        payload = {
            "database": {"status": "ok"},
            "market_data_runtime": {"yahoo": {"status": "ok"}},
            "heartbeats": [{"service_name": "worker", "status": "running"}],
        }
        self.assertEqual(runtime_exit_code(payload), 0)

    def test_returns_one_when_database_not_ok(self) -> None:
        from strategy_studio.cli._presenters import runtime_exit_code

        payload = {
            "database": {"status": "failed"},
            "market_data_runtime": {"yahoo": {"status": "ok"}},
            "heartbeats": [{"service_name": "worker", "status": "running"}],
        }
        self.assertEqual(runtime_exit_code(payload), 1)

    def test_returns_one_when_market_data_runtime_section_failed(self) -> None:
        from strategy_studio.cli._presenters import runtime_exit_code

        payload = {
            "database": {"status": "ok"},
            "market_data_runtime": {"yahoo": {"status": "failed"}},
            "heartbeats": [{"service_name": "worker", "status": "running"}],
        }
        self.assertEqual(runtime_exit_code(payload), 1)

    def test_returns_one_when_worker_heartbeat_missing(self) -> None:
        from strategy_studio.cli._presenters import runtime_exit_code

        payload = {
            "database": {"status": "ok"},
            "market_data_runtime": {"yahoo": {"status": "ok"}},
            "heartbeats": [
                {"service_name": "scheduler", "status": "running"},
            ],
        }
        self.assertEqual(runtime_exit_code(payload), 1)

    def test_required_services_are_configurable(self) -> None:
        from strategy_studio.cli._presenters import runtime_exit_code

        payload = {
            "database": {"status": "ok"},
            "market_data_runtime": {"yahoo": {"status": "ok"}},
            "heartbeats": [
                {"service_name": "worker", "status": "running"},
                {"service_name": "scheduler", "status": "running"},
            ],
        }
        self.assertEqual(runtime_exit_code(payload, required_services={"worker", "scheduler"}), 0)
        self.assertEqual(runtime_exit_code(payload, required_services={"worker", "scheduler", "watcher"}), 1)

    def test_handles_missing_sections_gracefully(self) -> None:
        from strategy_studio.cli._presenters import runtime_exit_code

        self.assertEqual(runtime_exit_code({}), 1)
        self.assertEqual(runtime_exit_code({"database": "oops"}), 1)