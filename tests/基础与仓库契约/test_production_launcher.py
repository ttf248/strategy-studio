"""生产启动器：产物校验、配置隔离、端口冲突与失败清理。"""

from dataclasses import replace
import json
from pathlib import Path
import socket
from unittest.mock import Mock

import pytest

from strategy_studio.core.runtime_config import (
    ApiRuntimeConfig, FrontendRuntimeConfig, RuntimeConfig,
)
from strategy_studio.modules import resolve_module_graph
from tools import start_production as launcher


@pytest.fixture
def artifacts(tmp_path, monkeypatch):
    standalone = tmp_path / "frontend/.next/standalone"
    files = {
        "strategy_studio_server.py": "",
        "frontend/.next/BUILD_ID": "build-one",
        "frontend/.next/standalone/server.js": "",
        "frontend/.next/standalone/release-server.cjs": "",
        "frontend/.next/standalone/.next/BUILD_ID": "build-one",
        "frontend/.next/standalone/.next/static/chunks/app.js": "// built asset",
        "frontend/.next/standalone/strategy-studio-build.json": '{"buildId":"build-one"}',
    }
    for relative, content in files.items():
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    monkeypatch.setattr(launcher.shutil, "which", lambda _: "node")
    # OS-chosen ports avoid coupling to the user's running dev services.
    with socket.socket() as first, socket.socket() as second:
        first.bind(("127.0.0.1", 0))
        second.bind(("127.0.0.1", 0))
        api_port, frontend_port = first.getsockname()[1], second.getsockname()[1]
    config = RuntimeConfig(
        source_path=tmp_path / "config with spaces.yaml",
        api=ApiRuntimeConfig(port=api_port),
        frontend=FrontendRuntimeConfig(port=frontend_port, api_origin=f"http://127.0.0.1:{api_port}"),
    )
    return tmp_path, standalone, config


def test_preflight_and_frontend_projection_exclude_secrets(artifacts):
    root, standalone, config = artifacts
    config = replace(config, fmp_api_key="private-token")
    assert launcher.preflight(root, config) == (standalone, "node", "build-one")
    assert not (standalone / "strategy-studio-frontend-runtime.json").exists()
    graph = resolve_module_graph(cli_profile="report-viewer")
    launcher.write_frontend_config(standalone, config, graph)
    runtime = json.loads((standalone / "strategy-studio-frontend-runtime.json").read_text())
    assert runtime == {"frontendHost": "127.0.0.1", "frontendPort": config.frontend.port,
                       "apiOrigin": config.frontend.api_origin, "schemaVersion": 2,
                       "capabilities": graph.to_capabilities_payload()}
    updated = replace(config, frontend=replace(config.frontend, api_origin="http://localhost:9123/"))
    launcher.write_frontend_config(standalone, updated)
    assert json.loads((standalone / "strategy-studio-frontend-runtime.json").read_text())["apiOrigin"] == "http://localhost:9123"


def test_preflight_refuses_busy_port_without_touching_owner(artifacts):
    root, _, config = artifacts
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        config = replace(config, api=replace(config.api, port=listener.getsockname()[1]))
        with pytest.raises(ValueError, match="address unavailable"):
            launcher.preflight(root, config)
        with socket.create_connection(listener.getsockname(), timeout=1):
            pass


@pytest.mark.parametrize("damage", ["missing", "mismatch", "static"])
def test_preflight_rejects_incomplete_build(artifacts, damage):
    root, standalone, config = artifacts
    if damage == "missing":
        (standalone / "release-server.cjs").unlink()
    elif damage == "mismatch":
        (standalone / ".next/BUILD_ID").write_text("old-build")
    else:
        (standalone / ".next/static/chunks/app.js").unlink()
    with pytest.raises(ValueError, match="[Bb]uild|static"):
        launcher.preflight(root, config)


@pytest.mark.parametrize("origin", ["ftp://host", "http://user:secret@host", "http://host/api", "http://host:bad", "http://host?key=secret"])
def test_preflight_rejects_invalid_api_origin(artifacts, origin):
    root, _, config = artifacts
    config = replace(config, frontend=replace(config.frontend, api_origin=origin))
    with pytest.raises(ValueError):
        launcher.preflight(root, config)


def test_lock_prevents_runtime_config_overwrite_and_releases(artifacts):
    _, standalone, _ = artifacts
    with launcher.launch_lock(standalone / ".production-launch.lock"):
        with pytest.raises(ValueError, match="already running"):
            with launcher.launch_lock(standalone / ".production-launch.lock"):
                pytest.fail("Concurrent launcher acquired the lock")
    with launcher.launch_lock(standalone / ".production-launch.lock"):
        pass


@pytest.mark.parametrize("fail", [False, True])
def test_verify_and_failed_start_both_cleanup_owned_children(artifacts, monkeypatch, fail):
    root, standalone, config = artifacts
    backend, frontend = Mock(), Mock()
    spawn = Mock(side_effect=[backend, frontend])
    cleanup = Mock()
    ready = Mock(side_effect=RuntimeError("not ready") if fail else None)
    monkeypatch.setattr(launcher.subprocess, "Popen", spawn)
    monkeypatch.setattr(launcher, "wait_ready", ready)
    monkeypatch.setattr(launcher, "stop_children", cleanup)
    graph = resolve_module_graph(cli_modules="reports")
    if fail:
        with pytest.raises(RuntimeError, match="not ready"):
            launcher.run(root, config, standalone, "node", verify=True, module_graph=graph)
        cleanup.assert_called_once_with([backend])
    else:
        launcher.run(root, config, standalone, "node", verify=True, module_graph=graph)
        cleanup.assert_called_once_with([backend, frontend])
        assert ready.call_count == 4
        assert ready.call_args_list[-2].args[0].endswith("/api/runtime/capabilities")
        assert ready.call_args.args[0].endswith("/reports")
        assert spawn.call_args_list[0].args[0][-4:] == [
            "--modules", "reports", "--no-nav-show-deps", "--no-start-dep-workers",
        ]
        assert spawn.call_args_list[1].args[0] == ["node", str(standalone / "release-server.cjs")]


def test_production_entrypoints_use_built_frontend():
    root = Path(__file__).resolve().parents[2]
    package = json.loads((root / "frontend/package.json").read_text())
    assert package["scripts"]["postbuild"] == "node scripts/prepare-production.cjs"
    portable = (root / "deploy/windows/Start-Strategy-Studio.bat").read_text()
    assert r"runtime\python\python.exe" in portable
    assert r"tools\start_windows_portable.py" in portable
    entry = (root / "start-prod.bat").read_text()
    assert ".venv" not in entry
    assert "npm" not in entry
