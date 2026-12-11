from __future__ import annotations

from contextlib import AbstractContextManager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from strategy_studio.domains.symbols.csv_import import (
    SymbolPoolCsvParseResult,
    normalize_csv_symbol,
    parse_symbol_pool_csv,
)
from strategy_studio.domains.symbols import service as symbol_service


class _SessionContext(AbstractContextManager):
    def __init__(self, session: object) -> None:
        self.session = session

    def __enter__(self) -> object:
        return self.session

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return False


class SymbolPoolCsvParserTests(unittest.TestCase):
    def test_normalize_csv_symbol_uses_project_yahoo_conventions(self) -> None:
        self.assertEqual(normalize_csv_symbol("600999.SH"), ("600999.SS", "CN", "SH"))
        self.assertEqual(normalize_csv_symbol("03888.HK"), ("3888.HK", "HK", "HKEX"))
        self.assertEqual(normalize_csv_symbol("00700.HK"), ("0700.HK", "HK", "HKEX"))
        self.assertEqual(normalize_csv_symbol("AAPL.US"), ("AAPL", "US", ""))
        self.assertIsNone(normalize_csv_symbol("800700.HK"))
        self.assertIsNone(normalize_csv_symbol("LU1171460220.FD"))

    def test_parse_csv_skips_indexes_unsupported_and_normalized_duplicates(self) -> None:
        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "quotes.csv"
            csv_path.write_text(
                "\n".join(
                    [
                        '"代码","名称","市场"',
                        '"600999.SH","招商证券","上海"',
                        '"600999.SS","重复招商证券","上海"',
                        '"03888.HK","金山软件","港股"',
                        '"AAPL.US","苹果","美股"',
                        '".SPX.US","标普500指数","美股"',
                        '"LU1171460220.FD","基金","基金"',
                    ]
                ),
                encoding="utf-8-sig",
            )

            result = parse_symbol_pool_csv(csv_path)

        self.assertEqual([member["symbol"] for member in result.members], ["600999.SS", "3888.HK", "AAPL"])
        self.assertEqual(result.source_row_count, 6)
        self.assertEqual(result.market_counts, {"CN": 1, "HK": 1, "US": 1})
        self.assertEqual(result.skipped_index_count, 1)
        self.assertEqual(result.skipped_duplicate_count, 1)
        self.assertEqual(result.skipped_unsupported_count, 1)
        self.assertEqual(result.converted_symbol_count, 3)

    def test_strict_mode_rejects_unsupported_symbols(self) -> None:
        with TemporaryDirectory() as temp_dir:
            csv_path = Path(temp_dir) / "quotes.csv"
            csv_path.write_text('"代码","名称"\n"UNKNOWN.FD","未知"\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "不支持的代码"):
                parse_symbol_pool_csv(csv_path, strict=True)


class SymbolPoolCsvImportServiceTests(unittest.TestCase):
    def test_import_replaces_pool_once_with_normalized_members(self) -> None:
        session = SimpleNamespace(commit=lambda: None)
        parsed = SymbolPoolCsvParseResult(
            members=({"symbol": "600999.SS", "source_symbol": "600999.SH", "name": "招商证券", "market_code": "CN", "exchange": "SH", "rank": 1},),
            source_row_count=2,
            skipped_index_count=1,
            skipped_duplicate_count=0,
            skipped_unsupported_count=0,
            market_counts={"CN": 1},
            converted_symbol_count=1,
            skipped_index_samples=(".SPX.US",),
            skipped_duplicate_samples=(),
            skipped_unsupported_samples=(),
        )
        with (
            patch("strategy_studio.domains.symbols.service.default_symbol_pool_key", return_value="nasdaq_100"),
            patch("strategy_studio.domains.symbols.service.parse_symbol_pool_csv", return_value=parsed),
            patch("strategy_studio.domains.symbols.service.managed_session", return_value=_SessionContext(session)),
            patch("strategy_studio.domains.symbols.service.replace_symbol_pool_from_payload", return_value={"pool_key": "csv_focus", "inserted_pool_count": 1, "inserted_member_count": 1}) as replace_pool,
        ):
            result = symbol_service.import_symbol_pool_csv_definition(
                {"csv_path": "quotes.csv", "pool_key": "csv_focus", "name": "CSV 焦点池", "description": "测试", "market_code": "", "source_date": "2026-07-21"}
            )

        payload = replace_pool.call_args.args[1]
        self.assertEqual(payload["members"][0]["symbol"], "600999.SS")
        self.assertEqual(payload["source_name"], "quotes.csv")
        self.assertEqual(payload["version_date"], "2026-07-21")
        self.assertEqual(result["source_name"], "quotes.csv")
        self.assertEqual(result["imported_member_count"], 1)
        self.assertEqual(result["skipped_index_samples"], [".SPX.US"])


if __name__ == "__main__":
    unittest.main()
