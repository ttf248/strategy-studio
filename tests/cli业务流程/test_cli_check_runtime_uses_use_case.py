"""验证 ``handle_check_runtime`` 已经走 application.use_cases.platform_ops。

CLI 改造期间容易被回滚到 ``domains.platform_ops`` 直接 import；本测试作为
回归哨兵，强制 CLI 必须先经 use_case。
"""

from __future__ import annotations

import argparse
import json
import unittest
from unittest.mock import patch


class CliCheckRuntimeUseCaseTests(unittest.TestCase):
    def test_check_runtime_json_uses_platform_ops_use_case(self) -> None:
        from strategy_studio.cli.platform_commands import handle_check_runtime

        expected = {
            "api": {"status": "ok", "base_url": "http://127.0.0.1:8000"},
            "frontend": {"status": "ok", "base_url": "http://127.0.0.1:3000"},
            "database": {"status": "ok"},
            "queue": {"queued": 0, "running": 0},
            "market_data_runtime": {"yahoo": {"status": "ok"}},
            "heartbeats": [
                {"service_name": "worker", "status": "running", "age_seconds": 1.0}
            ],
        }

        with patch(
            "strategy_studio.application.use_cases.platform_ops.get_platform_status",
            return_value=expected,
        ) as mock_status:
            rc = handle_check_runtime(argparse.Namespace(json=True))

        self.assertEqual(rc, 0)
        mock_status.assert_called_once_with()

    def test_check_runtime_non_json_uses_use_case(self) -> None:
        from strategy_studio.cli.platform_commands import handle_check_runtime

        expected = {
            "api": {"status": "ok"},
            "frontend": {"status": "ok"},
            "database": {"status": "ok", "configured_database": "x"},
            "queue": {"queued": 0, "running": 0},
            "market_data_runtime": {"yahoo": {"status": "ok"}},
            "heartbeats": [
                {"service_name": "worker", "status": "running", "age_seconds": 1.0}
            ],
        }

        with patch(
            "strategy_studio.application.use_cases.platform_ops.get_platform_status",
            return_value=expected,
        ):
            rc = handle_check_runtime(argparse.Namespace(json=False))

        # 全部字段都是 ok / running ⇒ 退出码 0
        self.assertEqual(rc, 0)
