"""application.use_cases.database_diagnostics.bootstrap_database 单测。

锁住 init-db 的 use_case 薄包装：

- 内部 lazy import strategy_studio.persistence.bootstrap，不在
  ``database_diagnostics`` 模块 import 时连带触发；
- bootstrap_database 调用 persistence.bootstrap.initialize_database
  并返回 database_name。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch


class BootstrapDatabaseUseCaseTests(unittest.TestCase):
    def test_returns_database_name_and_delegates(self) -> None:
        from strategy_studio.application.use_cases import database_diagnostics

        with patch(
            "strategy_studio.persistence.bootstrap.initialize_database",
            return_value="etf_strategy_dev",
        ) as init_db:
            result = database_diagnostics.bootstrap_database()

        init_db.assert_called_once_with()
        self.assertEqual(result, "etf_strategy_dev")

    def test_does_not_import_persistence_bootstrap_at_module_load(self) -> None:
        """``database_diagnostics`` 模块 import 时不应触发 persistence.bootstrap。"""

        import importlib
        import sys

        sys.modules.pop(
            "strategy_studio.persistence.bootstrap",
            None,
        )
        importlib.import_module(
            "strategy_studio.application.use_cases.database_diagnostics"
        )
        self.assertNotIn(
            "strategy_studio.persistence.bootstrap",
            sys.modules,
            msg=(
                "database_diagnostics 模块 import 时不应加载 persistence.bootstrap；"
                "请保持 bootstrap_database() 函数内 lazy import。"
            ),
        )


if __name__ == "__main__":
    unittest.main()
