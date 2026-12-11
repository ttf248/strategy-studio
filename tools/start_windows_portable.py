"""Launch the private PostgreSQL cluster and the packaged web application."""

from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager
from functools import partial
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
from urllib.request import ProxyHandler, build_opener
import webbrowser

from strategy_studio.core.runtime_config import RuntimeConfig, load_and_activate_runtime_config
from strategy_studio.modules import ResolvedModuleGraph, override_module_graph
from tools.service_processes import (
    LaunchAlreadyRunning, add_module_arguments, launch_lock, print_module_graph, resolve_launcher_modules,
)
from tools.start_production import preflight, run

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / ".run/portable"
HOST = "127.0.0.1"


@contextmanager
def postgres_directory(root: Path):
    """PostgreSQL 16 uses ANSI paths in commands that bootstrap the UTF-8 cluster."""
    if str(root).isascii():
        yield root
        return

    from ctypes import create_unicode_buffer, windll

    # Keep the executable, its DLLs and the cluster on the same ASCII drive path.
    subst = Path(os.environ["SystemRoot"]) / "System32/subst.exe"
    drives = windll.kernel32.GetLogicalDrives()
    for index in range(25, 2, -1):
        if drives & (1 << index):
            continue
        drive = chr(ord("A") + index) + ":"
        result = subprocess.run([str(subst), drive, str(root)], capture_output=True, check=False)
        if result.returncode == 0:
            try:
                yield Path(drive + "\\")
            finally:
                subprocess.run([str(subst), drive, "/d"], check=True)
            return
    short = create_unicode_buffer(32768)
    length = windll.kernel32.GetShortPathNameW(str(root), short, len(short))
    if 0 < length < len(short) and short.value.isascii():
        yield Path(short.value)
        return
    raise RuntimeError("Could not map the package directory for PostgreSQL.")


def pick_ports() -> tuple[int, int, int]:
    with ExitStack() as stack:
        sockets = [stack.enter_context(closing(socket.socket())) for _ in range(3)]
        for probe in sockets:
            probe.bind((HOST, 0))
        return tuple(probe.getsockname()[1] for probe in sockets)


def write_config(path: Path, password: str, ports: tuple[int, int, int]) -> None:
    db_port, api_port, frontend_port = ports
    frontend_url = f"http://{HOST}:{frontend_port}"
    config = {
        "database": {"url": f"postgresql+psycopg://portable:{password}@{HOST}:{db_port}/strategy_studio"},
        "api": {"host": HOST, "port": api_port, "cors_allowed_origins": [frontend_url]},
        "frontend": {"host": HOST, "port": frontend_port, "api_origin": f"http://{HOST}:{api_port}"},
        "scheduler": {"config": "../../deploy/config/schedules.example.yaml"},
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, indent=2), encoding="utf-8")
    temporary.replace(path)


def verify_application(frontend_url: str, module_graph: ResolvedModuleGraph) -> None:
    if module_graph.is_enabled("indicators"):
        import numpy as np

        from strategy_studio.domains.indicators.rolling import weighted_mean

        np.testing.assert_allclose(weighted_mean(np.array([1.0, 2.0, 3.0]), 2), [np.nan, 5 / 3, 8 / 3])
    opener = build_opener(ProxyHandler({}))
    with opener.open(frontend_url + "/api/runtime/capabilities", timeout=15) as response:
        if json.load(response) != module_graph.to_capabilities_payload():
            raise RuntimeError("The application returned unexpected runtime capabilities.")
    with opener.open(frontend_url + module_graph.default_route, timeout=15) as response:
        html = response.read().decode("utf-8")
    asset = re.search(r'src="(/_next/static/[^"]+?\.js)(?:\?[^"]*)?"', html)
    if not asset:
        raise RuntimeError("The entry page did not reference a bundled JavaScript asset.")
    with opener.open(frontend_url + asset[1], timeout=15) as response:
        if not response.read(1):
            raise RuntimeError("The entry page JavaScript asset was empty.")
    if module_graph.is_enabled("strategies"):
        for path in ("/api/templates", "/api/strategies/capabilities"):
            with opener.open(frontend_url + path, timeout=15) as response:
                entries = json.load(response)
            if not isinstance(entries, list) or not entries:
                raise RuntimeError(f"The packaged catalog did not load: {path}")
    subprocess.run(
        [sys.executable, str(ROOT / "tools/run_windows_portable_cli.py"), "--action", "check-db"],
        cwd=ROOT, check=True, timeout=60,
    )
    print(f"Verified the {module_graph.profile} application and its enabled catalogs.", flush=True)


@contextmanager
def portable_runtime(*, attach_to_web: bool = False, initialize: bool = True):
    """Own the portable database, or borrow it from a web launcher past bootstrap."""
    STATE.mkdir(parents=True, exist_ok=True)
    config_path = STATE / "runtime.yaml"
    with ExitStack() as owner:
        try:
            owner.enter_context(launch_lock(STATE / "launch.lock"))
        except LaunchAlreadyRunning:
            if attach_to_web:
                try:
                    with launch_lock(STATE / "web-ready.lock"):
                        pass
                except LaunchAlreadyRunning:
                    yield config_path
                    return
            raise ValueError("绿色版正在启动、停止或独立执行 CLI，请稍后重试。") from None
        with start_database(config_path, initialize=initialize):
            yield config_path


@contextmanager
def start_database(config_path: Path, *, initialize: bool):
    state = config_path.parent
    cluster = state / "postgresql"
    pg_log = state / "postgresql.log"
    with postgres_directory(ROOT) as pg_root:
        pg_bin = pg_root / "runtime/postgresql/bin"
        pg_env = {
            **os.environ,
            "PATH": os.pathsep.join((str(pg_bin), os.environ.get("PATH", ""))),
        }
        run_pg = partial(subprocess.run, cwd=pg_root, env=pg_env)
        pg_ctl = [str(pg_bin / "pg_ctl.exe"), "-D", str(pg_root / cluster.relative_to(ROOT))]
        password_file = state / "postgresql-password"
        if not password_file.exists():
            if cluster.exists():
                raise ValueError(f"Database credentials are missing from {state}.")
            password_file.write_text(secrets.token_hex(32) + "\n", encoding="ascii")
        password = password_file.read_text(encoding="ascii").strip()
        if not (cluster / "PG_VERSION").is_file():
            pending = state / f"postgresql-init-{secrets.token_hex(4)}"
            run_pg([
                str(pg_bin / "initdb.exe"), "-D", str(pg_root / pending.relative_to(ROOT)), "--username=portable",
                f"--pwfile={pg_root / password_file.relative_to(ROOT)}",
                "--auth=scram-sha-256", "--encoding=UTF8", "--locale=C",
            ], check=True, timeout=120)
            pending.rename(cluster)

        ports = pick_ports()
        write_config(config_path, password, ports)

        def stop_database() -> None:
            status = run_pg([*pg_ctl, "status"], stdout=subprocess.DEVNULL, check=False, timeout=10)
            if status.returncode == 0:
                run_pg([*pg_ctl, "-w", "-t", "45", "-m", "fast", "stop"], check=True, timeout=50)

        # Recover the private cluster if an earlier launcher window was closed abruptly.
        stop_database()
        try:
            run_pg([
                *pg_ctl, "-l", str(pg_root / pg_log.relative_to(ROOT)), "-w", "-t", "60",
                "-o", f"-h {HOST} -p {ports[0]}", "start",
            ], check=True, timeout=65)
            if initialize:
                from strategy_studio.persistence.bootstrap import initialize_database

                load_and_activate_runtime_config(config_path)
                initialize_database()
            yield
        finally:
            stop_database()


def _load_modules_env(path: Path) -> None:
    if not path.is_file():
        return
    keys = {"STRATEGY_STUDIO_PROFILE", "STRATEGY_STUDIO_MODULES", "STRATEGY_STUDIO_NAV_SHOW_DEPS"}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key = key.strip()
        if not separator or key not in keys:
            raise ValueError(f"modules.env 中存在未知的配置项：{key}")
        os.environ.setdefault(key, value.strip().strip('"'))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Verify the packaged application and exit")
    add_module_arguments(parser)
    args = parser.parse_args(argv)
    try:
        _load_modules_env(ROOT / "modules.env")
        graph = resolve_launcher_modules(RuntimeConfig(), args.profile, args.modules, args.nav_show_deps)
        with override_module_graph(graph), portable_runtime() as config_path, launch_lock(STATE / "web-ready.lock"):
            config = load_and_activate_runtime_config(config_path)
            standalone, node, _ = preflight(ROOT, config, bundled_node=ROOT / "runtime/node/node.exe")
            print_module_graph(config, graph)
            run(
                ROOT, config, standalone, node, args.verify,
                module_graph=graph,
                on_ready=(partial(verify_application, module_graph=graph) if args.verify
                          else lambda url: webbrowser.open(url + graph.default_route)),
                api_timeout=180,
            )
        return 0
    except KeyboardInterrupt:
        print("Strategy Studio stopped.")
        return 0
    except Exception as exc:
        print(f"Strategy Studio startup failed: {exc}\nDatabase log: {STATE / 'postgresql.log'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
