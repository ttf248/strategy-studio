from __future__ import annotations

"""平台 API 端口替换前的进程归属校验。"""

import json
import os
import socket
import subprocess
import time
from urllib import error, request


def normalize_probe_host(host: str) -> str:
    if host in {"0.0.0.0", "::", "", "localhost"}:
        return "127.0.0.1"
    return host


def is_tcp_port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((normalize_probe_host(host), port)) == 0


def probe_existing_platform_api(host: str, port: int) -> bool:
    health_url = f"http://{normalize_probe_host(host)}:{port}/health"
    try:
        with request.urlopen(health_url, timeout=1.0) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, error.URLError, error.HTTPError, json.JSONDecodeError):
        return False
    return payload.get("status") == "ok"


def get_windows_listener_pid(port: int) -> str | None:
    if os.name != "nt":
        return None
    try:
        netstat_result = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=True,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None

    target_suffix = f":{port}"
    for raw_line in netstat_result.stdout.splitlines():
        line = raw_line.strip()
        if "LISTENING" not in line:
            continue
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(target_suffix):
            return parts[-1]
    return None


def get_windows_process_command_line(pid: str | None) -> str | None:
    if os.name != "nt" or not pid:
        return None
    try:
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}').CommandLine",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=True,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    command_line = result.stdout.strip()
    return command_line or None


def is_project_api_command(command_line: str | None) -> bool:
    """只允许自动替换本仓库自己的后端入口。"""

    if not command_line:
        return False
    normalized = " ".join(command_line.lower().replace('"', " ").replace("'", " ").split())
    direct_server_markers = ("strategy_studio_server.py", "strategy-studio-server.exe")
    cli_server_markers = ("main.py", "strategy_studio_cli.py", "strategy-studio-cli.exe")
    if any(marker in normalized for marker in direct_server_markers):
        return True
    return any(marker in normalized for marker in cli_server_markers) and " platform serve " in f" {normalized} "


def terminate_windows_process_tree(pid: str) -> bool:
    if os.name != "nt":
        return False
    try:
        subprocess.run(["taskkill", "/PID", pid, "/F", "/T"], capture_output=True, text=True, check=True)
    except (FileNotFoundError, subprocess.SubprocessError):
        return False
    return True


def replace_existing_platform_api(host: str, port: int) -> bool:
    """仅在 health 与命令行双重匹配时替换旧 API 进程。"""

    if not probe_existing_platform_api(host, port):
        return False
    listener_pid = get_windows_listener_pid(port)
    command_line = get_windows_process_command_line(listener_pid)
    if not listener_pid or not is_project_api_command(command_line):
        return False
    if not terminate_windows_process_tree(listener_pid):
        return False
    for _ in range(20):
        if not is_tcp_port_in_use(host, port):
            return True
        time.sleep(0.2)
    return False
