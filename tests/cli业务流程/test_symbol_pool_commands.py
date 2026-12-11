from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.cli.main import build_parser
from strategy_studio.cli.symbol_pool_commands import handle_symbol_pool_sync_fixed


class SymbolPoolCommandTests(unittest.TestCase):
    def test_parser_registers_sync_fixed_subcommand(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["symbol-pool", "sync-fixed", "--json"])

        self.assertEqual(args.command, "symbol-pool")
        self.assertEqual(args.symbol_pool_command, "sync-fixed")
        self.assertTrue(args.json)

    def test_handle_symbol_pool_sync_fixed_prints_summary(self) -> None:
        args = SimpleNamespace(json=False)
        payload = {
            "fixed_pool_count": 4,
            "inserted_pool_count": 1,
            "inserted_member_count": 30,
            "deleted_retired_pool_count": 1,
            "deleted_retired_member_count": 50,
            "deleted_retired_signal_points": 3,
            "deleted_retired_signal_events": 4,
            "deleted_retired_signal_segments": 5,
            "missing_fixed_pool_keys": [],
        }
        buffer = io.StringIO()
        with (
            patch("strategy_studio.cli.symbol_pool_commands.symbols_use_case.ensure_fixed_symbol_pools", return_value=payload),
            redirect_stdout(buffer),
        ):
            exit_code = handle_symbol_pool_sync_fixed(args)

        self.assertEqual(exit_code, 0)
        self.assertIn("固定研究池同步完成", buffer.getvalue())
        self.assertIn("inserted_members=30", buffer.getvalue())
        self.assertIn("deleted_retired_pools=1", buffer.getvalue())
        self.assertIn("deleted_retired_signals=12", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
