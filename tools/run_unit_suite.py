"""测试套件一键运行脚本。

设计原则：

- 默认 ``--scope all`` 收集全部非性能测试；真实联机测试仍由测试配置控制；
- ``--scope unit`` 仅跑 ``tests/cli业务流程``、``tests/Web接口契约``、
  ``tests/应用层单测`` 这三个本次重构重点守护目录；
- ``--scope smoke`` 与 unit 一样运行三个入口层测试目录，不保证耗时；
- 输出格式保留 pytest 原生 ``-q``，CI / 终端均可直接消费；
- 脚本本身不写任何本地缓存 / 临时文件，纯净只读。

退出码：

- 0 = 所有用例 PASS；
- 非 0 = pytest 返回值（失败 / 收集错误）。

使用：

    python tools/run_unit_suite.py
    python tools/run_unit_suite.py --scope unit
    python tools/run_unit_suite.py --scope smoke -- -k keyword
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SCOPE_TARGETS: dict[str, tuple[str, ...]] = {
    "unit": (
        "tests/cli业务流程",
        "tests/Web接口契约",
        "tests/应用层单测",
    ),
    "smoke": (
        "tests/cli业务流程",
        "tests/Web接口契约",
        "tests/应用层单测",
    ),
    "all": (
        "tests",
        "--ignore=tests/perf",
    ),
}


def build_pytest_command(scope: str, extra: list[str]) -> list[str]:
    targets = SCOPE_TARGETS[scope]
    cmd: list[str] = [sys.executable, "-m", "pytest", "-q"]
    cmd.extend(targets)
    if extra:
        cmd.extend(extra)
    return cmd


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Strategy Studio 测试套件一键运行入口",
    )
    parser.add_argument(
        "--scope",
        choices=sorted(SCOPE_TARGETS),
        default="all",
        help="unit=本次重构重点守护的三个子目录；all=全量；smoke=unit 别名；"
        "默认 all（不含性能测试，联机测试由测试配置控制）",
    )
    parser.add_argument(
        "passthrough",
        nargs=argparse.REMAINDER,
        help="直接透传给 pytest，例如 -- -k test_api",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    passthrough = list(args.passthrough or [])
    # argparse.REMAINDER 会保留前导 "--"，需要剥掉避免重复。
    if passthrough and passthrough[0] == "--":
        passthrough = passthrough[1:]

    cmd = build_pytest_command(args.scope, passthrough)
    print("$ " + " ".join(shlex.quote(part) for part in cmd))
    completed = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
