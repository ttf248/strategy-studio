"""cli._presenters.format_database_diagnostics_lines 单测。

把 ``handle_check_db`` 中"按字段是否为空决定是否打印"的格式化逻辑提到
共享 presenter：

- 永远打印 5 个核心字段（status / url / configured_database / admin_database
  / database_exists）；
- ``current_database``、``alembic_revision``、``alembic_head`` 任一存在则
  打印迁移状态行；
- ``table_count`` 不为 None 时打印；
- ``table_preview`` / ``peer_databases`` 非空时打印；
- ``error`` / ``admin_error`` 存在时打印。

测试不依赖 stdout，方便对比。
"""

from __future__ import annotations

import unittest


class FormatDatabaseDiagnosticsLinesTests(unittest.TestCase):
    def test_minimal_payload_renders_core_fields(self) -> None:
        from strategy_studio.cli._presenters import format_database_diagnostics_lines

        payload = {
            "status": "ok",
            "url": "postgres://x",
            "configured_database": "studio",
            "admin_database": "postgres",
            "database_exists": True,
        }
        lines = format_database_diagnostics_lines(payload)
        self.assertEqual(lines[0], "数据库检查状态：ok")
        self.assertIn("目标连接：postgres://x", lines)
        self.assertIn("目标数据库：studio", lines)
        self.assertIn("管理员数据库：postgres", lines)
        self.assertIn("数据库是否存在：True", lines)

    def test_migration_block_renders_when_relevant(self) -> None:
        from strategy_studio.cli._presenters import format_database_diagnostics_lines

        payload = {
            "status": "ok",
            "url": "x",
            "configured_database": "x",
            "admin_database": "x",
            "database_exists": True,
            "alembic_revision": "abc",
            "alembic_head": "abc",
            "migration_state": "head",
        }
        lines = format_database_diagnostics_lines(payload)
        joined = "\n".join(lines)
        self.assertIn("迁移状态：head", joined)
        self.assertIn("current=abc", joined)
        self.assertIn("head=abc", joined)

    def test_table_count_and_preview_render(self) -> None:
        from strategy_studio.cli._presenters import format_database_diagnostics_lines

        payload = {
            "status": "ok",
            "url": "x",
            "configured_database": "x",
            "admin_database": "x",
            "database_exists": True,
            "table_count": 8,
            "table_preview": ["a", "b"],
            "peer_databases": ["studio", "studio_dev"],
        }
        joined = "\n".join(format_database_diagnostics_lines(payload))
        self.assertIn("公共表数量：8", joined)
        self.assertIn("表预览：a, b", joined)
        self.assertIn("实例内数据库：studio, studio_dev", joined)

    def test_error_and_admin_error_render(self) -> None:
        from strategy_studio.cli._presenters import format_database_diagnostics_lines

        payload = {
            "status": "failed",
            "url": "x",
            "configured_database": "x",
            "admin_database": "x",
            "database_exists": False,
            "error": "boom",
            "admin_error": "no admin",
        }
        joined = "\n".join(format_database_diagnostics_lines(payload))
        self.assertIn("错误：boom", joined)
        self.assertIn("管理员连接错误：no admin", joined)


class DatabaseDiagnosticsExitCodeTests(unittest.TestCase):
    def test_returns_zero_only_when_all_criteria_pass(self) -> None:
        from strategy_studio.cli._presenters import database_diagnostics_exit_code

        payload = {"status": "ok", "database_exists": True, "migration_state": "head"}
        self.assertEqual(database_diagnostics_exit_code(payload), 0)

        # 任一条件不满足
        self.assertEqual(database_diagnostics_exit_code({**payload, "status": "failed"}), 1)
        self.assertEqual(database_diagnostics_exit_code({**payload, "database_exists": False}), 1)
        self.assertEqual(database_diagnostics_exit_code({**payload, "migration_state": "lag"}), 1)