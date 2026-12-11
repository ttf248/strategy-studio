from __future__ import annotations

import unittest
from unittest.mock import patch

import strategy_studio_server


class StrategyStudioServerTests(unittest.TestCase):
    def test_run_server_uses_graceful_server_instance(self) -> None:
        app = object()
        with (
            patch("strategy_studio_server.uvicorn.Config") as config_class,
            patch("strategy_studio_server._GracefulUvicornServer") as server_class,
        ):
            server_class.return_value.run.return_value = None

            strategy_studio_server._run_server(app, "127.0.0.1", 8000)

        config_class.assert_called_once_with(app, host="127.0.0.1", port=8000, log_level="info")
        server_class.assert_called_once_with(config_class.return_value)
        server_class.return_value.run.assert_called_once_with()

    def test_graceful_server_does_not_replay_captured_sigint(self) -> None:
        server = strategy_studio_server._GracefulUvicornServer(strategy_studio_server.uvicorn.Config(object()))
        with (
            patch("strategy_studio_server.threading.current_thread", return_value=strategy_studio_server.threading.main_thread()),
            patch("strategy_studio_server.signal.signal", return_value=strategy_studio_server.signal.default_int_handler),
            patch("strategy_studio_server.signal.raise_signal") as raise_signal,
        ):
            with server.capture_signals():
                server.handle_exit(strategy_studio_server.signal.SIGINT, None)

        raise_signal.assert_not_called()


if __name__ == "__main__":
    unittest.main()
