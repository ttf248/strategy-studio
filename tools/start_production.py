"""启动已经构建的前端及 Python API；不安装依赖、不执行构建。"""

from __future__ import annotations

import argparse
from collections.abc import Callable
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from strategy_studio.core.runtime_config import RuntimeConfig, load_runtime_config
from strategy_studio.modules import ResolvedModuleGraph, resolve_module_graph
from tools.service_processes import (
    add_module_arguments, check_endpoints, launch_lock, local_url, module_server_arguments,
    print_module_graph, resolve_launcher_modules, stop_children, wait_ready, write_frontend_config,
)


def preflight(root: Path, config: RuntimeConfig, *, bundled_node: Path | None = None) -> tuple[Path, str, str]:
    """任何进程启动、配置写入之前，检查产物、配置和监听端口。"""
    standalone = root / "frontend/.next/standalone"
    required = (
        root / "strategy_studio_server.py",
        root / "frontend/.next/BUILD_ID",
        standalone / "server.js",
        standalone / "release-server.cjs",
        standalone / "strategy-studio-build.json",
        standalone / ".next/BUILD_ID",
    )
    for path in required:
        if not path.is_file():
            raise ValueError(f"Missing build artifact: {path}. Run build.bat first.")
    build_id = required[1].read_text(encoding="utf-8").strip()
    manifest = json.loads(required[4].read_text(encoding="utf-8"))
    if not build_id or manifest.get("buildId") != build_id or required[5].read_text().strip() != build_id:
        raise ValueError("Build artifacts are inconsistent. Run build.bat again.")
    if not any((standalone / ".next/static").rglob("*.js")):
        raise ValueError("Standalone static assets are missing. Run build.bat again.")
    node = str(bundled_node) if bundled_node and bundled_node.is_file() else None
    if bundled_node is None:
        node = shutil.which("node")
    if not node:
        raise ValueError("Node.js is missing from the package." if bundled_node else "Node.js is not available on PATH.")
    check_endpoints(config)
    return standalone, node, build_id


def run(
    root: Path, config: RuntimeConfig, standalone: Path, node: str, verify: bool,
    *, module_graph: ResolvedModuleGraph | None = None, on_ready: Callable[[str], None] | None = None, api_timeout: float = 60,
) -> None:
    graph = module_graph or resolve_module_graph(config.modules)
    log_dir = root / ".run/production"
    log_dir.mkdir(parents=True, exist_ok=True)
    write_frontend_config(standalone, config, graph)
    children: list[subprocess.Popen] = []
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with (log_dir / "backend.log").open("w", encoding="utf-8") as backend_log, (
        log_dir / "frontend.log"
    ).open("w", encoding="utf-8") as frontend_log:
        try:
            children.append(subprocess.Popen(
                [sys.executable, str(root / "strategy_studio_server.py"), "--config", str(config.source_path), *module_server_arguments(graph)],
                cwd=root, stdout=backend_log, stderr=subprocess.STDOUT, creationflags=flags,
                env={**os.environ, "PYTHONUTF8": "1"},
            ))
            wait_ready(local_url(config.api.host, config.api.port) + "/health", children, timeout=api_timeout, log_dir=log_dir)
            children.append(subprocess.Popen(
                [node, str(standalone / "release-server.cjs")],
                cwd=standalone, stdout=frontend_log, stderr=subprocess.STDOUT, creationflags=flags,
            ))
            frontend_url = local_url(config.frontend.host, config.frontend.port)
            wait_ready(frontend_url + "/health", children, log_dir=log_dir)
            wait_ready(frontend_url + "/api/runtime/capabilities", children, log_dir=log_dir)
            entry_url = frontend_url + graph.default_route
            wait_ready(entry_url, children, log_dir=log_dir)
            print(f"Ready: {entry_url}\nBackend: {local_url(config.api.host, config.api.port)}\nLogs: {log_dir}", flush=True)
            if on_ready:
                on_ready(frontend_url)
            if verify:
                print("Verification passed: API, frontend proxy and entry page. Stopping services.", flush=True)
                return
            print("Press Ctrl+C to stop both services.", flush=True)
            while all(child.poll() is None for child in children):
                time.sleep(0.5)
            raise RuntimeError("A service exited. See .run/production logs.")
        finally:
            stop_children(children)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "config/strategy-studio.local.yaml"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Only validate config, artifacts and ports")
    mode.add_argument("--verify", action="store_true", help="Start, verify HTTP readiness, then stop")
    add_module_arguments(parser)
    args = parser.parse_args(argv)
    try:
        config = load_runtime_config(args.config)
        graph = resolve_launcher_modules(config, args.profile, args.modules, args.nav_show_deps)
        standalone, node, build_id = preflight(ROOT, config)
        with launch_lock(standalone / ".production-launch.lock"):
            print(f"Production build: {build_id}\nConfig: {config.source_path}", flush=True)
            print_module_graph(config, graph)
            if not args.check:
                run(ROOT, config, standalone, node, args.verify, module_graph=graph)
        return 0
    except KeyboardInterrupt:
        print("Production services stopped.")
        return 0
    except Exception as exc:
        print(f"Production startup failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
