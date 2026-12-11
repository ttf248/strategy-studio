from __future__ import annotations

"""Strategy Studio CLI 独立入口。"""

import argparse
from dataclasses import replace
from multiprocessing import freeze_support
from pathlib import Path
import sys

import os

from strategy_studio.modules import ModulesRuntimeConfig, activate_module_graph, resolve_module_graph
from strategy_studio.core.entrypoint import configure_console_encoding
from strategy_studio.core.logging import configure_logging
from strategy_studio.core.runtime_config import (
    activate_runtime_config,
    load_and_activate_default_runtime_config,
    resolve_runtime_relative_path,
)


def _is_runtime_config_path(config_path: str | None) -> bool:
    """根据文件名识别公共运行时配置，避免误当任务 YAML 执行。"""

    return bool(config_path and Path(config_path).name.startswith("strategy-studio"))


def parse_args(argv: list[str] | None = None, *, prog: str | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=prog, description="Strategy Studio CLI 入口。默认直接执行任务 YAML。")
    parser.add_argument(
        "--action",
        default="run",
        choices=("run", "validate", "dry-run", "schedule", "init-db", "check-db", "check-runtime"),
        help="执行动作；默认 run。",
    )
    parser.add_argument("--config", help="任务 YAML 路径；当 action=schedule 时可改为调度 YAML 路径")
    parser.add_argument("--base-config", help="指定公共运行时配置 YAML")
    parser.add_argument("--once", action="store_true", help="仅供 action=schedule 使用：只检查当前分钟并退出")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--profile")
    scope.add_argument("--modules")
    args = parser.parse_args(argv)

    configure_console_encoding()
    if args.action in {"run", "validate", "dry-run"} and _is_runtime_config_path(args.config):
        raise ValueError(
            f"{args.config} 是公共运行时配置，不是任务 YAML，不能通过 --config 执行。"
            f"如需初始化数据库，请执行：python strategy_studio_cli.py --base-config {args.config} --action init-db"
        )
    if args.action in {"init-db", "check-db", "check-runtime"} and args.config:
        if args.base_config:
            raise ValueError(f"action={args.action} 不要同时提供 --config 和 --base-config。")
        args.base_config = args.config
    if args.action in {"run", "validate", "dry-run"} and not args.config:
        raise ValueError(f"action={args.action} 必须提供 --config <任务 YAML>。")
    return args


def run_action(args: argparse.Namespace) -> int:
    configure_logging()
    runtime_config = load_and_activate_default_runtime_config(args.base_config)
    profile = getattr(args, "profile", None)
    modules = getattr(args, "modules", None)
    if profile is None and modules is None:
        modules = os.environ.get("STRATEGY_STUDIO_MODULES") or None
    graph = resolve_module_graph(runtime_config.modules, cli_profile=profile, cli_modules=modules)
    activate_module_graph(graph)
    activate_runtime_config(replace(runtime_config, modules=ModulesRuntimeConfig(
        profile=None if graph.profile == "custom" else graph.profile,
        enabled=graph.requested_modules if graph.profile == "custom" else (),
        nav_show_dependencies=graph.nav_show_dependencies,
        start_dependency_workers=graph.start_dependency_workers,
    )))
    cli_config = runtime_config.cli

    if args.action in {"validate", "dry-run", "run"}:
        task_args = argparse.Namespace(
            config=args.config,
            max_processes=None,
            default_max_processes=cli_config.max_processes,
            poll_interval=cli_config.poll_interval_seconds,
        )
    elif args.action == "schedule":
        scheduler_config = args.config or str(resolve_runtime_relative_path(runtime_config.scheduler.config))
        task_args = argparse.Namespace(
            config=scheduler_config,
            poll_seconds=runtime_config.scheduler.poll_seconds,
            once=bool(args.once or runtime_config.scheduler.once),
        )
    else:
        task_args = argparse.Namespace()

    if args.action == "validate":
        from strategy_studio.cli.task_commands import handle_task_validate

        return handle_task_validate(task_args)
    if args.action == "dry-run":
        from strategy_studio.cli.task_commands import handle_task_dry_run

        return handle_task_dry_run(task_args)
    if args.action == "run":
        from strategy_studio.cli.task_commands import handle_task_run

        return handle_task_run(task_args)
    if args.action == "schedule":
        from strategy_studio.cli.task_scheduler import handle_task_schedule

        return handle_task_schedule(task_args)
    if args.action == "init-db":
        activate_module_graph(resolve_module_graph())
        from strategy_studio.cli.platform_commands import handle_init_db

        return handle_init_db(argparse.Namespace())
    if args.action == "check-db":
        from strategy_studio.cli.platform_commands import handle_check_db

        return handle_check_db(argparse.Namespace(json=False))
    if args.action == "check-runtime":
        from strategy_studio.cli.platform_commands import handle_check_runtime

        return handle_check_runtime(argparse.Namespace(json=False))
    raise ValueError(
        "--action 仅支持 validate / dry-run / run / schedule / init-db / check-db / check-runtime，"
        f"收到 {args.action!r}。"
    )


def main(argv: list[str] | None = None) -> int:
    return run_action(parse_args(argv))


if __name__ == "__main__":
    freeze_support()
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(2)
