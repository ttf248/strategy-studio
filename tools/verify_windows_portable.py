"""Smoke test the actual ZIP in a fresh directory with only Windows on PATH."""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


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
            archive.extractall(location)
        package = location / "Strategy Studio"
        env = {
            name: value for name, value in os.environ.items()
            if not name.upper().startswith(("PYTHON", "NODE_", "PG", "VIRTUAL_ENV"))
            and name.upper() not in {"PATH", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"}
        }
        env["PATH"] = os.pathsep.join(map(str, (system32, windows)))
        try:
            subprocess.run(
                [str(system32 / "cmd.exe"), "/d", "/c", "Start-Strategy-Studio.bat --verify"],
                cwd=package, env=env, check=True, timeout=600,
            )
            if (package / ".run/portable/postgresql/postmaster.pid").exists():
                raise RuntimeError("The packaged PostgreSQL process did not stop.")
        except (subprocess.SubprocessError, RuntimeError):
            for log in sorted((package / ".run").rglob("*.log")):
                print(f"\n--- {log.relative_to(package)} ---", flush=True)
                print(log.read_text(encoding="utf-8", errors="replace")[-12000:], flush=True)
            raise


if __name__ == "__main__":
    main()
