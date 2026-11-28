"""在临时目录用假 CLI 验证定时任务入口，绝不运行真实流水线。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import venv

import pytest


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows BAT contract")
ROOT = Path(__file__).resolve().parents[2]


def launch(tmp_path, *, code=0, missing=None, interpreter=None, discover=0, environment=None):
    workspace = tmp_path / "project with spaces"
    workspace.mkdir()
    shutil.copyfile(ROOT / "run_cli_market_signal_pipeline.bat", workspace / "run.bat")
    (workspace / "config").mkdir()
    if missing != "config":
        (workspace / "config/cli-market-signal-pipeline.example.yaml").write_text("version: 1")
    if missing != "cli":
        (workspace / "strategy_studio_cli.py").write_text(
            "import json, pathlib, sys\n"
            "pathlib.Path('invocation.json').write_text(json.dumps(sys.argv[1:]))\n"
            "pathlib.Path('interpreter.json').write_text(json.dumps(sys.executable))\n"
            f"sys.exit({code})\n", encoding="utf-8",
        )
    env = dict(os.environ, PYTHON_EXE=interpreter or sys.executable)
    for key, value in (environment or {}).items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    if discover:
        for key in ("PYTHON_EXE", "VIRTUAL_ENV", "CONDA_PREFIX"):
            env.pop(key, None)
        venv.create(workspace / "chosen environment", with_pip=False)
        if discover > 1:
            other = workspace / "second environment"
            other.mkdir()
            (other / "pyvenv.cfg").write_text("home = unused\n")
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", "call", str(workspace / "run.bat")],
        cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True,
        timeout=15,
    )
    return result, workspace


@pytest.mark.parametrize("code", [0, 7])
def test_noninteractive_exit_code_and_default_config(tmp_path, code):
    result, workspace = launch(tmp_path, code=code)
    assert result.returncode == code, result.stdout + result.stderr
    assert json.loads((workspace / "invocation.json").read_text()) == [
        "--config", str(workspace / "config/cli-market-signal-pipeline.example.yaml"),
    ]


@pytest.mark.parametrize("missing", ["cli", "config"])
def test_missing_input_exits_without_waiting(tmp_path, missing):
    result, workspace = launch(tmp_path, missing=missing)
    assert result.returncode == 1
    assert not (workspace / "invocation.json").exists()


def test_missing_interpreter_propagates_failure(tmp_path):
    result, workspace = launch(tmp_path, interpreter=str(tmp_path / "missing.exe"))
    assert result.returncode != 0
    assert not (workspace / "invocation.json").exists()


def test_scheduler_discovers_the_only_project_environment(tmp_path):
    result, workspace = launch(tmp_path, discover=1)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (workspace / "invocation.json").exists()


def test_ambiguous_environments_require_explicit_selection(tmp_path):
    result, workspace = launch(tmp_path, discover=2)
    assert result.returncode == 1
    assert b"Multiple project Python environments" in result.stdout
    assert not (workspace / "invocation.json").exists()


@pytest.mark.parametrize("source", ["explicit", "venv", "conda", "path"])
def test_interpreter_priority_in_noninteractive_scheduler(tmp_path, source):
    interpreter = Path(sys.executable)
    expected_interpreter = interpreter
    environment = {
        "PYTHON_EXE": None,
        "VIRTUAL_ENV": None,
        "CONDA_PREFIX": None,
        "PATH": str(interpreter.parent) + os.pathsep + os.environ.get("PATH", ""),
    }
    if source == "explicit":
        environment.update(PYTHON_EXE=str(interpreter), VIRTUAL_ENV=str(tmp_path / "missing venv"), CONDA_PREFIX=str(tmp_path / "missing conda"))
    elif source == "venv":
        active_environment = tmp_path / "active environment"
        venv.create(active_environment, with_pip=False)
        expected_interpreter = active_environment / "Scripts/python.exe"
        environment.update(VIRTUAL_ENV=str(active_environment), CONDA_PREFIX=str(tmp_path / "missing conda"))
    elif source == "conda":
        environment["CONDA_PREFIX"] = str(interpreter.parent)
    result, workspace = launch(tmp_path, environment=environment)
    assert result.returncode == 0, result.stdout + result.stderr
    assert Path(json.loads((workspace / "interpreter.json").read_text())).samefile(expected_interpreter)
