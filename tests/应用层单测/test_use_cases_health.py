"""use_cases.health 模块测试。"""

from __future__ import annotations

import unittest


class UseCaseHealthTests(unittest.TestCase):
    def test_package_exports_health_check(self) -> None:
        from strategy_studio.application.use_cases import health_check

        payload = health_check()
        self.assertEqual(payload["status"], "ok")

    def test_health_check_returns_ok_for_known_modules(self) -> None:
        from strategy_studio.application.use_cases._health import health_check

        payload = health_check()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["failed"], 0)
        self.assertGreater(payload["total"], 0)
        module_names = {row["module"] for row in payload["modules"]}
        self.assertIn("dashboard", module_names)
        self.assertIn("reports", module_names)

    def test_health_check_modules_have_function_count(self) -> None:
        from strategy_studio.application.use_cases._health import health_check

        payload = health_check()
        for row in payload["modules"]:
            self.assertGreater(row["function_count"], 0, row)
