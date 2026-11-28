"""Run the regular CLI with the Windows package's embedded database by default."""

from __future__ import annotations

from multiprocessing import freeze_support
import subprocess
import sys

from strategy_studio_cli import parse_args, run_action
from tools.start_windows_portable import STATE, portable_runtime


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv, prog="Strategy-Studio-CLI.bat")
    if args.base_config or args.action in {"validate", "dry-run"}:
        return run_action(args)
    with portable_runtime(attach_to_web=True, initialize=args.action != "init-db") as config_path:
        args.base_config = str(config_path)
        return run_action(args)


if __name__ == "__main__":
    freeze_support()
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(2)
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        print(f"绿色版 CLI 执行失败：{exc}\n数据库日志：{STATE / 'postgresql.log'}", file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        raise SystemExit(130)
