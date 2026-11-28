from __future__ import annotations

import unittest
from unittest.mock import patch

from strategy_studio.cli import platform_commands
import strategy_studio_server
from strategy_studio.core import platform_api_guard


class ProjectApiCommandTests(unittest.TestCase):
    def test_direct_server_entrypoints_are_recognized(self) -> None:
        self.assertTrue(platform_api_guard.is_project_api_command("python strategy_studio_server.py --config config/runtime.yaml"))
        self.assertTrue(platform_api_guard.is_project_api_command("strategy-studio-server.exe --config config/runtime.yaml"))

    def test_cli_serve_entrypoints_are_recognized(self) -> None:
        self.assertTrue(platform_api_guard.is_project_api_command("python main.py platform serve --host 127.0.0.1"))
        self.assertTrue(platform_api_guard.is_project_api_command("strategy-studio-cli.exe platform serve --port 8000"))

    def test_unrelated_fastapi_command_is_rejected(self) -> None:
        self.assertFalse(platform_api_guard.is_project_api_command("python -m uvicorn other_app:app --port 8000"))


class ReplaceExistingPlatformApiTests(unittest.TestCase):
    def test_replace_existing_platform_api_rejects_unrelated_listener_even_if_health_ok(self) -> None:
        with (
            patch("strategy_studio.core.platform_api_guard.probe_existing_platform_api", return_value=True),
            patch("strategy_studio.core.platform_api_guard.get_windows_listener_pid", return_value="321"),
            patch("strategy_studio.core.platform_api_guard.get_windows_process_command_line", return_value="python -m uvicorn other_app:app"),
            patch("strategy_studio.core.platform_api_guard.terminate_windows_process_tree") as terminate_process,
        ):
            replaced = platform_api_guard.replace_existing_platform_api("127.0.0.1", 8000)

        self.assertFalse(replaced)
        terminate_process.assert_not_called()

    def test_replace_existing_platform_api_waits_for_port_release_after_kill(self) -> None:
        with (
            patch("strategy_studio.core.platform_api_guard.probe_existing_platform_api", return_value=True),
            patch("strategy_studio.core.platform_api_guard.get_windows_listener_pid", return_value="654"),
            patch(
                "strategy_studio.core.platform_api_guard.get_windows_process_command_line",
                return_value="python strategy_studio_server.py --config config/runtime.yaml",
            ),
            patch("strategy_studio.core.platform_api_guard.terminate_windows_process_tree", return_value=True) as terminate_process,
            patch("strategy_studio.core.platform_api_guard.is_tcp_port_in_use", side_effect=[True, False]),
            patch("strategy_studio.core.platform_api_guard.time.sleep"),
        ):
            replaced = platform_api_guard.replace_existing_platform_api("127.0.0.1", 8000)

        self.assertTrue(replaced)
        terminate_process.assert_called_once_with("654")

    def test_strategy_studio_server_wrapper_uses_shared_guard(self) -> None:
        with patch("strategy_studio_server.replace_existing_platform_api", return_value=True) as replace_guard:
            replaced = strategy_studio_server._replace_existing_platform_api("127.0.0.1", 9000)

        self.assertTrue(replaced)
        replace_guard.assert_called_once_with("127.0.0.1", 9000)

    def test_platform_commands_wrapper_uses_shared_guard(self) -> None:
        with patch("strategy_studio.cli.platform_commands.replace_existing_platform_api", return_value=True) as replace_guard:
            replaced = platform_commands._replace_existing_platform_api("127.0.0.1", 9100)

        self.assertTrue(replaced)
        replace_guard.assert_called_once_with("127.0.0.1", 9100)


if __name__ == "__main__":
    unittest.main()
