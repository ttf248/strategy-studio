"""开发和生产启动器共享的配置校验、就绪检查与进程清理。"""

from __future__ import annotations

import argparse
import json
import os
from contextlib import contextmanager
from pathlib import Path
import signal
import socket
import subprocess
import time
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

import psutil

from strategy_studio.core.runtime_config import RuntimeConfig
from strategy_studio.modules import ModuleConfigError, ResolvedModuleGraph, resolve_module_graph


def add_module_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--profile")
    group.add_argument("--modules")
    parser.add_argument("--nav-show-deps", action=argparse.BooleanOptionalAction, default=None)


def resolve_launcher_modules(
    config: RuntimeConfig, cli_profile: str | None = None, cli_modules: str | None = None,
    cli_nav_show_deps: bool | None = None,
) -> ResolvedModuleGraph:
    if cli_profile is None and cli_modules is None:
        env_modules = os.environ.get("STRATEGY_STUDIO_MODULES")
        env_profile = os.environ.get("STRATEGY_STUDIO_PROFILE")
        if env_modules:
            if env_profile:
                print("STRATEGY_STUDIO_MODULES 优先于 STRATEGY_STUDIO_PROFILE。", flush=True)
            cli_modules = env_modules
        else:
            cli_profile = env_profile or None
    if cli_nav_show_deps is None:
        value = os.environ.get("STRATEGY_STUDIO_NAV_SHOW_DEPS")
        if value:
            if value not in {"0", "1"}:
                raise ModuleConfigError("STRATEGY_STUDIO_NAV_SHOW_DEPS 必须为 0 或 1")
            cli_nav_show_deps = value == "1"
    return resolve_module_graph(
        config.modules, cli_profile=cli_profile, cli_modules=cli_modules,
        cli_nav_show_dependencies=cli_nav_show_deps,
    )


def module_server_arguments(graph: ResolvedModuleGraph) -> list[str]:
    selection = (
        ["--modules", ",".join(graph.requested_modules)] if graph.profile == "custom"
        else ["--profile", graph.profile]
    )
    return [
        *selection,
        "--nav-show-deps" if graph.nav_show_dependencies else "--no-nav-show-deps",
        "--start-dep-workers" if graph.start_dependency_workers else "--no-start-dep-workers",
    ]


def print_module_graph(config: RuntimeConfig, graph: ResolvedModuleGraph) -> None:
    auto_deps = [
        f"{module_id} (required by {', '.join(entry.required_by)})"
        for module_id, entry in graph.entries.items() if entry.load_mode == "dependency"
    ]
    frontend_url = local_url(config.frontend.host, config.frontend.port)
    print(
        f"Profile : {graph.profile} ({graph.profile_label})\n"
        f"Explicit: {', '.join(graph.requested_modules)}\n"
        f"AutoDeps: {', '.join(auto_deps) or '-'}\n"
        f"Skipped : {', '.join(graph.disabled_modules) or '-'}\n"
        f"Workers : dca_pool_worker={'ON' if graph.enable_dca_pool_worker else 'OFF'}, "
        f"work_pool={', '.join(graph.enabled_worker_queues) or 'OFF'}\n"
        f"Entry   : {frontend_url}{graph.default_route}", flush=True,
    )
    if not any(item["visible_in_topbar"] for item in graph.to_capabilities_payload()["navigation"]):
        print("所选模块无独立 Web 导航页，仅提供 API 服务。", flush=True)


class LaunchAlreadyRunning(ValueError):
    """Another process owns the requested launcher lock."""


@contextmanager
def launch_lock(path: Path):
    """防止并发启动修改同一份运行配置；进程退出时系统自动释放。"""
    with path.open("a+b") as handle:
        try:
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise LaunchAlreadyRunning("This service launcher is already running.") from exc
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def check_endpoints(config: RuntimeConfig) -> None:
    origin = urlsplit(config.frontend.api_origin)
    if (origin.scheme not in {"http", "https"} or not origin.hostname
            or origin.username or origin.password or origin.query or origin.fragment
            or origin.path not in {"", "/"}):
        raise ValueError("frontend.api_origin must be an HTTP(S) origin without credentials or a path.")
    _ = origin.port
    if config.api.port == config.frontend.port:
        raise ValueError("api.port and frontend.port must differ.")
    for name, endpoint in (("api", config.api), ("frontend", config.frontend)):
        if not 1 <= endpoint.port <= 65535:
            raise ValueError(f"Invalid {name}.port: {endpoint.port}")
        for family, socktype, proto, _, address in socket.getaddrinfo(
            endpoint.host, endpoint.port, type=socket.SOCK_STREAM
        ):
            with socket.socket(family, socktype, proto) as probe:
                if os.name == "nt":
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                try:
                    probe.bind(address)
                except OSError as exc:
                    owners = []
                    try:
                        owners = sorted({item.pid for item in psutil.net_connections(kind="tcp")
                                         if item.status == psutil.CONN_LISTEN and item.laddr.port == endpoint.port
                                         and item.pid is not None})
                    except psutil.Error:
                        pass
                    owner_hint = f" (PID: {', '.join(map(str, owners))})" if owners else ""
                    raise ValueError(
                        f"{name} address unavailable: {endpoint.host}:{endpoint.port}{owner_hint}; "
                        "stop the existing service first. No services were started."
                    ) from exc


def write_frontend_config(
    directory: Path, config: RuntimeConfig, module_graph: ResolvedModuleGraph | None = None,
) -> None:
    graph = module_graph or resolve_module_graph(config.modules)
    # 只投影前端需要的字段；数据库和第三方密钥不能进入前端产物。
    target = directory / "strategy-studio-frontend-runtime.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({
        "schemaVersion": 2,
        "capabilities": graph.to_capabilities_payload(),
        "frontendHost": config.frontend.host,
        "frontendPort": config.frontend.port,
        "apiOrigin": config.frontend.api_origin.rstrip("/"),
    }, indent=2), encoding="utf-8")
    temporary.replace(target)


def local_url(host: str, port: int) -> str:
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    return f"http://{'[' + host + ']' if ':' in host else host}:{port}"


def wait_ready(url: str, children: list[subprocess.Popen], timeout: float = 60,
               *, log_dir: Path) -> None:
    deadline = time.monotonic() + timeout
    opener = build_opener(ProxyHandler({}))
    while time.monotonic() < deadline:
        if any(child.poll() is not None for child in children):
            raise RuntimeError(f"A service exited during startup. See {log_dir} logs.")
        try:
            with opener.open(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, ValueError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Service readiness timed out: {url}. See {log_dir} logs.")


def stop_children(children: list[subprocess.Popen]) -> None:
    """只回收本次启动的进程及其 worker；不按端口终止其他服务。"""
    owned = {}
    for child in children:
        if child.poll() is not None:
            continue
        try:
            parent = psutil.Process(child.pid)
            for process in [parent, *parent.children(recursive=True)]:
                owned[process.pid] = process
            child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM)
        except (ProcessLookupError, OSError, psutil.Error):
            pass
    _, alive = psutil.wait_procs(list(owned.values()), timeout=18)
    for process in alive:
        try:
            process.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(alive, timeout=5)
    for child in children:
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
