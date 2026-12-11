"""Smoke test the actual ZIP in a fresh directory with only Windows on PATH."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.build_windows_portable import tracked_files
from tools.validate_cli_templates import is_cli_task_template


CLI = "Strategy-Studio-CLI.bat"
MARKET_PIPELINE = "run_cli_market_signal_pipeline.bat"
CSV_IMPORT = "config/cli-symbol-pool-csv-import.example.yaml"


def allow_restricted_postgres_process(directory: Path, system32: Path) -> None:
    """Grant the owning user access after PostgreSQL drops the Administrators SID."""
    identity = subprocess.check_output(
        [str(system32 / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
        encoding="mbcs", errors="replace",
    )
    _, sid = next(csv.reader(identity.strip().splitlines()))
    subprocess.run([
        str(system32 / "icacls.exe"), str(directory), "/grant", f"*{sid}:(OI)(CI)F", "/Q",
    ], check=True)


def verify_archive_manifest(archive: ZipFile) -> list[str]:
    templates = tracked_files("config", "deploy/config", "samples")
    required = [
        *templates, "Start-Strategy-Studio.bat", CLI, MARKET_PIPELINE, "strategy_studio_cli.py",
        "strategy_studio/modules/manifest.py", "strategy_studio/modules/resolver.py",
    ]
    missing = {f"Strategy Studio/{name}" for name in required}.difference(archive.namelist())
    if missing:
        raise RuntimeError(f"Missing package files: {', '.join(sorted(missing))}")
    return [
        name for name in templates
        if Path(name).parent == Path("config") and is_cli_task_template(Path(name))
    ]


def verify_package(package: Path, templates: list[str], system32: Path, env: dict[str, str]) -> None:
    cmd = system32 / "cmd.exe"

    def batch(name: str, *args: str, timeout: int = 300, expected: int = 0) -> None:
        arguments = subprocess.list2cmdline(args)
        command = f'"{cmd}" /d /s /c ""{package / name}" {arguments}"'
        result = subprocess.run(command, cwd=package.parent, env=env, timeout=timeout)
        if result.returncode != expected:
            raise RuntimeError(f"{name} {arguments}: expected exit {expected}, got {result.returncode}.")

    state = package / ".run/portable"

    def assert_database_stopped() -> None:
        if (state / "postgresql/postmaster.pid").exists():
            raise RuntimeError("The packaged PostgreSQL process did not stop.")

    batch(CLI, "--help")
    for template in templates:
        batch(CLI, "--action", "validate", "--config", template)
    batch(MARKET_PIPELINE, "--action", "dry-run")
    batch(MARKET_PIPELINE, "--action", "validate", "--config", "missing-smoke-task.yaml", expected=2)
    if state.exists():
        raise RuntimeError("The CLI created database state during help or configuration validation.")

    # Execute a real, offline database write before the web launcher has ever run.
    batch(MARKET_PIPELINE, "--config", CSV_IMPORT)
    if not (state / "postgresql/PG_VERSION").is_file() or (package / ".run/production").exists():
        raise RuntimeError("The packaged CLI did not run with PostgreSQL alone.")
    assert_database_stopped()
    batch(CLI, "--action", "init-db")
    assert_database_stopped()

    # Parse the shipped schedule using the packaged Python and generated runtime config.
    # Use a disabled schedule for the actual one-shot run so it never needs external data.
    schedule_check = """
from strategy_studio.cli.task_scheduler import load_cli_schedule_plan
from strategy_studio.core.runtime_config import load_and_activate_runtime_config, resolve_runtime_relative_path
config = load_and_activate_runtime_config(".run/portable/runtime.yaml")
schedule = load_cli_schedule_plan(resolve_runtime_relative_path(config.scheduler.config))
for entry in schedule.schedules:
    if not entry.config.is_file():
        raise FileNotFoundError(entry.config)
print(f"Verified {len(schedule.schedules)} packaged schedule entries.")
"""
    subprocess.run(
        [str(package / "runtime/python/python.exe"), "-X", "utf8", "-c", schedule_check],
        cwd=package, env=env, check=True, timeout=60,
    )
    smoke_schedule = package / "schedules-smoke.yaml"
    smoke_schedule.write_text(json.dumps({
        "version": 1,
        "timezone": "Asia/Shanghai",
        "schedules": [{"name": "Smoke test", "enabled": False, "config": CSV_IMPORT, "times": ["00:00"]}],
    }), encoding="utf-8")
    batch(CLI, "--action", "schedule", "--once", "--config", smoke_schedule.name)
    assert_database_stopped()

    # The web self-check also runs a CLI database diagnostic against the live instance.
    batch("Start-Strategy-Studio.bat", "--verify", timeout=600)
    assert_database_stopped()
    batch("Start-Strategy-Studio.bat", "--modules", "symbols,platform_ops", "--verify", timeout=600)
    assert_database_stopped()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--unicode-path", action="store_true", help="Also exercise a desktop-style Unicode directory")
    args = parser.parse_args()
    windows = Path(os.environ["SystemRoot"])
    system32 = windows / "System32"
    with TemporaryDirectory(prefix="ss-verify-", dir=os.environ.get("RUNNER_TEMP")) as temporary:
        workspace = Path(temporary)
        allow_restricted_postgres_process(workspace, system32)
        location = workspace / ("绿色版 test \U0001f9ea" if args.unicode_path else "portable smoke test")
        with ZipFile(args.archive) as archive:
            templates = verify_archive_manifest(archive)
            archive.extractall(location)
        package = location / "Strategy Studio"
        env = {
            name: value for name, value in os.environ.items()
            if not name.upper().startswith(("PYTHON", "NODE_", "PG", "VIRTUAL_ENV", "CONDA"))
            and name.upper() not in {"PATH", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}
        }
        env["PATH"] = os.pathsep.join(map(str, (system32, windows)))
        try:
            verify_package(package, templates, system32, env)
        except (subprocess.SubprocessError, RuntimeError):
            for log in sorted((package / ".run").rglob("*.log")):
                print(f"\n--- {log.relative_to(package)} ---", flush=True)
                print(log.read_text(encoding="utf-8", errors="replace")[-12000:], flush=True)
            raise


if __name__ == "__main__":
    main()
