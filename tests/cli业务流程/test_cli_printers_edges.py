"""CLI printers 边界测试。

补全既有 ``test_cli_printers_extra.py`` 之外容易回归的边界：

- ``print_table`` 在行单元格含 ``None``、多列数对不齐时的渲染；
- ``print_kv_pairs`` 在 value 为 dict / list 时的字符串化；
- ``extract_mapping`` 在候选值是 list 时的回退。
"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout


class CliPrintersEdgeTests(unittest.TestCase):
    def test_print_table_renders_none_cells_as_empty(self) -> None:
        from strategy_studio.cli.printers import print_table

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_table(["symbol", "note"], [("AAPL", None), ("TSLA", "note")])
        lines = buffer.getvalue().splitlines()
        self.assertEqual(lines, ["symbol\tnote", "AAPL\t", "TSLA\tnote"])

    def test_print_table_handles_empty_rows(self) -> None:
        from strategy_studio.cli.printers import print_table

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_table(["only-header"], [])
        self.assertEqual(buffer.getvalue().splitlines(), ["only-header"])

    def test_print_table_coerces_non_string_cells(self) -> None:
        from strategy_studio.cli.printers import print_table

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_table(["k", "v"], [(1, 2), (True, 3.14)])
        lines = buffer.getvalue().splitlines()
        self.assertEqual(lines, ["k\tv", "1\t2", "True\t3.14"])

    def test_print_kv_pairs_stringifies_dict_and_list_values(self) -> None:
        from strategy_studio.cli.printers import print_kv_pairs

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_kv_pairs(
                [
                    ("Queue", {"queued": 1, "running": 0}),
                    ("Tags", ["worker", "api"]),
                ]
            )
        lines = buffer.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("Queue："))
        self.assertIn("queued", lines[0])
        self.assertTrue(lines[1].startswith("Tags："))

    def test_extract_mapping_falls_back_when_candidate_is_list(self) -> None:
        from strategy_studio.cli.printers import extract_mapping

        payload = {"api": ["unexpected"], "frontend": {"status": "ok"}}

        self.assertEqual(extract_mapping(payload, "api", "frontend"), {"status": "ok"})

    def test_extract_mapping_on_non_mapping_payload_returns_empty(self) -> None:
        from strategy_studio.cli.printers import extract_mapping

        self.assertEqual(extract_mapping(None, "api"), {})
        self.assertEqual(extract_mapping(42, "api"), {})