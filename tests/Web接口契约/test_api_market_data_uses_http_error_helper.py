"""api/routes/market_data.py 异常转换哨兵。

确认 ``market_data.py`` 内不再裸写
``raise HTTPException(status_code=400, detail=str(exc)) from exc``，
全部走 :func:`strategy_studio.api._http_errors.raise_http_from_exception`
统一映射。一旦后续新加路由又偷懒写裸 raise，哨兵拍红。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
MARKET_DATA_PY = PROJECT_ROOT / "strategy_studio" / "api" / "routes" / "market_data.py"


FORBIDDEN_RAISE_PATTERNS: set[str] = {
    "raise HTTPException(status_code=400, detail=str(exc)) from exc",
    "raise HTTPException(status_code=409, detail=str(exc)) from exc",
    "raise HTTPException(status_code=502, detail=str(exc)) from exc",
}


def _parse_raise_statements(source: str) -> set[str]:
    """提取所有 ``raise`` 调用的字面源码形式（按 ast.unparse 后做集合判断）。"""

    tree = ast.parse(source)
    snippets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            try:
                snippets.add(ast.unparse(node).strip())
            except Exception:
                # 未支持的语法节点忽略；本项目用到的都是常规构造
                continue
    return snippets


class MarketDataHttpRaiseTests(unittest.TestCase):
    def test_does_not_raise_http_exception_directly(self) -> None:
        source = MARKET_DATA_PY.read_bytes().decode("utf-8-sig")
        snippets = _parse_raise_statements(source)
        offenders = snippets & FORBIDDEN_RAISE_PATTERNS
        self.assertEqual(
            offenders,
            set(),
            msg=(
                "market_data.py 不再裸写 raise HTTPException(status_code=400|409|502, "
                f"detail=str(exc))；请改用 raise_http_from_exception。命中：{sorted(offenders)}"
            ),
        )


if __name__ == "__main__":
    unittest.main()
