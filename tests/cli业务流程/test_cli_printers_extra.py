"""CLI printers 扩展测试（KV / 表格 / 安全取 mapping）。"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout


class CliPrintersExtraTests(unittest.TestCase):
    def test_print_kv_pairs_outputs_each_label_value(self) -> None:
        from strategy_studio.cli.printers import print_kv_pairs

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_kv_pairs([("API", "ok"), ("数据库", "head")])
        out = buffer.getvalue().splitlines()
        self.assertEqual(out, ["API：ok", "数据库：head"])

    def test_print_table_emits_header_then_rows(self) -> None:
        from strategy_studio.cli.printers import print_table

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_table(["a", "b"], [(1, 2), (3, 4)])
        lines = buffer.getvalue().splitlines()
        self.assertEqual(lines, ["a\tb", "1\t2", "3\t4"])

    def test_extract_mapping_returns_first_matching_dict(self) -> None:
        from strategy_studio.cli.printers import extract_mapping

        payload = {"api": {"status": "ok"}, "frontend": {"status": "ok"}}

        self.assertEqual(extract_mapping(payload, "api"), {"status": "ok"})
        self.assertEqual(extract_mapping(payload, "frontend", "api"), {"status": "ok"})
        self.assertEqual(extract_mapping({}, "api"), {})
        self.assertEqual(extract_mapping("not-a-mapping", "api"), {})