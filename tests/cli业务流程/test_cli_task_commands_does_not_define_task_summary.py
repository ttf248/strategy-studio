"""cli.task_commands 不再定义私有 _task_summary 哨兵。

确认 ``strategy_studio.cli.task_commands`` 不再自己定义
``_task_summary`` —— 共享版本已搬到 ``cli/_presenters.format_task_summary_line``，
避免出现"两份实现各演各的"。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
TASK_COMMANDS_PY = PROJECT_ROOT / "strategy_studio" / "cli" / "task_commands.py"


def _parse_top_level_defs(source: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


class TaskCommandsDefsTests(unittest.TestCase):
    def test_does_not_define_private_task_summary(self) -> None:
        source = TASK_COMMANDS_PY.read_bytes().decode("utf-8-sig")
        defined = _parse_top_level_defs(source)
        self.assertNotIn(
            "_task_summary",
            defined,
            msg=(
                "task_commands.py 不再自己实现 _task_summary；请直接调用 "
                "cli._presenters.format_task_summary_line。"
            ),
        )


if __name__ == "__main__":
    unittest.main()
