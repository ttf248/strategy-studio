"""验证 ``handle_check_db`` 已经走 application.use_cases.database_diagnostics。

CLI 改造期间容易被回滚到 ``domains.platform_ops`` 直接 import；本测试作为
回归哨兵。
"""

from __future__ import annotations

import argparse
import unittest
from unittest.mock import patch


class CliCheckDbUseCaseTests(unittest.TestCase):
    def test_check_db_json_uses_database_diagnostics_use_case(self) -> None:
        from strategy_studio.cli.platform_commands import handle_check_db

        expected = {
            "status": "ok",
            "url": "postgres://example",
            "configured_database": "strategy_studio",
            "database_exists": True,
            "admin_database": "postgres",
            "alembic_head": "head123",
            "alembic_revision": "head123",
            "migration_state": "head",
            "table_count": 10,
            "table_preview": [],
            "peer_databases": [],
        }

        with patch(
            "strategy_studio.application.use_cases.database_diagnostics.fetch_database_diagnostics",
            return_value=expected,
        ):
            rc = handle_check_db(argparse.Namespace(json=False))

        self.assertEqual(rc, 0)