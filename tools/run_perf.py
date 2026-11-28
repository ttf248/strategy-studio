"""显式启用后使用 pytest 执行性能用例，并复用数据库隔离守护。

既有 --suite 维度当前共用 tests/perf 集合；--pattern 可按文件筛选。
普通功能重构只补性能案例，不运行性能测量。
"""

from __future__ import annotations

import argparse
import pathlib
import sys
import subprocess


REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
PERF_ROOT = REPO_ROOT / "tests" / "perf"

# 直接执行 ``python tools/run_perf.py`` 时，sys.path[0] 是 tools/；把仓库根
# 放在最前面，确保 gate 与被 discover 的用例读取同一个 tests.runtime_config。
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="性能测试 runner（默认走 perf.enabled gate）")
    parser.add_argument(
        "--suite",
        choices=("all", "service", "cli", "http"),
        default="all",
        help="要跑的 suite 维度（仅 perf 框架占位，未实现具体子目录时全部命中 tests/perf/ 根）。",
    )
    parser.add_argument(
        "--pattern",
        default="test_perf_*.py",
        help="性能测试文件 glob（默认 test_perf_*.py）。",
    )
    parser.add_argument(
        "--top-level-dir",
        default=str(REPO_ROOT),
        help="pytest 根目录，默认仓库根。",
    )
    return parser.parse_args()


def _load_perf_gate() -> bool:
    """从 ``tests/test-runtime.local.yaml`` / ``.example`` / ``.ci.yaml`` 读 ``perf.enabled``。

    缺省视为 False。``tests/runtime_config.py`` 已经有同一套解析逻辑，复用 helper。
    """
    try:
        from tests.runtime_config import enabled  # type: ignore[import-not-found]
    except ImportError:
        return False
    try:
        return bool(enabled("perf"))
    except Exception:
        return False


def main() -> int:
    args = _parse_args()

    perf_enabled = _load_perf_gate()
    if not perf_enabled:
        print(
            "[perf-runner] perf.enabled=false（tests/test-runtime.{local,ci,example}.yaml 默认关闭）。"
            " 本次将所有 perf 用例标记为 SKIPPED；如要真正跑，请把 perf.enabled 改为 true 后再调用本脚本。",
            file=sys.stderr,
        )
        return 0

    if not PERF_ROOT.exists():
        print(f"[perf-runner] {PERF_ROOT} 不存在，跳过。", file=sys.stderr)
        return 0

    files = sorted(str(path) for path in PERF_ROOT.rglob(args.pattern) if path.is_file())
    if not files:
        print("[perf-runner] 没有匹配的性能测试，跳过。", file=sys.stderr)
        return 0
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--rootdir", args.top_level_dir, *files],
        cwd=REPO_ROOT, check=False,
    )
    return result.returncode



if __name__ == "__main__":
    raise SystemExit(main())
