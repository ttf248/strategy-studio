"""Bundle the already-built Windows frontend with the app and its runtimes."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "strategy-studio-windows-x64.zip"
PYTHON_URL = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"
NODE_URL = "https://nodejs.org/dist/v22.23.5/node-v22.23.5-win-x64.zip"
POSTGRES_URL = "https://get.enterprisedb.com/postgresql/postgresql-16.16-2-windows-x64-binaries.zip"


def download(url: str, expected: str, cache: Path) -> Path:
    archive = cache / url.rsplit("/", 1)[1]
    if not archive.exists():
        print(f"Downloading {url}", flush=True)
        partial = archive.with_suffix(".partial")
        with urlopen(url, timeout=90) as response, partial.open("wb") as output:
            shutil.copyfileobj(response, output)
        partial.replace(archive)
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            archive.unlink()
            raise ValueError(f"Runtime checksum mismatch: {archive.name}")
    return archive


def tracked_files(*paths: str) -> list[str]:
    tracked = subprocess.check_output([
        "git", "ls-files", "-z", "--", *paths,
    ], cwd=ROOT)
    return list(filter(None, tracked.decode("utf-8").split("\0")))


def copy_app(stage: Path) -> None:
    for name in tracked_files(
        "strategy_studio", "alembic", "alembic.ini", "strategy_studio_cli.py", "strategy_studio_server.py",
        "config", "deploy/config", "samples",
    ):
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    (stage / "tools").mkdir()
    for name in ("service_processes.py", "start_production.py", "start_windows_portable.py", "run_windows_portable_cli.py"):
        shutil.copy2(ROOT / "tools" / name, stage / "tools" / name)
    for name in ("Start-Strategy-Studio.bat", "Strategy-Studio-CLI.bat"):
        shutil.copy2(ROOT / "deploy/windows" / name, stage)
    shutil.copy2(ROOT / "run_cli_market_signal_pipeline.bat", stage)
    shutil.copy2(ROOT / "doc/Windows绿色版.md", stage / "使用说明.md")
    next_build = ROOT / "frontend/.next"
    next_target = stage / "frontend/.next"
    shutil.copytree(
        next_build / "standalone", next_target / "standalone",
        ignore=shutil.ignore_patterns(".production-launch.lock", "strategy-studio-frontend-runtime.json"),
    )
    shutil.copy2(next_build / "BUILD_ID", next_target)


def install_runtimes(stage: Path, cache: Path) -> None:
    python = stage / "runtime/python"
    with ZipFile(download(PYTHON_URL, "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38", cache)) as source:
        source.extractall(python)
    # Embeddable Python resolves these paths relative to python.exe, including in worker subprocesses.
    (python / "python313._pth").write_text(
        "python313.zip\n.\nLib\\site-packages\n..\\..\n", encoding="ascii",
    )
    subprocess.run([
        sys.executable, "-m", "pip", "install", "--no-compile",
        "--target", str(python / "Lib/site-packages"), "-r", str(ROOT / "requirements.txt"),
    ], cwd=ROOT, check=True)

    node = stage / "runtime/node"
    node.mkdir()
    with ZipFile(download(NODE_URL, "4a191082e9706866830379d577d2cc8a50c776fcd9436a8d061b063ed0d9a0e3", cache)) as source:
        for name in ("node.exe", "LICENSE"):
            (node / name).write_bytes(source.read("node-v22.23.5-win-x64/" + name))

    with ZipFile(download(POSTGRES_URL, "add1de261b150e6923266abee293f05050795e73f5356158aee4221a2170c073", cache)) as source:
        source.extractall(stage / "runtime", [
            name for name in source.namelist()
            if name.startswith(("pgsql/bin/", "pgsql/lib/", "pgsql/share/"))
            or name in {"pgsql/server_license.txt", "pgsql/commandlinetools_3rd_party_licenses.txt"}
        ])
    postgres = stage / "runtime/postgresql"
    (stage / "runtime/pgsql").rename(postgres)

    # Visual Studio supplies the licensed app-local CRT used by native DLLs on clean Windows.
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    crt_files = subprocess.check_output([
        str(vswhere), "-products", "*", "-utf8",
        "-find", r"VC\Redist\MSVC\**\x64\Microsoft.VC*.CRT\msvcp140.dll",
    ], encoding="utf-8").splitlines()
    directories = [
        Path(name).parent for name in crt_files
        if re.fullmatch(r"\d+\.\d+\.\d+", Path(name).parents[2].name)
    ]
    if not directories:
        raise RuntimeError("Visual Studio C++ x64 app-local redistributable files are missing.")
    crt = max(directories, key=lambda path: tuple(map(int, path.parents[1].name.split("."))))
    for dll in crt.glob("*.dll"):
        for directory in (python, postgres / "bin", node):
            target = directory / dll.name
            if not target.exists():
                shutil.copy2(dll, target)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-cache", type=Path, help="Reuse checksum-verified runtime archives")
    args = parser.parse_args()
    if sys.platform != "win32" or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 13):
        parser.error("Build on Windows x64 with Python 3.13.")

    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="ss-build-") as work:
        workspace = Path(work)
        cache = args.runtime_cache or workspace / "downloads"
        cache.mkdir(parents=True, exist_ok=True)
        stage = workspace / "Strategy Studio"
        stage.mkdir()
        copy_app(stage)
        install_runtimes(stage, cache)
        archive = workspace / PACKAGE
        with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=5) as output:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    output.write(path, path.relative_to(workspace))
        temporary = dist / (PACKAGE + ".tmp")
        shutil.copyfile(archive, temporary)
        temporary.replace(dist / PACKAGE)
        print(f"Built {dist / PACKAGE}", flush=True)


if __name__ == "__main__":
    main()
