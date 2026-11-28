"""cli.main import 边界哨兵。

确认 ``strategy_studio.cli.main`` 不再直接 ``from strategy_studio.domains.*``
导入那些已经被 use_case 取代的低层函数。``handle_market`` 仍调
``submit_market_backtest`` 是允许的，故白名单仅保留这一个名字。

一旦后续把 market 也搬上 use_case，再把这个白名单收紧。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAIN_PY = PROJECT_ROOT / "strategy_studio" / "cli" / "main.py"

# 这些名字早已被 use_case 取代，cli/main.py 不应再从 domains.* 顶层 import。
FORBIDDEN_DOMAIN_NAMES: set[str] = {
    "BacktestRequest",
    "execute_next_job",
    "fetch_job",
    "is_intraday_interval",
    "list_symbol_pool_keys",
    "list_symbol_pool_members_as_specs",
    "managed_session",
    "strategy_display_name",
    "submit_backtest",
    "sync_market_data",
}
# 这些名字仍然在 main 里被允许直接 import（market 子命令）。
ALLOWED_DOMAIN_NAMES: set[str] = set()


def _parse_imported_names(source: str) -> set[str]:
    """从 ``from X import a, b`` 语法中提取顶层导入的符号名集合。"""

    tree = ast.parse(source)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if not module.startswith("strategy_studio.domains"):
                continue
            for alias in node.names:
                names.add(alias.asname or alias.name)
    return names


class CliMainImportsTests(unittest.TestCase):
    def test_does_not_import_orphan_domain_names(self) -> None:
        source = MAIN_PY.read_bytes().decode("utf-8-sig")
        imported = _parse_imported_names(source)
        offenders = imported & FORBIDDEN_DOMAIN_NAMES
        self.assertEqual(
            offenders,
            set(),
            msg=(
                "cli/main.py 不再需要直接 import 以下 domains 符号（已被 use_case 替代）："
                f"{sorted(offenders)}。如仍需，请先评估是放进 use_case 还是本轮让出。"
            ),
        )

    def test_allows_only_market_backtest_submission(self) -> None:
        """market 子命令仍依赖 ``submit_market_backtest``，哨兵不删除这条合法引用。"""

        source = MAIN_PY.read_bytes().decode("utf-8-sig")
        imported = _parse_imported_names(source)
        domains_imports = imported
        # 仅允许白名单
        unexpected = domains_imports - ALLOWED_DOMAIN_NAMES - FORBIDDEN_DOMAIN_NAMES
        # 上面断言主要关注"白名单外，引用了 domains.*"——任何意外符号都应再次评估。
        self.assertEqual(
            unexpected,
            set(),
            msg=(
                "出现未在白名单 / 禁列中的 domains 顶级符号："
                f"{sorted(unexpected)}。如确认合法，请把它加入 ALLOWED_DOMAIN_NAMES 并写注释。"
            ),
        )


if __name__ == "__main__":
    unittest.main()
