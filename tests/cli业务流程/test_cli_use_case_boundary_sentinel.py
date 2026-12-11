"""CLI → use_case 边界哨兵：把"哪些 handler 必须走 use_case"用机器可读
方式锁住，便于后续把 ``handle_init_db`` / ``handle_rebuild_coverage`` /
``handle_indicators_backfill`` 等迁移到 use_case 层。

约定：

- ``MIGRATED_HANDLERS``：已经通过 application.use_cases 触达业务的 handler；
- ``FORBIDDEN_DOMAIN_IMPORTS``：这些函数名仍出现且由 handler 直接 import 时，
  即视为回归。

注：本测试不是禁止所有 ``from strategy_studio.domains``，因为 CLI 命令里
仍需要 ``BacktestRequest`` / ``is_intraday_interval`` 这种纯类型 / 工具
import。只有"业务调用"必须收敛到 use_case。
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path


_CLI_PLATFORM_FILE = Path("strategy_studio/cli/platform_commands.py")


_FORBIDDEN_DOMAIN_IMPORTS: tuple[tuple[str, str], ...] = (
    (
        r"strategy_studio\.domains\.platform_ops.*fetch_platform_status",
        "handle_check_runtime 必须改用 application.use_cases.platform_ops.get_platform_status",
    ),
    (
        r"strategy_studio\.domains\.platform_ops.*fetch_database_diagnostics",
        "handle_check_db 必须改用 application.use_cases.database_diagnostics.check_database",
    ),
    (
        r"strategy_studio\.domains\.platform_ops.*fetch_platform_health_check",
        "handle_check_runtime 必须改用 application.use_cases.platform_ops.get_platform_health_check",
    ),
)


_MIGRATED_HANDLERS: tuple[str, ...] = (
    "handle_check_db",
    "handle_check_runtime",
    "handle_list_read_use_cases",
)


class UseCaseBoundarySentinelTests(unittest.TestCase):
    def test_forbidden_domain_imports_absent(self) -> None:
        text = _CLI_PLATFORM_FILE.read_text(encoding="utf-8")
        offenders: list[str] = []
        for pattern, hint in _FORBIDDEN_DOMAIN_IMPORTS:
            if re.search(pattern, text):
                offenders.append(f"{pattern} :: {hint}")
        self.assertEqual(
            offenders,
            [],
            "以下 CLI 路径仍直接 import domain，请改走 use_case：\n"
            + "\n".join(offenders),
        )

    def test_migrated_handlers_are_documented_in_sentinel(self) -> None:
        """确保 _MIGRATED_HANDLERS 中每个 handler 都能在 platform_commands.py 中找到。

        若 handler 被改名 / 删除，本测试会失败，提示更新哨兵名单。
        """

        text = _CLI_PLATFORM_FILE.read_text(encoding="utf-8")
        for handler in _MIGRATED_HANDLERS:
            self.assertRegex(
                text,
                rf"def {handler}\b",
                msg=f"{handler} 不在 cli/platform_commands.py，"
                "请更新 _MIGRATED_HANDLERS 哨兵名单。",
            )

    def test_sentinel_patterns_are_well_formed(self) -> None:
        """哨兵 pattern 必须能编译；防止误写不可执行正则。"""

        for pattern, _hint in _FORBIDDEN_DOMAIN_IMPORTS:
            try:
                re.compile(pattern)
            except re.error as exc:  # pragma: no cover - 哨兵自我保护
                self.fail(f"哨兵 pattern {pattern!r} 编译失败：{exc}")