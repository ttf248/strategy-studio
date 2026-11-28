"""cli.platform_commands 不再硬编码引用 ``domains/infrastructure`` 哨兵。

确认 ``strategy_studio.cli.platform_commands`` 中的源码不再出现

- ``strategy_studio.domains.market_data.sync``
- ``strategy_studio.domains.market_data.universe_service``
- ``strategy_studio.persistence.bootstrap``

字面量 —— 这些能力已迁到 ``application.use_cases.database_diagnostics`` /
``application.use_cases.market_data``，CLI 与未来调用方共享同一
入口。

使用纯文本扫描而不是 ``ast.parse``，原因：handler 通过
``_import_platform_module(..., "sync-now")`` 的字符串在运行期才解
析模块路径，AST 看 import 抓不到运行时传入的具体模块名。
"""

from __future__ import annotations

import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TARGET_PY = PROJECT_ROOT / "strategy_studio" / "cli" / "platform_commands.py"


FORBIDDEN_LITERALS: tuple[tuple[str, str], ...] = (
    (
        "strategy_studio.domains.market_data.sync",
        "application.use_cases.market_data.sync_market_data",
    ),
    (
        "strategy_studio.domains.market_data.universe_service",
        "application.use_cases.market_data.refresh_market_universe / refresh_all_market_universes",
    ),
    (
        "strategy_studio.persistence.bootstrap",
        "application.use_cases.database_diagnostics.bootstrap_database",
    ),
)


class PlatformCommandsMarketDataDomainImportTests(unittest.TestCase):
    def test_does_not_reference_forbidden_submodules(self) -> None:
        source = TARGET_PY.read_bytes().decode("utf-8-sig")
        for forbidden, suggested in FORBIDDEN_LITERALS:
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(
                    forbidden,
                    source,
                    msg=(
                        f"platform_commands.py 不再硬编码引用 {forbidden}；"
                        f"请改走 {suggested}。"
                    ),
                )


if __name__ == "__main__":
    unittest.main()
