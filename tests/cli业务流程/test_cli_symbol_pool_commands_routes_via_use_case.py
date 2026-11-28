"""cli.symbol_pool_commands 经 use_case 触发标的池 update 哨兵。

确认 ``strategy_studio.cli.symbol_pool_commands`` 不再直接 import
``domains.symbols.pool_updaters.update_symbol_pool`` /
``domains.symbols.service.ensure_fixed_symbol_pools`` —— 这两份实现细
节已迁到 ``application.use_cases.symbols``，CLI handler 与未来 API
共享同一入口。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TARGET_PY = PROJECT_ROOT / "strategy_studio" / "cli" / "symbol_pool_commands.py"


def _imported_from_module(source: str, module: str) -> set[str]:
    """提取 ``from <module> import ...`` 名字集合。"""

    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.module != module:
            continue
        for alias in node.names:
            imported.add(alias.name)
    return imported


class SymbolPoolCommandsDomainImportTests(unittest.TestCase):
    def test_does_not_import_update_symbol_pool_directly(self) -> None:
        source = TARGET_PY.read_bytes().decode("utf-8-sig")
        imported = _imported_from_module(
            source,
            "strategy_studio.domains.symbols.pool_updaters",
        )
        self.assertNotIn(
            "update_symbol_pool",
            imported,
            msg=(
                "symbol_pool_commands.py 不再直接 import "
                "domains.symbols.pool_updaters.update_symbol_pool；请改走 "
                "application.use_cases.symbols.refresh_symbol_pool。"
            ),
        )

    def test_does_not_import_ensure_fixed_symbol_pools_directly(self) -> None:
        source = TARGET_PY.read_bytes().decode("utf-8-sig")
        imported = _imported_from_module(
            source,
            "strategy_studio.domains.symbols.service",
        )
        self.assertNotIn(
            "ensure_fixed_symbol_pools",
            imported,
            msg=(
                "symbol_pool_commands.py 不再直接 import "
                "domains.symbols.service.ensure_fixed_symbol_pools；请改走 "
                "application.use_cases.symbols.ensure_fixed_symbol_pools。"
            ),
        )


if __name__ == "__main__":
    unittest.main()
