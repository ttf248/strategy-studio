"""cli.main 内部转发 shim 哨兵。

确认 ``strategy_studio.cli.main`` 不再定义 ``_add_strategy_arguments`` /
``_add_execution_arguments`` / ``_resolve_jobs`` / ``_resolve_batch_symbols``
四个仅转发到 ``cli._arg_helpers`` 的私有函数。这些 shim 仅 main.py 内部
使用，删掉之后 main.py 直接调共享 helper，既减少层级，也让 handler/
parser 走同一份契约。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAIN_PY = PROJECT_ROOT / "strategy_studio" / "cli" / "main.py"


FORBIDDEN_PRIVATE_SHIMS: set[str] = {
    "_add_strategy_arguments",
    "_add_execution_arguments",
    "_resolve_jobs",
    "_resolve_batch_symbols",
}


def _parse_top_level_defs(source: str) -> set[str]:
    tree = ast.parse(source)
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


class CliMainInternalShimsTests(unittest.TestCase):
    def test_does_not_define_internal_forwarding_shims(self) -> None:
        source = MAIN_PY.read_bytes().decode("utf-8-sig")
        defined = _parse_top_level_defs(source)
        offenders = defined & FORBIDDEN_PRIVATE_SHIMS
        self.assertEqual(
            offenders,
            set(),
            msg=(
                "cli/main.py 不再需要这些内部转发 shim（它们只转发到 cli._arg_helpers 共享 helper）："
                f"{sorted(offenders)}。请直接调用共享 helper。"
            ),
        )


if __name__ == "__main__":
    unittest.main()
