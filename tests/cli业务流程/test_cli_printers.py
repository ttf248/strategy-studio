"""CLI printers 模块测试。"""

from __future__ import annotations

import argparse
import io
import json
import unittest
from contextlib import redirect_stdout


class CliPrintersTests(unittest.TestCase):
    def test_print_json_dumps_with_indent_and_utf8(self) -> None:
        from strategy_studio.cli.printers import print_json

        payload = {"name": "中文", "items": [1, 2, 3]}
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            print_json(payload)
        out = buffer.getvalue()
        # 缩进 2 + UTF-8 原文
        self.assertIn('"name": "中文"', out)
        # 还原回来等价
        self.assertEqual(json.loads(out), payload)

    def test_wants_json_true_when_flag_present(self) -> None:
        from strategy_studio.cli.printers import wants_json

        self.assertTrue(wants_json(argparse.Namespace(json=True)))
        self.assertFalse(wants_json(argparse.Namespace(json=False)))
        # 没有该字段时也安全
        self.assertFalse(wants_json(argparseNamespace := argparse.Namespace()))

    def test_wants_json_false_when_no_attribute(self) -> None:
        from strategy_studio.cli.printers import wants_json

        self.assertFalse(wants_json(argparse.Namespace()))