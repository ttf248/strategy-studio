"""命令行入口实现。

本项目以**终端 CLI 为主版本**。默认工作流：

    python strategy_studio_cli.py --config <yaml>

主版本覆盖的命令（CLI 主链路）：

- `task`：YAML 编排任务（validate / dry-run / run），单合约或合约池回测
- `symbol-pool`：托管合约池维护
- `run` / `batch` / `market`：单标的与批量提交（保留以兼容旧调用）

辅助模式（仅在需要"网页 / 远程访问 / 定时计划"时按需启动）：

- `platform` 子命令：API、Worker、Scheduler、手动同步
- 启动参数见 [doc/05-后端启动参数与配置清单.md](../../../doc/05-后端启动参数与配置清单.md)
"""

from __future__ import annotations

import argparse
from time import perf_counter

from loguru import logger

from strategy_studio.cli.platform_commands import (
    add_platform_subcommands,
    handle_check_db,
    handle_check_runtime,
    handle_indicators_backfill,
    handle_indicators_check,
    handle_init_db,
    handle_list_read_use_cases,
    handle_macro_check,
    handle_macro_sync,
    handle_market_universe_refresh,
    handle_platform_cleanup_jobs,
    handle_rebuild_coverage,
    handle_sync_now,
    handle_serve,
)
from strategy_studio.cli._presenters import (
    format_database_backtest_batch_row_lines,
    format_database_backtest_run_lines,
    format_market_backtest_submission_lines,
    validate_market_submission_inputs,
)
from strategy_studio.cli._registry import register_handler
from strategy_studio.cli.task_progress import CliTaskProgress
from strategy_studio.cli._arg_helpers import add_execution_arguments, add_strategy_arguments, resolve_batch_symbols
from strategy_studio.core.parallelism import resolve_jobs
from strategy_studio.cli.task_scheduler import handle_task_schedule
from strategy_studio.cli.task_commands import (
    add_task_subcommands,
    handle_task_dry_run,
    handle_task_run,
    handle_task_validate,
)
from strategy_studio.cli.symbol_pool_commands import (
    add_symbol_pool_subcommands,
    handle_symbol_pool_sync_fixed,
    handle_symbol_pool_update,
)
from strategy_studio.core.config import DEFAULT_MINUTE_INTERVAL, DEFAULT_MINUTE_PERIOD, DEFAULT_SYMBOL
from strategy_studio.core.logging import configure_logging
from strategy_studio.core.settings import DEFAULT_JOBS, DEFAULT_LOOKBACK_DAYS, DEFAULT_VALIDATION_RATIO, DEFAULT_VALIDATION_START


def build_parser() -> argparse.ArgumentParser:
    """构建面向数据库链路的命令行参数解析器。

    主版本命令：`task`（推荐入口）、`symbol-pool`。
    兼容旧命令：`run` / `batch` / `market`，已并入主版本语义。
    辅助模式命令：`platform`，仅在需要"网页 / 远程访问 / 定时计划"时按需启动。
    """
    parser = argparse.ArgumentParser(
        description=(
            "Strategy Studio CLI 工具。默认工作流："
            "`strategy_studio_cli.py --config <yaml>` 跑一次编排；"
            "辅助模式：`strategy_studio_server.py --config <yaml>` 启动常驻后端（按需）。"
            "子命令 --help 查看详细用法。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="同步数据库行情并执行单标的回测")
    run_parser.add_argument("--symbol", default=DEFAULT_SYMBOL, help="Yahoo Finance 标的代码")
    run_parser.add_argument("--interval", default=DEFAULT_MINUTE_INTERVAL, help="K 线周期，例如 1d、15m、1m")
    run_parser.add_argument("--period", default=DEFAULT_MINUTE_PERIOD, help="分钟 K 线同步窗口，例如 60d")
    run_parser.add_argument(
        "--proxy",
        default=None,
        help="Yahoo 代理地址；新入口使用 YAML proxy，本兼容命令已不作为主入口",
    )
    run_parser.add_argument("--validation-start", default=DEFAULT_VALIDATION_START, help="日线样本外起始日期")
    run_parser.add_argument("--validation-end", default=None, help="样本外验证终点（YYYY-MM-DD）；不传则到库内最新 K 线")
    run_parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS, help="日线样本内回看天数")
    run_parser.add_argument("--validation-ratio", type=float, default=DEFAULT_VALIDATION_RATIO, help="分钟线样本外比例")
    run_parser.add_argument("--jobs", default=str(DEFAULT_JOBS), help="寻参并行进程数；可传整数或 auto")
    add_strategy_arguments(run_parser)
    add_execution_arguments(run_parser)

    batch_parser = subparsers.add_parser("batch", help="批量同步数据库行情并执行回测")
    batch_parser.add_argument("--symbols", default=None, help="逗号分隔的 Yahoo Finance 标的代码，例如 1810.HK,SPY")
    batch_parser.add_argument("--symbol-set", default=None, help="数据库标的池 key，例如 nasdaq_100")
    batch_parser.add_argument("--interval", default=DEFAULT_MINUTE_INTERVAL, help="K 线周期，例如 1d、15m")
    batch_parser.add_argument("--period", default=DEFAULT_MINUTE_PERIOD, help="分钟 K 线同步窗口，例如 60d")
    batch_parser.add_argument("--download", action="store_true", help="批量运行前先同步数据库行情")
    batch_parser.add_argument(
        "--proxy",
        default=None,
        help="Yahoo 代理地址；新入口使用 YAML proxy，本兼容命令已不作为主入口",
    )
    batch_parser.add_argument("--validation-start", default=DEFAULT_VALIDATION_START, help="日线样本外起始日期")
    batch_parser.add_argument("--validation-end", default=None, help="样本外验证终点（YYYY-MM-DD）；不传则到库内最新 K 线")
    batch_parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS, help="日线样本内回看天数")
    batch_parser.add_argument("--validation-ratio", type=float, default=DEFAULT_VALIDATION_RATIO, help="分钟线样本外比例")
    batch_parser.add_argument("--jobs", default=str(DEFAULT_JOBS), help="单标的寻参并行进程数；可传整数或 auto")
    add_strategy_arguments(batch_parser)
    add_execution_arguments(batch_parser)

    market_parser = subparsers.add_parser("market", help="按市场或标的池批量提交回测（创建实验批次）")
    market_parser.add_argument(
        "--market",
        choices=["US", "HK", "CN", "JP"],
        default=None,
        help="目标市场代码，从 market_data_market_universe 读取合约清单；与 --symbol-set 二选一",
    )
    market_parser.add_argument("--symbol-set", default=None, help="数据库标的池 key，与 --market 二选一；优先使用")
    market_parser.add_argument("--interval", default="1d", help="K 线周期，例如 1d、15m")
    market_parser.add_argument("--max-symbols", type=int, default=50, help="单批标的上限，默认 50")
    market_parser.add_argument("--validation-start", default=DEFAULT_VALIDATION_START, help="日线样本外起始日期")
    market_parser.add_argument("--validation-end", default=None, help="样本外验证终点（YYYY-MM-DD）；不传则到库内最新 K 线")
    market_parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS, help="日线样本内回看天数")
    market_parser.add_argument("--validation-ratio", type=float, default=DEFAULT_VALIDATION_RATIO, help="分钟线样本外比例")
    market_parser.add_argument("--jobs", default=str(DEFAULT_JOBS), help="单标的寻参并行进程数；可传整数或 auto")
    add_strategy_arguments(market_parser)
    add_execution_arguments(market_parser)

    task_parser = subparsers.add_parser("task", help="CLI 任务编排入口（推荐）")
    task_subparsers = task_parser.add_subparsers(dest="task_command", required=True)
    add_task_subcommands(task_subparsers)

    symbol_pool_parser = subparsers.add_parser("symbol-pool", help="合约池管理命令")
    symbol_pool_subparsers = symbol_pool_parser.add_subparsers(dest="symbol_pool_command", required=True)
    add_symbol_pool_subcommands(symbol_pool_subparsers)

    platform_parser = subparsers.add_parser("platform", help="平台与运维命令分组")
    platform_subparsers = platform_parser.add_subparsers(dest="platform_command", required=True)
    add_platform_subcommands(platform_subparsers)

    add_platform_subcommands(subparsers)
    return parser


def handle_run(args: argparse.Namespace) -> int:
    """执行"数据库同步 -> 提交回测 -> 同步执行"的完整链路。

    链路实现搬到 :mod:`strategy_studio.application.use_cases.backtests`，
    handler 只负责日志分阶段打印、stdout 折叠、退出码。
    """
    from strategy_studio.application.use_cases.backtests import (
        run_and_submit_database_backtest,
    )

    started_at = perf_counter()
    logger.info("收到 run 命令: symbol={} interval={} strategy={}", args.symbol, args.interval, args.strategy)

    logger.info("[1/3] 开始同步数据库行情")
    logger.info("[1/3] 进入 use_case: run_and_submit_database_backtest")
    with CliTaskProgress() as progress:
        with progress.operation(f"数据库回测 {args.symbol} · 同步并执行"):
            sync_result, job_payload = run_and_submit_database_backtest(
                symbol=args.symbol,
                interval=args.interval,
                strategy_kind=args.strategy,
                validation_start=args.validation_start,
                validation_end=args.validation_end,
                lookback_days=args.lookback_days,
                validation_ratio=args.validation_ratio,
                execution_profile=args.execution_profile,
                commission_bps=args.commission_bps,
                slippage_bps=args.slippage_bps,
                max_position_ratio=args.max_position_ratio,
                stop_loss_pct=args.stop_loss_pct,
                cooldown_bars=args.cooldown_bars,
                benchmark=args.benchmark,
                left_side_policy=args.left_side_policy,
                force_exit_loss_pct=args.force_exit_loss_pct,
                jobs=args.jobs,
                period=args.period,
                proxy=args.proxy,
            )
        for line in format_database_backtest_run_lines(sync_result, job_payload):
            progress.print(line)
    logger.info("[2/3] 数据库回测任务执行结束: job_id={} status={}", job_payload["id"], job_payload["status"])
    logger.info("run 命令完成: job_id={} elapsed={:.2f}s", job_payload["id"], perf_counter() - started_at)
    return 0 if job_payload["status"] == "succeeded" else 1


def handle_batch(args: argparse.Namespace) -> int:
    """批量执行多个标的的数据库回测流程。

    per-symbol 回测核心搬到 ``submit_database_backtest_per_symbol``，
    handler 只负责预算 elapsed 与折叠为每行 presenter 输出。
    """
    from strategy_studio.application.use_cases.backtests import (
        submit_database_backtest_per_symbol,
    )

    started_at = perf_counter()
    symbols, specs_by_symbol = resolve_batch_symbols(args)
    logger.info("收到 batch 命令: symbols={} interval={} download={}", symbols, args.interval, args.download)

    with CliTaskProgress() as progress:
        with progress.operation(f"批量数据库回测 · {len(symbols)} 个标的"):
            rows = submit_database_backtest_per_symbol(
                symbols=symbols,
                specs_by_symbol=specs_by_symbol,
                strategy_kind=args.strategy,
                interval=args.interval,
                download=bool(args.download),
                validation_start=args.validation_start,
                validation_end=args.validation_end,
                lookback_days=args.lookback_days,
                validation_ratio=args.validation_ratio,
                execution_profile=args.execution_profile,
                commission_bps=args.commission_bps,
                slippage_bps=args.slippage_bps,
                max_position_ratio=args.max_position_ratio,
                stop_loss_pct=args.stop_loss_pct,
                cooldown_bars=args.cooldown_bars,
                benchmark=args.benchmark,
                left_side_policy=args.left_side_policy,
                force_exit_loss_pct=args.force_exit_loss_pct,
                jobs=args.jobs,
                period=args.period,
                proxy=args.proxy,
            )
        ok_count = sum(1 for row in rows if row["Status"] == "succeeded")
        progress.print(f"批量数据库回测完成: 成功 {ok_count}/{len(rows)}，详情如下：")
        for row in rows:
            progress.print(format_database_backtest_batch_row_lines(row))
        progress.print("所有成功结果均已写入数据库；请通过前端结果库或 API 查看详细回测输出。")
    logger.info("batch 命令完成: success={}/{} elapsed={:.2f}s", ok_count, len(rows), perf_counter() - started_at)
    return 0 if ok_count == len(rows) else 1


def handle_market(args: argparse.Namespace) -> int:
    """按市场或标的池批量提交回测，创建实验批次由 Worker 异步执行。"""
    from strategy_studio.application.use_cases.backtests import (
        submit_market_backtest_exp,
    )

    started_at = perf_counter()
    logger.info(
        "收到 market 命令: market={} symbol_set={} strategy={} interval={}",
        args.market,
        args.symbol_set,
        args.strategy,
        args.interval,
    )

    try:
        validate_market_submission_inputs(args)
    except ValueError as exc:
        print(f"错误: {exc}")
        return 1

    try:
        with CliTaskProgress() as progress:
            with progress.operation("提交市场批量回测实验"):
                result = submit_market_backtest_exp(
                    market_code=args.market,
                    symbol_set=args.symbol_set,
                    interval=args.interval,
                    strategy_kind=args.strategy,
                    max_symbols=args.max_symbols,
                    validation_start=args.validation_start,
                    validation_end=args.validation_end,
                    lookback_days=args.lookback_days,
                    validation_ratio=args.validation_ratio,
                    execution_profile=args.execution_profile,
                    commission_bps=args.commission_bps,
                    slippage_bps=args.slippage_bps,
                    max_position_ratio=args.max_position_ratio,
                    stop_loss_pct=args.stop_loss_pct,
                    cooldown_bars=args.cooldown_bars,
                    benchmark=args.benchmark,
                    left_side_policy=args.left_side_policy,
                    force_exit_loss_pct=args.force_exit_loss_pct,
                    jobs=args.jobs,
                )
            for line in format_market_backtest_submission_lines(result):
                progress.print(line)
    except Exception as exc:
        logger.error("市场批量回测提交失败: {}", exc)
        print(f"错误: {exc}")
        return 1
    experiment_id = result.get("id")
    run_count = len(result.get("runs") or [])
    logger.info("market 命令完成: experiment_id={} runs={} elapsed={:.2f}s", experiment_id, run_count, perf_counter() - started_at)
    return 0


def _register_all_handlers() -> None:
    """把全部 CLI handler 注册到 _registry；供 main() 调度使用。"""

    register_handler("run", handle_run)
    register_handler("batch", handle_batch)
    register_handler("market", handle_market)
    register_handler("task-validate", handle_task_validate)
    register_handler("task-dry-run", handle_task_dry_run)
    register_handler("task-run", handle_task_run)
    register_handler("task-schedule", handle_task_schedule)
    register_handler("symbol-pool-sync-fixed", handle_symbol_pool_sync_fixed)
    register_handler("symbol-pool-update", handle_symbol_pool_update)
    register_handler("init-db", handle_init_db)
    register_handler("list-read-use-cases", handle_list_read_use_cases)
    register_handler("check-db", handle_check_db)
    register_handler("check-runtime", handle_check_runtime)
    register_handler("rebuild-coverage", handle_rebuild_coverage)
    register_handler("indicators-backfill", handle_indicators_backfill)
    register_handler("indicators-check", handle_indicators_check)
    register_handler("macro-sync", handle_macro_sync)
    register_handler("macro-check", handle_macro_check)
    register_handler("market-universe-refresh", handle_market_universe_refresh)
    register_handler("platform-cleanup-jobs", handle_platform_cleanup_jobs)
    register_handler("sync-now", handle_sync_now)
    register_handler("serve", handle_serve)


def main(argv: list[str] | None = None) -> int:
    """命令行主入口。"""
    configure_logging()
    _register_all_handlers()
    parser = build_parser()
    args = parser.parse_args(argv)

    from strategy_studio.cli._registry import get_handler

    try:
        if args.command == "task":
            return get_handler(f"task-{args.task_command}")(args)
        if args.command == "platform":
            return get_handler(args.platform_command)(args)
        if args.command == "symbol-pool":
            return get_handler(f"symbol-pool-{args.symbol_pool_command}")(args)
        return get_handler(args.command)(args)
    except Exception as exc:
        logger.error("命令执行失败: {}", exc)
        print(f"错误: {exc}")
        return 1
