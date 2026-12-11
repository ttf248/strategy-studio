from __future__ import annotations

import runpy
import unittest
from unittest.mock import patch


class MainEntrypointTests(unittest.TestCase):
    def test_main_py_rejects_legacy_entrypoint(self) -> None:
        with patch("builtins.print") as mock_print:
            with self.assertRaises(SystemExit) as raised:
                runpy.run_module("main", run_name="__main__")

        self.assertEqual(raised.exception.code, 2)
        printed = "\n".join(str(call.args[0]) for call in mock_print.call_args_list if call.args)
        self.assertIn("main.py 已下线", printed)
        self.assertIn("strategy_studio_cli.py", printed)
        self.assertIn("strategy_studio_server.py", printed)


if __name__ == "__main__":
    unittest.main()
