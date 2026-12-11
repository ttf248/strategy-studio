"""api/routes/platform_ops.py 异常转换哨兵。

确认 ``platform.py`` 内不再裸写
``raise HTTPException(status_code=400|409|502, detail=str(exc)) from exc``，
全部走 :func:`strategy_studio.api._http_errors.raise_http_from_exception`。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PLATFORM_PY = PROJECT_ROOT / "strategy_studio" / "api" / "routes" / "platform_ops.py"


FORBIDDEN_RAISE_PATTERNS: set[str] = {
    "raise HTTPException(status_code=400, detail=str(exc)) from exc",
    "raise HTTPException(status_code=409, detail=str(exc)) from exc",
    "raise HTTPException(status_code=502, detail=str(exc)) from exc",
}


def _parse_raise_statements(source: str) -> set[str]:
    tree = ast.parse(source)
    snippets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            try:
                snippets.add(ast.unparse(node).strip())
            except Exception:
                continue
    return snippets


class PlatformHttpRaiseTests(unittest.TestCase):
    def test_does_not_raise_http_exception_directly(self) -> None:
        source = PLATFORM_PY.read_bytes().decode("utf-8-sig")
        snippets = _parse_raise_statements(source)
        offenders = snippets & FORBIDDEN_RAISE_PATTERNS
        self.assertEqual(
            offenders,
            set(),
            msg=(
                "platform.py 不再裸写 raise HTTPException(400|409|502, str(exc))；"
                f"请改用 raise_http_from_exception。命中：{sorted(offenders)}"
            ),
        )


if __name__ == "__main__":
    unittest.main()
