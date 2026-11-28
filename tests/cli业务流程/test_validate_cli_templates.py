from __future__ import annotations

from pathlib import Path
import unittest

from tools.validate_cli_templates import is_cli_task_template


class ValidateCliTemplatesTests(unittest.TestCase):
    def test_runtime_configs_are_excluded_from_cli_task_templates(self) -> None:
        self.assertTrue(is_cli_task_template(Path("cli-market-signal-pipeline.example.yaml")))
        self.assertTrue(is_cli_task_template(Path("cli-single-instrument-signal.example.yaml")))
        self.assertFalse(is_cli_task_template(Path("strategy-studio.example.yaml")))
        self.assertFalse(is_cli_task_template(Path("strategy-studio-init-db.example.yaml")))


if __name__ == "__main__":
    unittest.main()
