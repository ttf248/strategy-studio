"""开发启动器：启动预检、配置传递、失败回收与批处理参数。"""

from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import venv
from unittest.mock import Mock

import pytest

from strategy_studio.core.runtime_config import ApiRuntimeConfig, FrontendRuntimeConfig, RuntimeConfig
from tools import start_development as launcher
from strategy_studio.modules import resolve_module_graph
from tools import service_processes


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "project with spaces"
    next_cli = root / "frontend/node_modules/next/dist/bin/next"
    next_cli.parent.mkdir(parents=True)
    next_cli.write_text("// Next CLI", encoding="utf-8")
    (root / "strategy_studio_server.py").touch()
    monkeypatch.setattr(launcher.shutil, "which", lambda _: "node")
    with socket.socket() as first, socket.socket() as second:
        first.bind(("127.0.0.1", 0))
        second.bind(("127.0.0.1", 0))
        api_port, frontend_port = first.getsockname()[1], second.getsockname()[1]
    config = RuntimeConfig(
        source_path=root / "runtime with spaces.yaml",
        api=ApiRuntimeConfig(port=api_port),
        frontend=FrontendRuntimeConfig(port=frontend_port, api_origin=f"http://127.0.0.1:{api_port}"),
        fmp_api_key="private-token",
    )
    return root, next_cli, config


def test_preflight_does_not_write_config_or_require_build(project):
    root, next_cli, config = project
    assert launcher.preflight(root, config) == ("node", next_cli)
    assert not (root / "frontend/strategy-studio-frontend-runtime.json").exists()
    assert not (root / ".run").exists()


@pytest.mark.parametrize("endpoint", ["api", "frontend"])
def test_busy_port_preserves_existing_service_and_runtime(project, endpoint):
    root, _, config = project
    target = root / "frontend/strategy-studio-frontend-runtime.json"
    target.write_text("existing runtime", encoding="utf-8")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        config = replace(config, **{endpoint: replace(getattr(config, endpoint), port=listener.getsockname()[1])})
        with pytest.raises(ValueError, match=f"{endpoint} address unavailable"):
            launcher.preflight(root, config)
        with socket.create_connection(listener.getsockname(), timeout=1):
            pass
    assert target.read_text() == "existing runtime"


@pytest.mark.parametrize("missing", ["node", "next", "backend"])
def test_preflight_missing_dependency(project, monkeypatch, missing):
    root, next_cli, config = project
    if missing == "node":
        monkeypatch.setattr(launcher.shutil, "which", lambda _: None)
    elif missing == "next":
        next_cli.unlink()
    else:
        (root / "strategy_studio_server.py").unlink()
    with pytest.raises(ValueError, match="missing|available"):
        launcher.preflight(root, config)


@pytest.mark.parametrize("failed_check", [None, 0, 1, 2, "interrupt", "exit"])
def test_run_configuration_and_cleanup_for_every_exit(project, monkeypatch, failed_check):
    root, next_cli, config = project
    backend, frontend = Mock(), Mock()
    backend.poll.return_value = 1 if failed_check == "exit" else None
    frontend.poll.return_value = None
    spawn = Mock(side_effect=[backend, frontend])
    cleanup = Mock()
    outcomes = [None, None, None]
    if isinstance(failed_check, int):
        outcomes[failed_check] = RuntimeError("not ready")
    elif failed_check == "interrupt":
        outcomes[1] = KeyboardInterrupt()
    ready = Mock(side_effect=outcomes)
    monkeypatch.setattr(launcher.subprocess, "Popen", spawn)
    monkeypatch.setattr(launcher, "stop_children", cleanup)
    monkeypatch.setattr(launcher, "wait_ready", ready)
    graph = resolve_module_graph(cli_profile="dca-only")
    if failed_check is None:
        launcher.run(root, config, "node", next_cli, verify=True, module_graph=graph)
    else:
        error = KeyboardInterrupt if failed_check == "interrupt" else RuntimeError
        with pytest.raises(error):
            launcher.run(root, config, "node", next_cli, verify=failed_check != "exit", module_graph=graph)
    expected = [backend] if failed_check == 0 else [backend, frontend]
    cleanup.assert_called_once_with(expected)
    assert spawn.call_args_list[0].args[0] == [
        sys.executable, "-u", str(root / "strategy_studio_server.py"), "--config", str(config.source_path),
        "--profile", "dca-only", "--no-nav-show-deps", "--no-start-dep-workers",
    ]
    if len(expected) == 2:
        assert spawn.call_args_list[1].args[0] == [
            "node", str(next_cli), "dev", "--hostname", config.frontend.host, "--port", str(config.frontend.port),
        ]
    payload = json.loads((root / "frontend/strategy-studio-frontend-runtime.json").read_text())
    assert payload == {"apiOrigin": config.frontend.api_origin, "frontendHost": config.frontend.host,
                       "frontendPort": config.frontend.port, "schemaVersion": 2,
                       "capabilities": graph.to_capabilities_payload()}
    if failed_check is None:
        assert ready.call_args.args[0].endswith("/dca-pools")
    assert ready.call_args_list[0].args[0].endswith(f":{config.api.port}/health")


def test_failed_check_returns_nonzero_without_spawning(project, monkeypatch, capsys):
    root, _, config = project
    monkeypatch.setattr(launcher, "ROOT", root)
    monkeypatch.setattr(launcher, "load_runtime_config", lambda _: config)
    monkeypatch.setattr(launcher, "preflight", Mock(side_effect=ValueError("port occupied")))
    spawn = Mock()
    monkeypatch.setattr(launcher.subprocess, "Popen", spawn)
    assert launcher.main(["--check"]) == 1
    spawn.assert_not_called()
    assert "port occupied" in capsys.readouterr().err


def test_wait_ready_aborts_when_child_exits(tmp_path, monkeypatch):
    child = Mock()
    child.poll.return_value = 1
    opener = Mock()
    monkeypatch.setattr(service_processes, "build_opener", opener)
    with pytest.raises(RuntimeError, match="exited during startup"):
        service_processes.wait_ready("http://127.0.0.1:1/health", [child], log_dir=tmp_path)
    opener.return_value.open.assert_not_called()


@pytest.mark.skipif(os.name != "nt", reason="Windows batch quoting")
@pytest.mark.parametrize("exit_code", [0, 7])
def test_batch_uses_selected_python_forwards_arguments_and_exit_code(tmp_path, exit_code):
    root = tmp_path / "project with spaces"
    (root / "tools").mkdir(parents=True)
    (root / "managed-env").mkdir()
    (root / "managed-env/pyvenv.cfg").touch()
    original = Path(__file__).resolve().parents[2] / "start.bat"
    (root / "start.bat").write_bytes(original.read_bytes())
    (root / "tools/start_development.py").write_text(
        "import json, sys\nprint(json.dumps(sys.argv[1:]))\nraise SystemExit(" + str(exit_code) + ")\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        'cmd.exe /d /c start.bat --verify --config "config with spaces.yaml"',
        cwd=root, env={**os.environ, "PYTHON_EXE": sys.executable, "VIRTUAL_ENV": str(tmp_path / "unused-env")},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == exit_code
    assert json.loads(result.stdout.splitlines()[0]) == ["--verify", "--config", "config with spaces.yaml"]


@pytest.fixture
def desktop_project(tmp_path):
    root = tmp_path / "project with spaces"
    (root / "tools").mkdir(parents=True)
    original = Path(__file__).resolve().parents[2] / "start.bat"
    (root / "start.bat").write_bytes(original.read_bytes())
    (root / "tools/start_development.py").write_text(
        "import json, sys\nprint(json.dumps({'prefix': sys.prefix, 'args': sys.argv[1:]}))\n",
        encoding="utf-8",
    )
    # Explorer has no activated environment; system Python precedes the project on PATH.
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() not in {"PYTHON_EXE", "VIRTUAL_ENV", "CONDA_PREFIX", "PATH"}}
    environment["PATH"] = sys.base_prefix + os.pathsep + os.environ.get("PATH", "")
    return root, environment


def run_desktop_batch(root, environment):
    return subprocess.run(
        'cmd.exe /d /c start.bat --check --config "config with spaces.yaml"',
        cwd=root, env=environment, capture_output=True, text=True, timeout=10,
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop startup")
@pytest.mark.parametrize("environment_name", [".venv", "custom environment"])
def test_double_click_discovers_managed_project_environment(desktop_project, environment_name):
    root, environment = desktop_project
    selected = root / environment_name
    venv.EnvBuilder(with_pip=False).create(selected)
    result = run_desktop_batch(root, environment)
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert Path(payload["prefix"]) == selected
    assert payload["args"] == ["--check", "--config", "config with spaces.yaml"]


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop startup")
def test_active_environment_precedes_project_discovery(desktop_project, tmp_path):
    root, environment = desktop_project
    selected = tmp_path / "active environment"
    venv.EnvBuilder(with_pip=False).create(selected)
    environment["VIRTUAL_ENV"] = str(selected)
    (root / "unused-env").mkdir()
    (root / "unused-env/pyvenv.cfg").touch()
    result = run_desktop_batch(root, environment)
    assert result.returncode == 0, result.stdout + result.stderr
    assert Path(json.loads(result.stdout)["prefix"]) == selected


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop startup")
def test_multiple_project_environments_require_explicit_selection(desktop_project):
    root, environment = desktop_project
    for name in ("env-one", "env-two"):
        (root / name).mkdir()
        (root / name / "pyvenv.cfg").touch()
    result = run_desktop_batch(root, environment)
    assert result.returncode == 1
    assert "Multiple project Python environments" in result.stdout
    assert '"prefix"' not in result.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop startup")
def test_broken_project_environment_does_not_fall_back_to_system_python(desktop_project):
    root, environment = desktop_project
    (root / "broken-env").mkdir()
    (root / "broken-env/pyvenv.cfg").touch()
    result = run_desktop_batch(root, environment)
    assert result.returncode != 0
    assert '"prefix"' not in result.stdout


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop startup")
def test_without_project_environment_uses_external_path(desktop_project):
    root, environment = desktop_project
    result = run_desktop_batch(root, environment)
    assert result.returncode == 0, result.stdout + result.stderr
    assert Path(json.loads(result.stdout)["prefix"]) == Path(sys.base_prefix)
