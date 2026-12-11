"""application.use_cases.symbols.list_symbol_pool_specs 单测。

把 ``cli._arg_helpers`` 内"打开数据库会话 → 取合约池成员 → 大写"链路
提到 use_case；handler 与 API 后端都能复用同一份契约。
"""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from strategy_studio.core.symbols import SymbolSpec


def _build_spec(symbol: str, name: str, category: str) -> SymbolSpec:
    return SymbolSpec(symbol=symbol, name=name, category=category, source="yahoo")


class ListSymbolPoolSpecsTests(unittest.TestCase):
    def test_returns_pool_members_uppercased(self) -> None:
        from strategy_studio.application.use_cases.symbols import (
            list_symbol_pool_specs,
        )

        specs = [
            _build_spec("aapl", "Apple", "US"),
            _build_spec("1810.hk", "Tencent", "HK"),
        ]

        session_cm = MagicMock()
        session_cm.__enter__.return_value = MagicMock()
        with (
            patch(
                "strategy_studio.application.use_cases.symbols.managed_session",
                return_value=session_cm,
            ),
            patch(
                "strategy_studio.application.use_cases.symbols._session_list_symbol_pool_members_as_specs",
                return_value=specs,
            ),
        ):
            symbols, specs_by_symbol = list_symbol_pool_specs("nasdaq_100")

        self.assertEqual(symbols, ["AAPL", "1810.HK"])
        self.assertIn("AAPL", specs_by_symbol)
        self.assertIn("1810.HK", specs_by_symbol)
        self.assertEqual(specs_by_symbol["AAPL"].name, "Apple")

    def test_unknown_pool_raises_value_error_with_available_keys(self) -> None:
        from strategy_studio.application.use_cases.symbols import (
            list_symbol_pool_specs,
        )

        session_cm = MagicMock()
        session_cm.__enter__.return_value = MagicMock()
        with (
            patch(
                "strategy_studio.application.use_cases.symbols.managed_session",
                return_value=session_cm,
            ),
            patch(
                "strategy_studio.application.use_cases.symbols._session_list_symbol_pool_members_as_specs",
                return_value=[],
            ),
            patch(
                "strategy_studio.application.use_cases.symbols._session_list_symbol_pool_keys",
                return_value=["nasdaq_100", "hstech"],
            ),
        ):
            with self.assertRaisesRegex(ValueError, "未知标的池：xyz，可选"):
                list_symbol_pool_specs("xyz")



if __name__ == "__main__":
    unittest.main()
