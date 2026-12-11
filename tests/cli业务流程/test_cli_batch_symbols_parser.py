"""cli 批量标的解析单测。

把 ``cli/main.py::_resolve_batch_symbols`` 抽到共享
``cli._arg_helpers.resolve_batch_symbols``，行为契约：

- ``--symbol-set`` 委托 ``application.use_cases.symbols.list_symbol_pool_specs``
  取数据库合约池成员 → 转大写 → 去重；
- ``--symbols``（逗号分隔）按 token 切分 → 转大写 → 追加到结果；
- 既无 symbol-set 也无 symbols 时抛 ValueError；
- 未知 symbol-set 抛 ValueError 时附带可选列表（由 use_case 抛）。
"""

from __future__ import annotations

import argparse
import unittest
from unittest.mock import patch


def _make_args(*, symbols: str | None, symbol_set: str | None) -> argparse.Namespace:
    return argparse.Namespace(symbols=symbols, symbol_set=symbol_set)


class ResolveBatchSymbolsTests(unittest.TestCase):
    def test_raises_when_neither_provided(self) -> None:
        from strategy_studio.cli._arg_helpers import resolve_batch_symbols

        with self.assertRaises(ValueError):
            resolve_batch_symbols(_make_args(symbols=None, symbol_set=None))

    def test_symbol_set_only_loads_pool_members(self) -> None:
        from strategy_studio.cli._arg_helpers import resolve_batch_symbols
        from strategy_studio.core.symbols import SymbolSpec

        specs = {
            "AAPL": SymbolSpec(symbol="AAPL", name="Apple", category="US", source="yahoo"),
            "MSFT": SymbolSpec(symbol="MSFT", name="Microsoft", category="US", source="yahoo"),
        }
        with patch(
            "strategy_studio.application.use_cases.symbols.list_symbol_pool_specs",
            return_value=(["AAPL", "MSFT"], specs),
        ):
            symbols, specs_by_symbol = resolve_batch_symbols(
                _make_args(symbols=None, symbol_set="nasdaq_100")
            )

        self.assertEqual(symbols, ["AAPL", "MSFT"])
        self.assertEqual(set(specs_by_symbol.keys()), {"AAPL", "MSFT"})

    def test_unknown_symbol_set_raises_with_available_keys(self) -> None:
        from strategy_studio.cli._arg_helpers import resolve_batch_symbols

        with patch(
            "strategy_studio.application.use_cases.symbols.list_symbol_pool_specs",
            side_effect=ValueError("未知标的池：missing_pool，可选 ['nasdaq_100', 'csi_300']"),
        ):
            with self.assertRaisesRegex(ValueError, "nasdaq_100"):
                resolve_batch_symbols(
                    _make_args(symbols=None, symbol_set="missing_pool")
                )

    def test_symbols_csv_appended_after_pool(self) -> None:
        from strategy_studio.cli._arg_helpers import resolve_batch_symbols
        from strategy_studio.core.symbols import SymbolSpec

        pool_specs = {
            "AAPL": SymbolSpec(symbol="AAPL", name="Apple", category="US", source="yahoo"),
        }
        with patch(
            "strategy_studio.application.use_cases.symbols.list_symbol_pool_specs",
            return_value=(["AAPL"], pool_specs),
        ):
            symbols, specs_by_symbol = resolve_batch_symbols(
                _make_args(symbols="aapl,TSLA, msft", symbol_set="nasdaq_100")
            )

        self.assertEqual(symbols, ["AAPL", "TSLA", "MSFT"])
        self.assertEqual(set(specs_by_symbol.keys()), {"AAPL", "TSLA", "MSFT"})

    def test_csv_only_works_without_pool(self) -> None:
        from strategy_studio.cli._arg_helpers import resolve_batch_symbols

        symbols, specs_by_symbol = resolve_batch_symbols(
            _make_args(symbols="aapl,, TSLA ,", symbol_set=None)
        )
        self.assertEqual(symbols, ["AAPL", "TSLA"])
        # 没有 symbol-set 时，全部用 SymbolSpec 默认值兜底
        self.assertEqual(specs_by_symbol["AAPL"].source, "命令行 --symbols")


if __name__ == "__main__":
    unittest.main()
