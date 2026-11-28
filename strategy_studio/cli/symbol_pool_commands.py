from __future__ import annotations

"""合约池 CLI 命令。"""

import argparse
import json

from strategy_studio.application.use_cases import symbols as symbols_use_case
from strategy_studio.cli._presenters import (
    format_symbol_pool_sync_fixed_lines,
    format_symbol_pool_update_lines,
)
from strategy_studio.cli.task_progress import CliTaskProgress
from strategy_studio.domains.symbols.pool_updaters import SUPPORTED_POOL_UPDATE_KEYS


def add_symbol_pool_subcommands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    update_parser = subparsers.add_parser("update", help="更新托管合约池成分")
    update_parser.add_argument(
        "--pool",
        required=True,
        choices=(*SUPPORTED_POOL_UPDATE_KEYS, "all"),
        help="合约池 key；all 表示依次更新全部支持的托管池",
    )
    update_parser.add_argument("--json", action="store_true", help="以 JSON 输出更新结果")

    sync_fixed_parser = subparsers.add_parser("sync-fixed", help="同步固定研究池，并清理仓库已退役的内置池")
    sync_fixed_parser.add_argument("--json", action="store_true", help="以 JSON 输出同步结果")


def handle_symbol_pool_update(args: argparse.Namespace) -> int:
    pool_keys = list(SUPPORTED_POOL_UPDATE_KEYS) if args.pool == "all" else [args.pool]
    results = []
    if args.json:
        for pool_key in pool_keys:
            results.append(symbols_use_case.refresh_symbol_pool(pool_key))
        print(json.dumps({"results": results}, ensure_ascii=False, indent=2))
        return 0
    with CliTaskProgress() as progress:
        handle = (
            progress.add_task("更新托管合约池", total=float(len(pool_keys)))
            if progress.is_interactive
            else None
        )
        for index, pool_key in enumerate(pool_keys, start=1):
            with progress.operation(f"更新合约池 {pool_key}"):
                result = symbols_use_case.refresh_symbol_pool(pool_key)
            results.append(result)
            if handle is not None:
                progress.update(handle, completed=float(index), description=f"更新合约池 {pool_key} ({index}/{len(pool_keys)})")
            for line in format_symbol_pool_update_lines(result):
                progress.print(line)
        if handle is not None:
            progress.finish(handle, message=f"托管合约池更新完成：{len(results)}/{len(pool_keys)}")
    return 0


def handle_symbol_pool_sync_fixed(args: argparse.Namespace) -> int:
    if args.json:
        result = symbols_use_case.ensure_fixed_symbol_pools()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    with CliTaskProgress() as progress:
        with progress.operation("同步固定研究合约池"):
            result = symbols_use_case.ensure_fixed_symbol_pools()
        for line in format_symbol_pool_sync_fixed_lines(result):
            progress.print(line)
    return 0
