"""Launch the private PostgreSQL cluster and the packaged web application."""

from __future__ import annotations

import argparse
from contextlib import ExitStack, closing, contextmanager
from ctypes import create_unicode_buffer, windll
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

from strategy_studio.core.runtime_config import load_and_activate_runtime_config
from tools.service_processes import launch_lock
from tools.start_production import preflight, run

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


@contextmanager
def postgres_directory(root: Path):
    """PostgreSQL 16 uses ANSI paths in commands that bootstrap the UTF-8 cluster."""
    if str(root).isascii():
        yield root
        return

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
    }
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, indent=2), encoding="utf-8")
    temporary.replace(path)


def verify_application(frontend_url: str) -> None:
    import numpy as np

    from strategy_studio.domains.indicators.rolling import weighted_mean

    np.testing.assert_allclose(weighted_mean(np.array([1.0, 2.0, 3.0]), 2), [np.nan, 5 / 3, 8 / 3])
    opener = build_opener(ProxyHandler({}))
    with opener.open(frontend_url + "/signals", timeout=15) as response:
        html = response.read().decode("utf-8")
    asset = re.search(r'src="(/_next/static/[^"]+?\.js)(?:\?[^"]*)?"', html)
    if not asset:
        raise RuntimeError("The signals page did not reference a bundled JavaScript asset.")
    with opener.open(frontend_url + asset[1], timeout=15) as response:
        if not response.read(1):
            raise RuntimeError("The signals page JavaScript asset was empty.")
    with opener.open(frontend_url + "/api/templates", timeout=15) as response:
        templates = json.load(response)
    if not isinstance(templates, list) or not templates:
        raise RuntimeError("The packaged strategy templates were not seeded.")
    with opener.open(frontend_url + "/api/strategies/capabilities", timeout=15) as response:
        capabilities = json.load(response)
    if not isinstance(capabilities, list) or not capabilities:
        raise RuntimeError("The packaged strategy catalog did not load.")
    print(f"Verified {len(templates)} installed strategy templates, the strategy catalog and indicator execution.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true", help="Verify the packaged application and exit")
    args = parser.parse_args()
    state = ROOT / ".run/portable"
    cluster = state / "postgresql"
    pg_log = state / "postgresql.log"
    try:
        state.mkdir(parents=True, exist_ok=True)
        with launch_lock(state / "launch.lock"), postgres_directory(ROOT) as pg_root:
            pg_bin = pg_root / "runtime/postgresql/bin"
            pg_env = {
                **os.environ,
                "PATH": os.pathsep.join((str(ROOT / "runtime/postgresql/bin"), os.environ.get("PATH", ""))),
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
            config_path = state / "runtime.yaml"
            write_config(config_path, password, ports)
            config = load_and_activate_runtime_config(config_path)
            standalone, node, _ = preflight(ROOT, config, bundled_node=ROOT / "runtime/node/node.exe")

            def stop_database() -> None:
                status = run_pg(
                    [*pg_ctl, "status"], stdout=subprocess.DEVNULL, check=False, timeout=10,
                )
                if status.returncode == 0:
                    run_pg([*pg_ctl, "-w", "-t", "45", "-m", "fast", "stop"], check=True, timeout=50)

            # Recover the private cluster if an earlier launcher window was closed abruptly.
            stop_database()
            try:
                run_pg([
                    *pg_ctl, "-l", str(pg_root / pg_log.relative_to(ROOT)), "-w", "-t", "60",
                    "-o", f"-h {HOST} -p {ports[0]}", "start",
                ], check=True, timeout=65)
                from strategy_studio.persistence.bootstrap import initialize_database

                initialize_database()
                run(
                    ROOT, config, standalone, node, args.verify,
                    on_ready=verify_application if args.verify else lambda url: webbrowser.open(url + "/signals"),
                    api_timeout=180,
                )
            finally:
                stop_database()
        return 0
    except KeyboardInterrupt:
        print("Strategy Studio stopped.")
        return 0
    except Exception as exc:
        print(f"Strategy Studio startup failed: {exc}\nDatabase log: {pg_log}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
