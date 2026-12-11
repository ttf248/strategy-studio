"""统一启动开发前后端，验证页面可用，并在退出时回收本次服务。"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import signal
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


def preflight(root: Path, config: RuntimeConfig) -> tuple[str, Path]:
    next_cli = root / "frontend/node_modules/next/dist/bin/next"
    if not next_cli.is_file():
        raise ValueError("Frontend dependencies are missing. Run npm ci in frontend first.")
    if not (root / "strategy_studio_server.py").is_file():
        raise ValueError("Backend entrypoint strategy_studio_server.py is missing.")
    node = shutil.which("node")
    if not node:
        raise ValueError("Node.js is not available on PATH.")
    check_endpoints(config)
    return node, next_cli


def print_failure_logs(log_dir: Path) -> None:
    for name in ("backend.log", "frontend.log"):
        path = log_dir / name
        if path.is_file():
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            if lines:
                print(f"\n--- {path} (last 20 lines) ---", file=sys.stderr)
                print("\n".join(lines[-20:]), file=sys.stderr)


def run(
    root: Path, config: RuntimeConfig, node: str, next_cli: Path, *, verify: bool,
    module_graph: ResolvedModuleGraph | None = None,
) -> None:
    graph = module_graph or resolve_module_graph(config.modules)
    log_dir = root / ".run/development"
    log_dir.mkdir(parents=True, exist_ok=True)
    write_frontend_config(root / "frontend", config, graph)
    children: list[subprocess.Popen] = []
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with (log_dir / "backend.log").open("w", encoding="utf-8") as backend_log, (
        log_dir / "frontend.log"
    ).open("w", encoding="utf-8") as frontend_log:
        try:
            print(f"Starting backend: {local_url(config.api.host, config.api.port)}", flush=True)
            children.append(subprocess.Popen(
                [sys.executable, "-u", str(root / "strategy_studio_server.py"),
                 "--config", str(config.source_path), *module_server_arguments(graph)],
                cwd=root, stdout=backend_log, stderr=subprocess.STDOUT, creationflags=flags,
                env={**os.environ, "PYTHONUTF8": "1"},
            ))
            wait_ready(local_url(config.api.host, config.api.port) + "/health", children, log_dir=log_dir)
            frontend_url = local_url(config.frontend.host, config.frontend.port)
            print(f"Starting frontend: {frontend_url}", flush=True)
            children.append(subprocess.Popen(
                [node, str(next_cli), "dev", "--hostname", config.frontend.host,
                 "--port", str(config.frontend.port)],
                cwd=root / "frontend", stdout=frontend_log, stderr=subprocess.STDOUT, creationflags=flags,
            ))
            wait_ready(frontend_url + "/health", children, timeout=120, log_dir=log_dir)
            entry_url = frontend_url + graph.default_route
            wait_ready(entry_url, children, timeout=120, log_dir=log_dir)
            print(f"Ready: {entry_url}\nLogs: {log_dir}", flush=True)
            if verify:
                print("Verification passed. Stopping both services.", flush=True)
                return
            print("Keep this window open. Press Ctrl+C to stop both services.", flush=True)
            while all(child.poll() is None for child in children):
                time.sleep(0.5)
            raise RuntimeError(f"A service exited. See {log_dir} logs.")
        except Exception:
            print_failure_logs(log_dir)
            raise
        finally:
            stop_children(children)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=str(ROOT / "config/strategy-studio.local.yaml"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Only validate config, dependencies and ports")
    mode.add_argument("--verify", action="store_true", help="Start, verify HTTP readiness, then stop")
    add_module_arguments(parser)
    args = parser.parse_args(argv)

    def interrupt(_signum, _frame):
        raise KeyboardInterrupt

    handled_signals = [signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        handled_signals.append(signal.SIGBREAK)
    original_handlers = {sig: signal.signal(sig, interrupt) for sig in handled_signals}
    try:
        config = load_runtime_config(args.config)
        graph = resolve_launcher_modules(config, args.profile, args.modules, args.nav_show_deps)
        node, next_cli = preflight(ROOT, config)
        print(f"Python: {sys.executable}\nConfig: {config.source_path}", flush=True)
        print_module_graph(config, graph)
        if args.check:
            print("Preflight passed. No services were started.", flush=True)
        else:
            log_dir = ROOT / ".run/development"
            log_dir.mkdir(parents=True, exist_ok=True)
            with launch_lock(log_dir / "launcher.lock"):
                check_endpoints(config)
                run(ROOT, config, node, next_cli, verify=args.verify, module_graph=graph)
        return 0
    except KeyboardInterrupt:
        print("Development services stopped.", flush=True)
        return 0
    except Exception as exc:
        print(f"Development startup failed: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        for sig, handler in original_handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
