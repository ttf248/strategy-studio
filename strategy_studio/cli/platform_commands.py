from __future__ import annotations

"""平台服务和数据库维护相关命令入口。"""

import argparse
import importlib
import json
import os
import subprocess

from strategy_studio.core.platform_api_guard import (
    get_windows_listener_pid,
    is_tcp_port_in_use,
    probe_existing_platform_api,
    replace_existing_platform_api,
)
from strategy_studio.cli._presenters import (
    database_diagnostics_exit_code,
    format_database_diagnostics_lines,
    format_indicators_backfill_lines,
    format_indicators_check_lines,
    format_macro_check_lines,
    format_macro_sync_lines,
    format_market_universe_refresh_all_lines,
    format_market_universe_refresh_lines,
    format_platform_cleanup_lines,
    format_platform_runtime_status_lines,
    format_rebuild_coverage_lines,
    format_sync_result_lines,
    market_universe_refresh_exit_code,
    running_heartbeat_services,
    runtime_exit_code,
    sync_result_exit_code,
)
from strategy_studio.cli.printers import print_json, wants_json
from strategy_studio.cli.task_progress import CliTaskProgress
from strategy_studio.domains.platform_ops.metadata import SYNC_MODES, SYNC_PROVIDERS


def _build_missing_dependency_error(command_name: str, exc: ModuleNotFoundError) -> RuntimeError:
    """把缺少平台依赖的导入错误转换成可执行的中文提示。"""
    missing_module = exc.name or "未知模块"
    return RuntimeError(
        f"{command_name} 缺少 Python 依赖 `{missing_module}`。"
        "请先在当前 VS Code 选中的解释器里执行 `python -m pip install -r requirements.txt`；"
        "如果你使用本仓库默认命令，也可以执行 `py -3.13 -m pip install -r requirements.txt`。"
    )


def _import_platform_module(module_name: str, command_name: str):
    """按需导入平台模块，避免未装平台依赖时连其他 CLI 命令都无法启动。"""
    try:
        return importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        raise _build_missing_dependency_error(command_name, exc) from exc


def _run_interactive_operation(title: str, operation, lines) -> object:
    """以统一 Rich 生命周期展示耗时运维操作；非 TTY 保持原有逐行输出。"""

    with CliTaskProgress() as progress:
        with progress.operation(title):
            result = operation()
        for line in lines(result):
            progress.print(str(line))
        return result


def _describe_windows_listener(port: int) -> str | None:
    """尽量补充 Windows 下占用端口的 PID 和进程名。"""
    listener_pid = get_windows_listener_pid(port)
    if not listener_pid:
        return None
    process_name = _get_windows_process_name(listener_pid) or "未知进程"
    return f"PID={listener_pid} 进程名={process_name}"


def _get_windows_process_name(pid: str) -> str | None:
    """查询 Windows 进程名，失败时返回 None。"""
    process_name = "未知进程"
    try:
        tasklist_result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=True,
        )
        first_line = tasklist_result.stdout.strip().splitlines()[0]
        if first_line and not first_line.startswith("INFO:"):
            process_name = next((item.strip('"') for item in first_line.split(",") if item), process_name)
    except (IndexError, FileNotFoundError, subprocess.SubprocessError):
        return None
    return process_name


def _replace_existing_platform_api(host: str, port: int) -> bool:
    """如果端口占用者确认是本项目旧 API，则终止它并等待端口释放。"""
    return replace_existing_platform_api(host, port)


def _build_port_in_use_error(host: str, port: int) -> RuntimeError:
    """构造端口占用时的中文提示。"""
    listener_hint = _describe_windows_listener(port)
    base_message = f"API 监听地址 {host}:{port} 已被占用。"
    if probe_existing_platform_api(host, port):
        detail = "检测到当前端口上已经有本项目 API 在运行，请不要重复启动；需要重启时先停止现有 API 进程。"
    else:
        detail = "请先停止占用该端口的进程，或者改用其他端口重新启动。"
    if listener_hint:
        detail = f"{detail} 当前监听者：{listener_hint}。"
    return RuntimeError(f"{base_message}{detail}")


def add_platform_subcommands(subparsers: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    list_use_cases_parser = subparsers.add_parser(
        "list-read-use-cases",
        help="列出 application.use_cases 包下所有只读用例（API/CLI 共用入口）",
    )
    list_use_cases_parser.add_argument(
        "--json", action="store_true", help="以 JSON 输出完整函数列表"
    )
    list_use_cases_parser.add_argument(
        "--health",
        action="store_true",
        help="跑一遍 use_case 健康检查（导入 + 签名校验），返回非零退出码表示异常",
    )

    init_db_parser = subparsers.add_parser("init-db", help="创建项目数据库并执行迁移")
    check_db_parser = subparsers.add_parser("check-db", help="检查 PostgreSQL 连通性、建库状态和迁移版本")
    check_db_parser.add_argument("--json", action="store_true", help="以 JSON 输出完整诊断结果")
    check_runtime_parser = subparsers.add_parser("check-runtime", help="检查平台运行态、Yahoo 配置和后台心跳")
    check_runtime_parser.add_argument("--json", action="store_true", help="以 JSON 输出完整运行态结果")
    rebuild_coverage_parser = subparsers.add_parser("rebuild-coverage", help="从事实 K 线全量重建行情覆盖摘要")
    rebuild_coverage_parser.add_argument("--json", action="store_true", help="以 JSON 输出重建统计")

    indicators_backfill_parser = subparsers.add_parser("indicators-backfill", help="全量回填指定合约周期的技术指标")
    indicators_backfill_parser.add_argument("--symbol", required=True, help="统一标的代码，例如 510300.SS、SPY")
    indicators_backfill_parser.add_argument("--interval", default="1d", help="K 线周期，例如 1d、15m、1m")
    indicators_backfill_parser.add_argument("--indicator", action="append", default=None, help="指定指标 key；可重复传入，不传则回填默认集合")
    indicators_backfill_parser.add_argument("--provider", choices=list(SYNC_PROVIDERS), default="yahoo", help="数据渠道，当前仅支持 yahoo")
    indicators_backfill_parser.add_argument("--adjustment-kind", choices=["raw"], default="raw", help="行情复权口径，当前仅支持 raw")
    indicators_backfill_parser.add_argument("--json", action="store_true", help="以 JSON 输出回填结果")

    indicators_check_parser = subparsers.add_parser("indicators-check", help="检查指定合约周期的技术指标覆盖情况")
    indicators_check_parser.add_argument("--symbol", required=True, help="统一标的代码，例如 510300.SS、SPY")
    indicators_check_parser.add_argument("--interval", default="1d", help="K 线周期，例如 1d、15m、1m")
    indicators_check_parser.add_argument("--indicator", action="append", default=None, help="指定指标 key；可重复传入，不传则检查默认集合")
    indicators_check_parser.add_argument("--provider", choices=list(SYNC_PROVIDERS), default="yahoo", help="数据渠道，当前仅支持 yahoo")
    indicators_check_parser.add_argument("--adjustment-kind", choices=["raw"], default="raw", help="行情复权口径，当前仅支持 raw")
    indicators_check_parser.add_argument("--json", action="store_true", help="以 JSON 输出检查结果")

    macro_sync_parser = subparsers.add_parser("macro-sync", help="同步宏观数据序列，可按单条或全部序列执行")
    macro_sync_parser.add_argument("--series", action="append", default=None, help="宏观序列 key/code；可重复传入，不传则同步全部内置序列")
    macro_sync_parser.add_argument("--json", action="store_true", help="以 JSON 输出同步结果")

    macro_check_parser = subparsers.add_parser("macro-check", help="检查宏观数据序列覆盖质量")
    macro_check_parser.add_argument("--json", action="store_true", help="以 JSON 输出检查结果")

    market_universe_refresh_parser = subparsers.add_parser(
        "market-universe-refresh",
        help="按市场刷新合约码表（CN 使用东方财富普通 A 股清单，其他市场使用 Yahoo screener）",
    )
    market_universe_refresh_parser.add_argument(
        "--market",
        choices=("US", "HK", "CN", "JP", "all"),
        default="all",
        help="市场代码；all 表示 US/HK/CN/JP 串行",
    )
    market_universe_refresh_parser.add_argument(
        "--max-symbols",
        type=int,
        default=None,
        help="单市场硬截断（默认不限制，拉取全部）",
    )
    market_universe_refresh_parser.add_argument(
        "--force",
        action="store_true",
        help="兼容旧参数保留；当前无论是否传入，都会真实拉取对应市场合约代码",
    )
    market_universe_refresh_parser.add_argument(
        "--json", action="store_true", help="以 JSON 输出刷新结果"
    )

    cleanup_parser = subparsers.add_parser(
        "platform-cleanup-jobs",
        help="清理 >N 天的终态回测 / 导入任务与导出文件（与 /api/platform/jobs/cleanup 同源）",
    )
    cleanup_parser.add_argument(
        "--older-than-days",
        type=int,
        default=90,
        help="保留窗口（天），默认 90；范围 [1, 365]",
    )
    cleanup_parser.add_argument("--json", action="store_true", help="以 JSON 输出清理结果")

    sync_parser = subparsers.add_parser("sync-now", help="立即同步指定渠道行情到数据库")
    sync_parser.add_argument(
        "--provider",
        choices=list(SYNC_PROVIDERS),
        default="yahoo",
        help="数据渠道：当前仅支持 yahoo；如需多周期链路请使用 --mode pipeline",
    )
    sync_parser.add_argument(
        "--mode",
        choices=list(SYNC_MODES),
        default="single",
        help="同步模式：single 按选定周期单次拉取；pipeline 按运行时配置串行多个周期入队",
    )
    sync_parser.add_argument("--symbol", default=None, help="指定单个标的；Yahoo 使用 1810.HK 或 SPY")
    sync_parser.add_argument("--symbol-set", default=None, help="数据库标的池 key，例如 nasdaq_100")
    sync_parser.add_argument(
        "--interval",
        default="1d",
        help="行情周期，例如 1d、15m、1m；--mode pipeline 时固定使用 all，实际周期由运行时配置文件决定",
    )
    sync_parser.add_argument("--proxy", default=None, help="Yahoo 代理地址；不传时使用项目环境变量、标准代理变量或本机默认代理")
    sync_parser.add_argument("--period", default=None, help="分钟线下载窗口，例如 7d、60d")
    sync_parser.add_argument(
        "--batch-rounds",
        type=int,
        default=1,
        help="连续执行多少轮批量导入；当前仅保留兼容参数，非 1 会报错",
    )
    sync_parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="限制导入范围；mode=single 或 mode=pipeline 时限制 symbol_set 或已知标的数量",
    )

    serve_parser = subparsers.add_parser("serve", help="启动统一后端（API、Work 与定时任务）")
    serve_parser.add_argument("--host", default=None, help="监听地址")
    serve_parser.add_argument("--port", type=int, default=None, help="监听端口")
    serve_parser.add_argument("--replace-existing", action="store_true", help="确认旧统一后端占用端口时先结束旧进程")
    serve_parser.add_argument("--max-processes", type=int, default=8, choices=range(1, 9), help="常驻 Work 子进程硬上限，范围 1-8")
    serve_parser.add_argument("--poll-interval", type=float, default=5.0, help="后台任务轮询间隔秒数")
    serve_parser.add_argument("--proxy", default=None, help="Yahoo 代理地址；不传时读取环境配置")


def handle_init_db(_: argparse.Namespace) -> int:
    bootstrap_database = _import_platform_module(
        "strategy_studio.application.use_cases.database_diagnostics",
        "init-db",
    ).bootstrap_database
    database_name = _run_interactive_operation(
        "初始化数据库",
        bootstrap_database,
        lambda value: [f"数据库初始化完成：{value}"],
    )
    return 0


def handle_list_read_use_cases(args: argparse.Namespace) -> int:
    """打印当前 application.use_cases 包内已注册的只读用例。

    该命令既作为 CLI 自检（验证 use_case 模块都能正常导入），也给运维人员
    一份"API 端点等价用例"的清单。``--health`` 同时跑一遍健康检查。
    """

    use_cases_pkg = _import_platform_module(
        "strategy_studio.application.use_cases", "list-read-use-cases"
    )
    if getattr(args, "health", False):
        health = use_cases_pkg.health_check()
        print_json(health)
        return 0 if str(health.get("status")) == "ok" else 1

    rows = use_cases_pkg.list_read_use_case_functions()
    if wants_json(args):
        print_json([{"module": m, "function": f} for m, f in rows])
        return 0
    print(f"application.use_cases 只读用例（{len(rows)} 个）：")
    last_module = None
    for module_name, function_name in rows:
        if module_name != last_module:
            print(f"- {module_name}")
            last_module = module_name
        print(f"    .{function_name}")
    return 0


def handle_check_db(args: argparse.Namespace) -> int:
    check_database = _import_platform_module(
        "strategy_studio.application.use_cases.database_diagnostics", "check-db"
    ).check_database
    payload = check_database()
    if wants_json(args):
        print_json(payload)
    else:
        for line in format_database_diagnostics_lines(payload):
            print(line)
    return database_diagnostics_exit_code(payload)


def handle_check_runtime(args: argparse.Namespace) -> int:
    platform_ops_module = _import_platform_module(
        "strategy_studio.application.use_cases.platform_ops", "check-runtime"
    )
    payload = platform_ops_module.get_platform_status()
    if wants_json(args):
        print_json(payload)
        return runtime_exit_code(payload)

    for line in format_platform_runtime_status_lines(
        payload,
        running_services=running_heartbeat_services(payload),
    ):
        print(line)

    return runtime_exit_code(payload)


def handle_rebuild_coverage(args: argparse.Namespace) -> int:
    rebuild_market_data_coverage = _import_platform_module(
        "strategy_studio.application.use_cases.market_data", "rebuild-coverage"
    ).rebuild_market_data_coverage
    if wants_json(args):
        result = rebuild_market_data_coverage()
        print_json(result)
    else:
        _run_interactive_operation("重建行情覆盖摘要", rebuild_market_data_coverage, format_rebuild_coverage_lines)
    return 0


def handle_indicators_backfill(args: argparse.Namespace) -> int:
    backfill_indicators = _import_platform_module(
        "strategy_studio.application.use_cases.indicators",
        "indicators-backfill",
    ).backfill_indicators
    operation = lambda: backfill_indicators(
        symbol=args.symbol,
        interval=args.interval,
        indicator_keys=args.indicator,
        provider_key=args.provider,
        adjustment_kind=args.adjustment_kind,
    )
    if getattr(args, "json", False):
        result = operation()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        result = _run_interactive_operation(
            "回填技术指标",
            operation,
            lambda value: format_indicators_backfill_lines(value, symbol=args.symbol, interval=args.interval),
        )
    return 0 if str(result.get("status")) == "succeeded" else 1


def handle_indicators_check(args: argparse.Namespace) -> int:
    check_indicators = _import_platform_module(
        "strategy_studio.application.use_cases.indicators",
        "indicators-check",
    ).check_indicators
    operation = lambda: check_indicators(
        symbol=args.symbol,
        interval=args.interval,
        indicator_keys=args.indicator,
        provider_key=args.provider,
        adjustment_kind=args.adjustment_kind,
    )
    if getattr(args, "json", False):
        result = operation()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        result = _run_interactive_operation("检查技术指标", operation, format_indicators_check_lines)
    return 0 if str(result.get("status")) == "ok" else 1


def handle_macro_sync(args: argparse.Namespace) -> int:
    sync_macro_series = _import_platform_module(
        "strategy_studio.application.use_cases.macro_data", "macro-sync"
    ).sync_macro_series
    operation = lambda: sync_macro_series(series_keys=args.series)
    if getattr(args, "json", False):
        result = operation()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        result = _run_interactive_operation("同步宏观数据", operation, format_macro_sync_lines)
    return 0 if str(result.get("status")) == "succeeded" else 1


def handle_macro_check(args: argparse.Namespace) -> int:
    check_macro_series = _import_platform_module(
        "strategy_studio.application.use_cases.macro_data", "macro-check"
    ).check_macro_series
    operation = check_macro_series
    if getattr(args, "json", False):
        result = operation()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        result = _run_interactive_operation("检查宏观数据", operation, format_macro_check_lines)
    return 0 if str(result.get("status")) == "ok" else 1


def handle_market_universe_refresh(args: argparse.Namespace) -> int:
    """按市场刷新合约代码表；与 /api/market-data/market-universe/refresh 同源。"""

    market_universe_module = _import_platform_module(
        "strategy_studio.application.use_cases.market_data", "market-universe-refresh"
    )
    refresh_single = market_universe_module.refresh_market_universe
    refresh_all = market_universe_module.refresh_all_market_universes
    as_json = bool(getattr(args, "json", False))
    force = bool(getattr(args, "force", False))
    if args.market == "all":
        operation = (
            lambda: refresh_all(max_symbols=args.max_symbols, force=force)
            if args.max_symbols
            else refresh_all(force=force)
        )
        if as_json:
            results = operation()
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            results = _run_interactive_operation(
                "刷新全部市场合约码表",
                operation,
                lambda value: format_market_universe_refresh_all_lines(value, force=force),
            )
        return market_universe_refresh_exit_code(results)

    kwargs = {"market": args.market, "force": force}
    if args.max_symbols:
        kwargs["max_symbols"] = args.max_symbols
    operation = lambda: refresh_single(**kwargs)
    if as_json:
        result = operation()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _run_interactive_operation(
            f"刷新 {args.market} 市场合约码表",
            operation,
            lambda value: format_market_universe_refresh_lines(value, market=args.market),
        )
    return 0


def handle_platform_cleanup_jobs(args: argparse.Namespace) -> int:
    """调用 ``/api/platform/jobs/cleanup`` 同源的服务函数，方便离线运维。"""

    cleanup_aged_platform_jobs = _import_platform_module(
        "strategy_studio.application.use_cases.platform_ops",
        "platform-cleanup-jobs",
    ).cleanup_aged_platform_jobs
    operation = lambda: cleanup_aged_platform_jobs(older_than_days=args.older_than_days)
    if getattr(args, "json", False):
        result = operation()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _run_interactive_operation("清理历史平台任务", operation, format_platform_cleanup_lines)
    return 0


def handle_sync_now(args: argparse.Namespace) -> int:
    sync_market_data = _import_platform_module(
        "strategy_studio.application.use_cases.market_data",
        "sync-now",
    ).sync_market_data
    operation = lambda: sync_market_data(
        symbol=args.symbol,
        symbol_set=getattr(args, "symbol_set", None),
        interval=args.interval,
        proxy=args.proxy,
        period=args.period,
        provider=args.provider,
        mode=getattr(args, "mode", "single"),
        vipdoc_path=getattr(args, "vipdoc", None),
        force=getattr(args, "force", False),
        limit=getattr(args, "limit", None),
        batch_rounds=getattr(args, "batch_rounds", 1),
    )
    result = _run_interactive_operation(
        "同步行情数据",
        operation,
        lambda value: [format_sync_result_lines(value)],
    )
    return sync_result_exit_code(result)


def handle_serve(args: argparse.Namespace) -> int:
    """启动唯一后端父进程。"""

    load_platform_settings = _import_platform_module("strategy_studio.persistence.settings", "serve").load_platform_settings
    create_app = _import_platform_module("strategy_studio.api.app", "serve").create_app
    runtime_module = _import_platform_module("strategy_studio.runtime.platform", "serve")
    uvicorn = _import_platform_module("uvicorn", "serve")
    settings = load_platform_settings()
    host = args.host or settings.api_host
    port = args.port or settings.api_port
    if is_tcp_port_in_use(host, port):
        if getattr(args, "replace_existing", False) and _replace_existing_platform_api(host, port):
            print(f"已停止旧 API 进程，准备重新监听 {host}:{port}")
        else:
            raise _build_port_in_use_error(host, port)
    uvicorn.run(
        create_app(
            runtime_module.PlatformRuntime(
                runtime_module.RuntimeOptions(
                    max_processes=args.max_processes,
                    poll_interval_seconds=args.poll_interval,
                    proxy=args.proxy,
                )
            )
        ),
        host=host,
        port=port,
        log_level="info",
    )
    return 0
