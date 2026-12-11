from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from strategy_studio.core import runtime_config as runtime_config_module
from strategy_studio_cli import main as entry_main


class RuntimeConfigSelectionTests(unittest.TestCase):
    def test_resolve_default_runtime_config_path_prefers_local_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            local_path = root / "strategy-studio.local.yaml"
            example_path = root / "strategy-studio.example.yaml"
            local_path.write_text("database:\n  url: postgresql+psycopg://local\n", encoding="utf-8")
            example_path.write_text("database:\n  url: postgresql+psycopg://example\n", encoding="utf-8")

            with patch.object(runtime_config_module, "DEFAULT_RUNTIME_CONFIG_CANDIDATES", (local_path, example_path)):
                resolved = runtime_config_module.resolve_default_runtime_config_path()

        self.assertEqual(resolved, local_path)

    def test_resolve_default_runtime_config_path_falls_back_to_example(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            local_path = root / "strategy-studio.local.yaml"
            example_path = root / "strategy-studio.example.yaml"
            example_path.write_text("database:\n  url: postgresql+psycopg://example\n", encoding="utf-8")

            with patch.object(runtime_config_module, "DEFAULT_RUNTIME_CONFIG_CANDIDATES", (local_path, example_path)):
                resolved = runtime_config_module.resolve_default_runtime_config_path()

        self.assertEqual(resolved, example_path)


class StrategyStudioCliEntryTests(unittest.TestCase):
    def _runtime_config(self) -> SimpleNamespace:
        return runtime_config_module.RuntimeConfig(
            cli=runtime_config_module.CliRuntimeConfig(max_processes=3, poll_interval_seconds=0.5),
            scheduler=runtime_config_module.SchedulerRuntimeConfig(config="deploy/config/schedules.example.yaml", poll_seconds=45.0, once=False),
        )

    def test_default_run_action_dispatches_task_yaml(self) -> None:
        with (
            patch("strategy_studio_cli.configure_console_encoding"),
            patch("strategy_studio_cli.configure_logging"),
            patch("strategy_studio_cli.load_and_activate_default_runtime_config", return_value=self._runtime_config()),
            patch("strategy_studio.cli.task_commands.handle_task_run", return_value=0) as mock_run,
        ):
            status = entry_main(["--config", "config/cli-single-instrument-signal-backtest.example.yaml"])

        self.assertEqual(status, 0)
        self.assertEqual(mock_run.call_args.args[0].config, "config/cli-single-instrument-signal-backtest.example.yaml")
        self.assertIsNone(mock_run.call_args.args[0].max_processes)
        self.assertEqual(mock_run.call_args.args[0].default_max_processes, 3)
        self.assertEqual(mock_run.call_args.args[0].poll_interval, 0.5)

    def test_validate_requires_task_config(self) -> None:
        with (
            patch("strategy_studio_cli.configure_console_encoding"),
            patch("strategy_studio_cli.configure_logging"),
            patch("strategy_studio_cli.load_and_activate_default_runtime_config", return_value=self._runtime_config()),
        ):
            with self.assertRaisesRegex(ValueError, "必须提供 --config"):
                entry_main(["--action", "validate"])

    def test_runtime_config_path_cannot_be_used_as_default_task_config(self) -> None:
        with patch("strategy_studio_cli.configure_console_encoding"):
            with self.assertRaisesRegex(ValueError, "--base-config .* --action init-db"):
                entry_main(["--config", "config/strategy-studio-init-db.example.yaml"])

    def test_init_db_accepts_config_as_runtime_config_alias(self) -> None:
        with (
            patch("strategy_studio_cli.configure_console_encoding"),
            patch("strategy_studio_cli.configure_logging"),
            patch("strategy_studio_cli.load_and_activate_default_runtime_config", return_value=self._runtime_config()) as mock_load,
            patch("strategy_studio.persistence.bootstrap.initialize_database", return_value="strategy_studio"),
        ):
            status = entry_main(["--action", "init-db", "--config", "config/strategy-studio-init-db.example.yaml"])

        self.assertEqual(status, 0)
        self.assertEqual(mock_load.call_args.args[0], "config/strategy-studio-init-db.example.yaml")

    def test_schedule_uses_runtime_scheduler_config_by_default(self) -> None:
        with (
            patch("strategy_studio_cli.configure_console_encoding"),
            patch("strategy_studio_cli.configure_logging"),
            patch("strategy_studio_cli.load_and_activate_default_runtime_config", return_value=self._runtime_config()),
            patch("strategy_studio_cli.resolve_runtime_relative_path", return_value=Path("F:/dev/etf-strategy/deploy/config/schedules.example.yaml")),
            patch("strategy_studio.cli.task_scheduler.handle_task_schedule", return_value=0) as mock_schedule,
        ):
            status = entry_main(["--action", "schedule"])

        self.assertEqual(status, 0)
        self.assertEqual(
            Path(mock_schedule.call_args.args[0].config),
            Path("F:/dev/etf-strategy/deploy/config/schedules.example.yaml"),
        )
        self.assertEqual(mock_schedule.call_args.args[0].poll_seconds, 45.0)
        self.assertFalse(mock_schedule.call_args.args[0].once)


if __name__ == "__main__":
    unittest.main()
