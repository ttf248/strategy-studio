from __future__ import annotations

"""CLI 任务编排命令。"""

import argparse
import dataclasses
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from loguru import logger

from strategy_studio.application.tasks.executor import (
    _CliDirectTaskFailure,
    execute_task_plan_direct,
    validate_plan_against_modules,
)
from strategy_studio.application.use_cases.market_data import (
    validate_incremental_derivative_capabilities,
)
from strategy_studio.core.runtime_config import activate_runtime_config, get_runtime_config
from strategy_studio.cli._presenters import format_task_summary_line
from strategy_studio.cli.task_config import load_cli_task_plan
from strategy_studio.application.tasks.models import (
    CliTaskPlan,
    InstrumentPipelineTaskConfig,
    MarketUniverseRefreshTaskConfig,
    MarketSignalPipelineTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
    TaskConfig,
)
from strategy_studio.cli.task_progress import CliTaskProgress
from strategy_studio.modules import get_active_module_graph
from strategy_studio.domains.market_data.runtime_config import (
    clear_market_data_runtime_config_cache,
    load_market_data_runtime_config,
)


def add_task_subcommands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    validate_parser = subparsers.add_parser("validate", help="校验任务 YAML/JSON 配置")
    validate_parser.add_argument("--config", required=True, help="任务配置文件路径，推荐 YAML")

    dry_run_parser = subparsers.add_parser("dry-run", help="解析配置并打印将执行的任务计划")
    dry_run_parser.add_argument("--config", required=True, help="任务配置文件路径，推荐 YAML")

    run_parser = subparsers.add_parser("run", help="按配置顺序执行 CLI 任务")
    run_parser.add_argument("--config", required=True, help="任务配置文件路径，推荐 YAML")
    run_parser.add_argument("--max-processes", type=int, default=None, help="CLI 直跑并发数；不传时读取 YAML execution.max_processes，默认 1，上限 8")
    run_parser.add_argument("--poll-interval", type=float, default=1.0, help="CLI 进度轮询间隔秒数，默认 1")

    schedule_parser = subparsers.add_parser("schedule", help="常驻调度多个 CLI YAML 任务")
    schedule_parser.add_argument(
        "--config",
        default=None,
        help="调度配置文件路径；新入口默认读取 YAML scheduler.config",
    )
    schedule_parser.add_argument(
        "--poll-seconds",
        type=float,
        default=None,
        help="调度轮询间隔秒数；新入口默认读取 YAML scheduler.poll_seconds",
    )
    schedule_parser.add_argument("--once", action="store_true", help="只检查当前分钟应触发的任务并退出，便于部署验证")


def handle_task_validate(args: argparse.Namespace) -> int:
    plan = load_cli_task_plan(args.config)
    validate_plan_against_modules(plan, get_active_module_graph())
    runtime_config = _validate_runtime_config(plan)
    print(f"任务配置校验通过：{plan.source_path}")
    print(
        "运行时配置: "
        f"download_intervals={','.join(runtime_config.download_intervals)} "
        f"indicator_keys={len(runtime_config.indicator_keys)} "
        f"signal_keys={len(runtime_config.signal_keys)} "
        f"include_short_segments={runtime_config.include_short_segments} "
        f"max_processes={plan.execution.max_processes or '-'} "
        f"compute_workers={plan.execution.compute_workers or '-'} "
        f"skip_download_stage={plan.execution.skip_download_stage} "
        f"force_derivative_recalculation={plan.execution.force_derivative_recalculation}"
        f" force_read_model_rebuild={plan.execution.force_read_model_rebuild}"
        f" console_display={plan.execution.console_display}"
    )
    for index, task in enumerate(plan.tasks, start=1):
        print(f"{index}. {format_task_summary_line(task)}")
    return 0


def handle_task_dry_run(args: argparse.Namespace) -> int:
    plan = load_cli_task_plan(args.config)
    validate_plan_against_modules(plan, get_active_module_graph())
    runtime_config = _validate_runtime_config(plan)
    print(f"Dry Run: {plan.source_path}")
    print(f"- version={plan.version}")
    print(f"- execution.max_processes={plan.execution.max_processes or '-'}")
    print(f"- execution.compute_workers={plan.execution.compute_workers or '-'}")
    print(f"- execution.skip_download_stage={plan.execution.skip_download_stage}")
    print(f"- execution.force_derivative_recalculation={plan.execution.force_derivative_recalculation}")
    print(f"- execution.force_read_model_rebuild={plan.execution.force_read_model_rebuild}")
    print(f"- execution.console_display={plan.execution.console_display}")
    print(f"- download_intervals={','.join(runtime_config.download_intervals)}")
    print(f"- period_by_interval={runtime_config.to_summary()['period_by_interval']}")
    print(f"- indicator_keys={list(runtime_config.indicator_keys)}")
    print(f"- signal_keys={list(runtime_config.signal_keys)}")
    print(f"- include_short_segments={runtime_config.include_short_segments}")
    print("- tasks:")
    for index, task in enumerate(plan.tasks, start=1):
        print(f"  {index}. {format_task_summary_line(task)}")
    return 0


def handle_task_run(args: argparse.Namespace) -> int:
    try:
        run_cli_task_config(
            args.config,
            max_processes=getattr(args, "max_processes", None),
            default_max_processes=getattr(args, "default_max_processes", None),
            poll_interval=float(getattr(args, "poll_interval", 1.0) or 1.0),
        )
    except _CliDirectTaskFailure as exc:
        # 业务任务至少一项失败：进度日志已经在 stdout 上输出过
        # ``status=failed``，这里把执行器封装的失败明细打到 stderr，
        # 返回非零退出码，避免让 RuntimeError 子类一路冒泡到 Python
        # 默认 handler、造成 Traceback。
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已收到中断信号，活动任务已请求取消，本次 CLI run 已收口。")
        return 130
    return 0


def run_cli_task_config(
    config: str | Path,
    *,
    max_processes: int | None = None,
    default_max_processes: int | None = None,
    poll_interval: float = 1.0,
) -> dict[str, object]:
    """执行一个 CLI 任务配置并返回 run_key/status 汇总。

    ``task schedule`` 复用这个函数，避免通过子进程重新解析控制台输出。
    """

    plan = load_cli_task_plan(config)
    validate_plan_against_modules(plan, get_active_module_graph())
    logger.info("收到 task run 命令: config={} tasks={}", plan.source_path, len(plan.tasks))

    with _activate_runtime_config(plan.source_path):
        runtime_config = load_market_data_runtime_config()
        resolved_max_processes = _resolve_task_run_max_processes(
            max_processes,
            plan,
            default_max_processes=default_max_processes,
        )
        resolved_compute_workers = _resolve_task_run_compute_workers(plan)
        resolved_skip_download_stage = _resolve_task_run_skip_download_stage(plan)
        force_derivative_recalculation = bool(plan.execution.force_derivative_recalculation)
        force_read_model_rebuild = bool(plan.execution.force_read_model_rebuild)
        with CliTaskProgress(display_mode=plan.execution.console_display) as progress:
            progress.print(
                "已加载任务配置: "
                f"{plan.source_path} "
                f"(download_intervals={','.join(runtime_config.download_intervals)} "
                f"max_processes={resolved_max_processes} "
                f"compute_workers={resolved_compute_workers} "
                f"skip_download_stage={resolved_skip_download_stage} "
                f"force_derivative_recalculation={force_derivative_recalculation} "
                f"force_read_model_rebuild={force_read_model_rebuild} "
                f"progress_interval_seconds={plan.execution.progress_interval_seconds} "
                f"console_display={plan.execution.console_display} "
                f"derivative_memory_limit_mb={plan.execution.derivative_memory_limit_mb or 'auto'} "
                f"derivative_batch_symbols={plan.execution.derivative_batch_symbols or 'auto'})"
            )
            return execute_task_plan_direct(
                plan,
                progress=progress,
                max_processes=resolved_max_processes,
                compute_workers=resolved_compute_workers,
                skip_download_stage=resolved_skip_download_stage,
                force_derivative_recalculation=force_derivative_recalculation,
                force_read_model_rebuild=force_read_model_rebuild,
                progress_interval_seconds=plan.execution.progress_interval_seconds,
                derivative_memory_limit_mb=plan.execution.derivative_memory_limit_mb,
                derivative_batch_symbols=plan.execution.derivative_batch_symbols,
                worker_poll_interval_seconds=float(poll_interval or 1.0),
                monitor_interval_seconds=float(poll_interval or 1.0),
            )


def _resolve_task_run_max_processes(
    raw_value: int | None,
    plan: CliTaskPlan,
    *,
    default_max_processes: int | None = None,
) -> int:
    """解析 CLI 直跑并发数。

    优先级：命令行显式值 > 任务 YAML > 公共运行时默认值 > 内置默认 1。
    """

    candidate = raw_value
    if candidate is None:
        candidate = plan.execution.max_processes
    if candidate is None:
        candidate = default_max_processes
    value = int(candidate or 1)
    if not 1 <= value <= 8:
        raise ValueError("--max-processes / execution.max_processes 必须在 1-8 之间。")
    return value


def _resolve_task_run_compute_workers(plan: CliTaskPlan) -> int:
    candidate = plan.execution.compute_workers
    if candidate is None:
        cpu_count = os.cpu_count() or 4
        candidate = max(1, min(16, cpu_count * 2))
    value = int(candidate or 1)
    if not 1 <= value <= 32:
        raise ValueError("execution.compute_workers 必须在 1-32 之间。")
    return value


def _resolve_task_run_skip_download_stage(plan: CliTaskPlan) -> bool:
    return bool(plan.execution.skip_download_stage)


def _validate_runtime_config(plan: CliTaskPlan):
    with _activate_runtime_config(plan.source_path):
        runtime_config = load_market_data_runtime_config()
        for task in plan.tasks:
            if isinstance(task, MarketSignalPipelineTaskConfig):
                validate_incremental_derivative_capabilities(
                    runtime_config.with_signal_keys(task.signal_keys)
                )
        return runtime_config


@contextmanager
def _activate_runtime_config(config_path: Path) -> Iterator[None]:
    previous = get_runtime_config()
    task_market_data_runtime = _load_task_market_data_runtime(config_path)
    clear_market_data_runtime_config_cache()
    if task_market_data_runtime:
        activate_runtime_config(
            dataclasses.replace(
                previous,
                market_data_runtime=task_market_data_runtime,
            )
        )
    try:
        yield
    finally:
        clear_market_data_runtime_config_cache()
        activate_runtime_config(previous)


def _load_task_market_data_runtime(config_path: Path) -> dict[str, object]:
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ValueError("读取 YAML 配置需要安装 PyYAML，请先安装 requirements.txt。") from exc

    payload = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        return {}
    nested = payload.get("market_data_runtime")
    if nested is None:
        return {}
    if not isinstance(nested, dict):
        raise ValueError("market_data_runtime 必须是对象。")
    return dict(nested)
