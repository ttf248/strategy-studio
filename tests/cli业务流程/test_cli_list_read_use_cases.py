"""验证 ``platform list-read-use-cases`` 命令可以打印注册表。"""

from __future__ import annotations

import argparse
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch


class CliListReadUseCasesTests(unittest.TestCase):
    def test_health_output_uses_package_export(self) -> None:
        from strategy_studio.cli.platform_commands import handle_list_read_use_cases

        health = {"status": "ok", "failed": 0, "modules": []}
        with patch(
            "strategy_studio.application.use_cases.health_check", return_value=health
        ):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                rc = handle_list_read_use_cases(argparse.Namespace(health=True, json=False))

        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buffer.getvalue()), health)

    def test_text_output_groups_by_module(self) -> None:
        from strategy_studio.cli.platform_commands import handle_list_read_use_cases

        fake_rows = [
            ("dashboard", "get_dashboard_snapshot"),
            ("reports", "list_reports"),
            ("reports", "get_report_detail"),
        ]

        with patch(
            "strategy_studio.application.use_cases.list_read_use_case_functions",
            return_value=fake_rows,
        ):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                rc = handle_list_read_use_cases(argparse.Namespace(json=False))

        self.assertEqual(rc, 0)
        out = buffer.getvalue()
        self.assertIn("dashboard", out)
        self.assertIn(".get_dashboard_snapshot", out)
        self.assertIn("reports", out)
        self.assertIn(".list_reports", out)

    def test_json_output_emits_array(self) -> None:
        from strategy_studio.cli.platform_commands import handle_list_read_use_cases

        fake_rows = [
            ("dashboard", "get_dashboard_snapshot"),
        ]

        with patch(
            "strategy_studio.application.use_cases.list_read_use_case_functions",
            return_value=fake_rows,
        ):
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                rc = handle_list_read_use_cases(argparse.Namespace(json=True))

        self.assertEqual(rc, 0)
        data = json.loads(buffer.getvalue())
        self.assertEqual(data, [{"module": "dashboard", "function": "get_dashboard_snapshot"}])
