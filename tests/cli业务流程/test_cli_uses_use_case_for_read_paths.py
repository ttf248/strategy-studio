"""Lint-style 哨兵：``strategy_studio.cli.platform_commands`` 中读数据 handler
必须通过 ``strategy_studio.application.use_cases.*`` 走，**禁止**直接 import
``strategy_studio.domains.platform_ops`` / ``strategy_studio.domains.*.service``。

这是一条架构规约的"机器可读版本"——当 handler 退回旧路径时本测试立即报警。
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path


_CLI_FILE = Path("strategy_studio/cli/platform_commands.py")
_FORBIDDEN_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        r"strategy_studio\.domains\.platform_ops.*fetch_platform_status",
        "handle_check_runtime 必须改用 application.use_cases.platform_ops.get_platform_status",
    ),
    (
        r"strategy_studio\.domains\.platform_ops.*fetch_database_diagnostics",
        "handle_check_db 必须改用 application.use_cases.database_diagnostics.check_database",
    ),
)


class CliUseCaseGuardTests(unittest.TestCase):
    def test_forbidden_domain_imports_absent(self) -> None:
        text = _CLI_FILE.read_text(encoding="utf-8")
        offenders: list[str] = []
        for pattern, hint in _FORBIDDEN_PATTERNS:
            if re.search(pattern, text):
                offenders.append(f"{pattern} :: {hint}")
        self.assertEqual(
            offenders,
            [],
            "以下 CLI 路径仍直接 import domain，请改走 use_case：\n"
            + "\n".join(offenders),
        )