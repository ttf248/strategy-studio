from contextlib import contextmanager
from pathlib import Path

import pytest

from tools import run_windows_portable_cli as cli
from tools import start_windows_portable as launcher
from tools.service_processes import LaunchAlreadyRunning


@pytest.mark.parametrize(
    ("argv", "managed", "initialize"),
    [
        (["--action", "validate", "--config", "task.yaml"], False, None),
        (["--action", "dry-run", "--config", "task.yaml"], False, None),
        (["--action", "check-db", "--base-config", "external.yaml"], False, None),
        (["--action", "init-db", "--config", "external.yaml"], False, None),
        (["--action", "init-db"], True, False),
        (["--action", "check-db"], True, True),
        (["--action", "check-runtime"], True, True),
        (["--action", "schedule"], True, True),
        (["--config", "task.yaml"], True, True),
    ],
)
def test_portable_cli_uses_the_regular_action_and_opens_database_when_needed(monkeypatch, argv, managed, initialize):
    events = []

    @contextmanager
    def database(*, attach_to_web, initialize):
        events.append(("start", attach_to_web, initialize))
        try:
            yield Path("portable.yaml")
        finally:
            events.append(("stop",))

    def dispatch(args):
        events.append(("dispatch", args.base_config))
        return 17

    monkeypatch.setattr(cli, "portable_runtime", database)
    monkeypatch.setattr(cli, "run_action", dispatch)
    assert cli.main(argv) == 17
    if managed:
        assert events == [("start", True, initialize), ("dispatch", "portable.yaml"), ("stop",)]
    else:
        config = "external.yaml" if "external.yaml" in argv else None
        assert events == [("dispatch", config)]


@pytest.mark.parametrize("web_ready", [True, False])
def test_portable_cli_only_attaches_to_a_ready_web_database(monkeypatch, tmp_path, web_ready):
    @contextmanager
    def lock(path):
        if path.name == "launch.lock" or web_ready:
            raise LaunchAlreadyRunning()
        yield

    def unexpected_database_start(*args, **kwargs):
        pytest.fail("The active database owner must not be restarted.")

    monkeypatch.setattr(launcher, "STATE", tmp_path)
    monkeypatch.setattr(launcher, "launch_lock", lock)
    monkeypatch.setattr(launcher, "start_database", unexpected_database_start)
    if web_ready:
        with launcher.portable_runtime(attach_to_web=True) as config_path:
            assert config_path == tmp_path / "runtime.yaml"
    else:
        with pytest.raises(ValueError, match="稍后重试"), launcher.portable_runtime(attach_to_web=True):
            pytest.fail("The database is unavailable until the web launcher is ready.")
