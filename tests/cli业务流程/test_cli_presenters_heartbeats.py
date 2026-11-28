"""cli._presenters.running_heartbeat_services 单测。

把 cli/platform_commands.py 中内嵌的 ``_running_heartbeat_services``
helper 提到共享 presenters 模块；保持纯函数语义，喂入 platform status
payload 即可得到正在 running 的服务集合（小写化）。
"""

from __future__ import annotations

import unittest


class RunningHeartbeatServicesTests(unittest.TestCase):
    def test_returns_empty_when_heartbeats_missing(self) -> None:
        from strategy_studio.cli._presenters import running_heartbeat_services

        self.assertEqual(running_heartbeat_services({}), set())
        self.assertEqual(running_heartbeat_services({"heartbeats": "oops"}), set())

    def test_collects_only_running_rows_with_lowercased_service(self) -> None:
        from strategy_studio.cli._presenters import running_heartbeat_services

        payload = {
            "heartbeats": [
                {"service_name": "Worker", "status": "running"},
                {"service_name": "API", "status": "running"},
                {"service_name": "scheduler", "status": "stopped"},
                {"service_name": "", "status": "running"},
                "not-a-dict",
                {"service_name": "WATCHER", "status": "running"},
                {"service_name": "  api  ", "status": "running"},
            ]
        }
        self.assertEqual(
            running_heartbeat_services(payload),
            {"worker", "api", "watcher"},
        )

    def test_drops_unnamed_services(self) -> None:
        from strategy_studio.cli._presenters import running_heartbeat_services

        payload = {"heartbeats": [{"service_name": "  ", "status": "running"}]}
        self.assertEqual(running_heartbeat_services(payload), set())