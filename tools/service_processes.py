"""开发和生产启动器共享的配置校验、就绪检查与进程清理。"""

from __future__ import annotations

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


def write_frontend_config(directory: Path, config: RuntimeConfig) -> None:
    # 只投影前端需要的字段；数据库和第三方密钥不能进入前端产物。
    target = directory / "strategy-studio-frontend-runtime.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps({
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
