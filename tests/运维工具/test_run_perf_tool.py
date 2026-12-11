from types import SimpleNamespace
from unittest.mock import patch

from tools import run_perf


def test_disabled_performance_never_starts_measurement():
    with patch.object(run_perf, "_parse_args"), patch.object(run_perf, "_load_perf_gate", return_value=False), patch.object(run_perf.subprocess, "run") as run:
        assert run_perf.main() == 0
    run.assert_not_called()


def test_enabled_runner_uses_pytest_and_propagates_failure(tmp_path):
    (tmp_path / "test_perf_example.py").write_text("def test_example(): pass")
    args = SimpleNamespace(pattern="test_perf_*.py", top_level_dir=str(tmp_path), suite="cli")
    with (
        patch.object(run_perf, "_parse_args", return_value=args),
        patch.object(run_perf, "_load_perf_gate", return_value=True),
        patch.object(run_perf, "PERF_ROOT", tmp_path),
        patch.object(run_perf.subprocess, "run", return_value=SimpleNamespace(returncode=1)) as run,
    ):
        assert run_perf.main() == 1
    command = run.call_args.args[0]
    assert command[1:3] == ["-m", "pytest"]
    assert str(tmp_path / "test_perf_example.py") in command
