"""CLI 共用的"presenter"层。

CLI 命令负责从 use_case 拿到原始 dict 之后，需要做一些纯函数式的
"视图加工"：例如把 heartbeats 列表折叠成 running 服务集合、判断退出
码、把 payload 序列化成 stdout 文本 / JSON。把这些 helper 集中放在本
模块，避免散落在 ``platform_commands.py`` 里反复重复。
"""

from __future__ import annotations

import argparse

from typing import Any


def running_heartbeat_services(payload: dict[str, Any]) -> set[str]:
    """从 platform status payload 中提取 ``status='running'`` 的 service_name 集合。

    - 名称统一 strip + lower，方便后续做"缺失服务"对比；
    - service_name 为空白的行直接丢弃；
    - 非 dict 行、非 list 字段都视为"没有心跳"。
    """

    running: set[str] = set()
    heartbeats = payload.get("heartbeats")
    if not isinstance(heartbeats, list):
        return running
    for row in heartbeats:
        if not isinstance(row, dict):
            continue
        if str(row.get("status") or "") != "running":
            continue
        service_name = str(row.get("service_name") or "").strip().lower()
        if service_name:
            running.add(service_name)
    return running


__all__ = [
    "running_heartbeat_services",
    "runtime_exit_code",
    "format_database_diagnostics_lines",
    "database_diagnostics_exit_code",
    "format_sync_result_lines",
    "sync_result_exit_code",
    "format_market_universe_refresh_lines",
    "format_market_universe_refresh_all_lines",
    "market_universe_refresh_exit_code",
    "format_database_backtest_run_lines",
    "format_database_backtest_batch_row_lines",
    "format_market_backtest_submission_lines",
    "validate_market_submission_inputs",
    "format_platform_runtime_status_lines",
    "format_macro_sync_lines",
    "format_macro_check_lines",
    "format_indicators_backfill_lines",
    "format_indicators_check_lines",
    "format_platform_cleanup_lines",
    "format_rebuild_coverage_lines",
    "format_task_summary_line",
    "format_symbol_pool_update_lines",
    "format_symbol_pool_sync_fixed_lines",
]


def validate_market_submission_inputs(args: argparse.Namespace) -> None:
    """校验 ``handle_market`` 的前置约束：``--market`` 与 ``--symbol-set`` 至少给一个。

    使用 :class:`argparse.Namespace` 而不是 dataclass，是为了与现有的
    argparse 流水线保持一致。该函数只读 ``.market`` 与 ``.symbol_set`` 两个字段。
    """

    if args.market or args.symbol_set:
        return None
    raise ValueError("必须指定 --market 或 --symbol-set 之一，二者至少给一个。")


def format_market_backtest_submission_lines(result: dict[str, Any]) -> list[str]:
    """把 :func:`submit_market_backtest` 的结果折叠为提交成功的 stdout 行。

    - ``experiment_id`` 缺失或为 falsy 时显示 ``-``；
    - ``runs`` 缺失或不是 list 时按 0 计算子任务数，避免 ``len(None)`` 报错。
    """

    runs = result.get("runs")
    run_count = len(runs) if isinstance(runs, list) else 0
    experiment_id = result.get("id") if result.get("id") is not None else "-"
    return [
        f"市场批量回测已提交: experiment_id={experiment_id} 子任务数={run_count}",
        "子任务已入队，Worker 将异步并行执行；请通过前端实验批次页或 API 跟踪进度。",
    ]


def format_database_backtest_run_lines(
    sync_result: dict[str, Any],
    job_payload: dict[str, Any],
) -> list[str]:
    """把 ``handle_run`` 中"同步数据库 + 单次回测"成果折叠为 stdout 行。

    - ``job_payload['status'] == 'succeeded'``：输出 sync summary + 回测完成行 + 提示；
    - 否则：输出 sync summary + 回测失败原因（error_message 为空时给中文占位）。
    - ``reports`` 缺失或为空时使用 ``report_ids=none``，避免 ``report_ids=`` 之类
      的迷惑输出。
    """

    job_id = job_payload.get("id")
    status = str(job_payload.get("status") or "")
    report_ids: list[int] = []
    for item in job_payload.get("reports") or []:
        if isinstance(item, dict) and "id" in item:
            report_ids.append(int(item["id"]))
    report_ids_text = ",".join(str(item) for item in report_ids) if report_ids else "none"

    lines: list[str] = [
        "数据库行情同步完成: "
        f"run_id={sync_result.get('run_id')} "
        f"inserted={sync_result.get('bars_inserted')} "
        f"updated={sync_result.get('bars_updated')}",
    ]
    if status != "succeeded":
        error_message = job_payload.get("error_message") or "未返回错误信息"
        lines.append(f"数据库回测失败: job_id={job_id} error={error_message}")
        return lines
    lines.append(f"数据库回测完成: job_id={job_id} report_ids={report_ids_text}")
    lines.append("结果已写入数据库；请通过前端结果库或 API 查看详细回测输出。")
    return lines


def format_database_backtest_batch_row_lines(row: dict[str, Any]) -> str:
    """把 ``handle_batch`` 单条结果字典序列化为一行中文记录。

    JobId / ReportIds / Error 为空时统一显示 ``-``，让运维在不展开文本时也能
    看出"该位置没有值"，而不是被空格误导。
    """

    fields = [
        ("strategy", row.get("Strategy", "-")),
        ("status", row.get("Status", "-")),
        ("job_id", row.get("JobId") or "-"),
        ("report_ids", row.get("ReportIds") or "-"),
        ("error", row.get("Error") or "-"),
    ]
    rendered = " ".join(f"{name}={value}" for name, value in fields)
    return f"- {row.get('Symbol', '-')} {rendered}"


def format_database_diagnostics_lines(payload: dict[str, Any]) -> list[str]:
    """把 database diagnostics payload 折叠成中文 stdout 行。

    与 handle_check_db 的文本格式 1:1 对齐：

    - 必出：status / url / configured_database / admin_database /
      database_exists；
    - 任一存在 alembic_revision / alembic_head 时打印迁移行；
    - table_count / table_preview / peer_databases / current_database 非
      空时打印；
    - error / admin_error 存在时打印。

    业务值用 ``payload.get(...)`` 取缺省，缺失则显示为空字符串或 None。
    """

    lines: list[str] = [
        f"数据库检查状态：{payload.get('status')}",
        f"目标连接：{payload.get('url')}",
        f"目标数据库：{payload.get('configured_database')}",
        f"管理员数据库：{payload.get('admin_database')}",
        f"数据库是否存在：{payload.get('database_exists')}",
    ]
    current_database = payload.get("current_database")
    if current_database:
        lines.append(f"当前连接数据库：{current_database}")
    alembic_revision = payload.get("alembic_revision")
    alembic_head = payload.get("alembic_head")
    if alembic_revision or alembic_head:
        lines.append(
            "迁移状态："
            f"{payload.get('migration_state', 'unknown')} "
            f"(current={alembic_revision or '-'}, head={alembic_head or '-'})"
        )
    table_count = payload.get("table_count")
    if table_count is not None:
        lines.append(f"公共表数量：{table_count}")
    table_preview = payload.get("table_preview")
    if table_preview:
        lines.append(f"表预览：{', '.join(str(item) for item in table_preview)}")
    peer_databases = payload.get("peer_databases")
    if peer_databases:
        lines.append(f"实例内数据库：{', '.join(str(item) for item in peer_databases)}")
    error = payload.get("error")
    if error:
        lines.append(f"错误：{error}")
    admin_error = payload.get("admin_error")
    if admin_error:
        lines.append(f"管理员连接错误：{admin_error}")
    return lines


def database_diagnostics_exit_code(payload: dict[str, Any]) -> int:
    """check-db 命令退出码：status=ok、database_exists=True、migration_state=head 才返回 0。"""

    status = str(payload.get("status", "failed"))
    migration_state = str(payload.get("migration_state", "unknown"))
    database_exists = payload.get("database_exists")
    return 0 if status == "ok" and database_exists is True and migration_state == "head" else 1


def format_sync_result_lines(payload: dict[str, Any]) -> str:
    """把 sync-now payload 拼成单行 stdout。

    拼装规则与 ``handle_sync_now`` 一致：

    - 必出 provider / mode / symbols_count / status / inserted / updated；
    - 有 ``run_id`` 时插入到 ``provider`` 之后；
    - 有 ``ingestion_job_id`` 时追加；
    - 有 ``ingestion_job_ids`` 时追加；``child_ingestion_job_ids`` 仅在
      ``ingestion_job_ids`` 缺失时追加；
    - ``symbol_set`` 非空时追加；
    - ``error_message`` 非空时追加。
    """

    parts: list[str] = [
        "同步结果：",
        f"provider={payload.get('provider', '')}",
        f"mode={payload.get('mode', '')}",
    ]
    if "run_id" in payload:
        parts.append(f"run_id={payload['run_id']}")
    parts.extend(
        [
            f"symbols={payload.get('symbols_count', 0)}",
            f"status={payload.get('status', 'unknown')}",
            f"inserted={payload.get('bars_inserted', 0)}",
            f"updated={payload.get('bars_updated', 0)}",
        ]
    )
    ingestion_job_id = payload.get("ingestion_job_id")
    if ingestion_job_id is not None:
        parts.append(f"ingestion_job_id={ingestion_job_id}")
    ingestion_job_ids = payload.get("ingestion_job_ids")
    if ingestion_job_ids:
        parts.append(
            f"ingestion_job_ids={','.join(str(item) for item in ingestion_job_ids)}"
        )
    elif payload.get("child_ingestion_job_ids"):
        parts.append(
            f"child_ingestion_job_ids={','.join(str(item) for item in payload['child_ingestion_job_ids'])}"
        )
    symbol_set = payload.get("symbol_set")
    if symbol_set:
        parts.append(f"symbol_set={symbol_set}")
    error_message = payload.get("error_message")
    if error_message:
        parts.append(f"error={error_message}")
    return " ".join(parts)


def sync_result_exit_code(payload: dict[str, Any]) -> int:
    """sync-now 退出码：status ∈ {succeeded, completed} 返回 0，否则 1。"""

    return 0 if str(payload.get("status", "")) in {"succeeded", "completed"} else 1


def format_market_universe_refresh_lines(
    payload: dict[str, Any],
    *,
    market: str,
) -> list[str]:
    """把单市场合约代码刷新的 result 折叠成中文 stdout 行。

    - failed → 错误行；
    - skipped=True → 跳过行；
    - 其它 → 成功行（含 fetched / inserted / duration_ms）+ exchanges 列表。
    """

    if str(payload.get("status")) == "failed":
        return [f"- {payload['market_code']}: failed err={payload.get('error', '-')}"]

    if payload.get("skipped"):
        freshness = payload.get("freshness") or {}
        return [
            f"- {payload['market_code']}: skipped（缓存未过期，"
            f"count={freshness.get('count', 0)}）"
        ]

    lines: list[str] = [
        "市场合约代码拉取完成："
        f"market={payload['market_code']} fetched={payload['fetched']} "
        f"inserted={payload['inserted']} propagated={payload.get('propagated', 0)} "
        f"duration_ms={payload['duration_ms']}"
    ]
    for row in payload.get("exchanges", []) or []:
        lines.append(f"- {row['exchange']}: {row['count']}")
    return lines


def format_market_universe_refresh_all_lines(
    results: list[dict[str, Any]],
    *,
    force: bool = False,
) -> list[str]:
    """把 ``market == 'all'`` 时串行刷新多个市场的结果折叠成多行 stdout。"""

    lines: list[str] = [f"市场合约代码拉取完成：共 {len(results)} 个市场（force={force}）"]
    for row in results:
        if str(row.get("status")) == "failed":
            lines.append(f"- {row['market_code']}: failed err={row.get('error', '-')}")
        elif row.get("skipped"):
            freshness = row.get("freshness") or {}
            lines.append(
                f"- {row['market_code']}: skipped（缓存未过期，"
                f"count={freshness.get('count', 0)}）"
            )
        else:
            lines.append(
                f"- {row['market_code']}: fetched={row['fetched']} "
                f"inserted={row['inserted']} duration_ms={row['duration_ms']}"
            )
    return lines


def market_universe_refresh_exit_code(results: list[dict[str, Any]]) -> int:
    """market-universe-refresh --market=all 退出码：任一市场 failed → 1，否则 0。"""

    return 0 if all(str(row.get("status")) != "failed" for row in results) else 1


def runtime_exit_code(
    payload: dict[str, Any],
    *,
    required_services: set[str] | frozenset[str] = frozenset({"worker"}),
) -> int:
    """把 platform status payload 折叠成 CLI 退出码。

    判定口径：

    - ``database.status == 'ok'``；
    - ``market_data_runtime`` 下每个子 dict 的 ``status == 'ok'``；
    - ``heartbeats`` 里至少要包含 ``required_services``（默认 ``worker``）
      且处于 running。

    全部满足返回 ``0``，否则 ``1``。便于 CLI / API / 监控脚本共用。
    """

    database = payload.get("database")
    database_ok = isinstance(database, dict) and str(database.get("status") or "") == "ok"

    market_data_runtime = payload.get("market_data_runtime")
    runtime_ok = True
    if isinstance(market_data_runtime, dict):
        runtime_ok = all(
            str(item.get("status") or "") == "ok"
            for item in market_data_runtime.values()
            if isinstance(item, dict)
        )

    running = running_heartbeat_services(payload)
    heartbeats_ok = set(required_services).issubset(running)
    return 0 if database_ok and runtime_ok and heartbeats_ok else 1

def format_platform_runtime_status_lines(
    payload: dict[str, Any],
    *,
    running_services: set[str] | frozenset[str],
) -> list[str]:
    """把 handle_check_runtime 内的 60+ 行 inline print 收敛到 presenter。

    - payload 字段缺失统一兜底（'unknown' / '-' / 0），保证字段缺位时不崩；
    - running_services 已由调用方用 :func:`running_heartbeat_services` 算好，
      presenter 不重复心跳解析，保持纯函数；
    - 当 heartbeats 列表为空时打印 "当前没有可见心跳记录。"，并按
      running_services 提示缺失后台服务（默认 worker）。
    """

    api = payload.get("api") if isinstance(payload.get("api"), dict) else {}
    frontend = payload.get("frontend") if isinstance(payload.get("frontend"), dict) else {}
    database = payload.get("database") if isinstance(payload.get("database"), dict) else {}
    queue = payload.get("queue") if isinstance(payload.get("queue"), dict) else {}
    market_data_runtime = payload.get("market_data_runtime") if isinstance(payload.get("market_data_runtime"), dict) else {}

    lines: list[str] = ["平台运行态检查："]
    lines.append(f"API：{api.get('status', 'unknown')} {api.get('base_url', '')}".strip())
    lines.append(f"Frontend：{frontend.get('status', 'unknown')} {frontend.get('base_url', '')}".strip())
    lines.append(
        "数据库："
        f"{database.get('status', 'unknown')} "
        f"db={database.get('configured_database', '-')}"
        f" migration={database.get('migration_state', 'unknown')}"
    )
    if database.get("url"):
        lines.append(f"数据库连接：{database.get('url')}")

    lines.append("后台心跳：")
    heartbeats = payload.get("heartbeats")
    if isinstance(heartbeats, list) and heartbeats:
        for row in heartbeats:
            if not isinstance(row, dict):
                continue
            lines.append(
                "- "
                f"{row.get('service_name', '-')}: status={row.get('status', '-')}"
                f" age={row.get('age_seconds', '-')}s"
                f" pid={row.get('pid', '-')}"
                f" last_seen={row.get('last_seen_at', '-')}"
            )
    else:
        lines.append("- 当前没有可见心跳记录。")
    missing_services = [service for service in ("worker",) if service not in running_services]
    if missing_services:
        lines.append(f"缺失后台服务：{', '.join(missing_services)}")

    lines.append("任务队列：")
    lines.append(
        f"queued={queue.get('queued', 0)} running={queue.get('running', 0)} "
        f"cancel_requested={queue.get('cancel_requested', 0)} cancelled={queue.get('cancelled', 0)} "
        f"succeeded={queue.get('succeeded', 0)} failed={queue.get('failed', 0)}"
    )

    lines.append("行情运行态：")
    yahoo = market_data_runtime.get("yahoo") if isinstance(market_data_runtime.get("yahoo"), dict) else {}
    lines.append(
        "Yahoo："
        f"{yahoo.get('status', 'unknown')} "
        f"default_symbol_set={yahoo.get('default_symbol_set', '-')}"
        f" proxy_configured={yahoo.get('proxy_configured', False)}"
        f" proxy_source={yahoo.get('proxy_source', 'none')}"
    )
    if yahoo.get("system_proxy_candidate"):
        lines.append(
            "Yahoo 代理候选："
            f"{yahoo.get('system_proxy_candidate')} "
            f"source={yahoo.get('system_proxy_source', 'none')} "
            f"enabled={yahoo.get('system_proxy_enabled', False)}"
        )
    if yahoo.get("warning_message"):
        lines.append(f"Yahoo 提示：{yahoo.get('warning_message')}")

    return lines

def format_macro_sync_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`sync_macro_series` payload 折叠为 stdout 行。

    - 单行汇总 status / series_count / failed_count；
    - results 列表逐行 - series_code: status=... points=... inserted=... updated=...；
    - 字段缺失统一走 payload.get(...) 缺省，避免 KeyError。
    """

    summary = (
        "宏观数据同步完成："
        f"status={payload.get('status')} series={payload.get('series_count')} "
        f"failed={payload.get('failed_count')}"
    )
    lines: list[str] = [summary]
    results = payload.get('results')
    if isinstance(results, list):
        for row in results:
            if not isinstance(row, dict):
                continue
            lines.append(
                "- "
                f"{row.get('series_code')}: status={row.get('status')} "
                f"points={row.get('points_count')} "
                f"inserted={row.get('rows_inserted')} "
                f"updated={row.get('rows_updated')}"
            )
    return lines

def format_macro_check_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`check_macro_series` payload 折叠为 stdout 行。

    - 单行汇总 status / series_count / missing_count / stale_count；
    - series 列表逐行 - series_code: points=... last_data=... source=...；
    - 字段缺失走 payload.get(...) 缺省，避免 KeyError。
    """

    summary = (
        "宏观数据覆盖检查："
        f"status={payload.get('status')} series={payload.get('series_count')} "
        f"missing={payload.get('missing_count')} stale={payload.get('stale_count')}"
    )
    lines: list[str] = [summary]
    series = payload.get('series')
    if isinstance(series, list):
        for row in series:
            if not isinstance(row, dict):
                continue
            series_code = row.get('series_code') or '-'
            lines.append(
                "- "
                f"{series_code}: points={row.get('point_count')} "
                f"last_data={series_code} source={row.get('source_key')}"
            )
    return lines

def format_indicators_backfill_lines(
    payload: dict[str, Any],
    *,
    symbol: str,
    interval: str,
) -> list[str]:
    """把 :func:`backfill_indicators` payload 折叠为 stdout 单行汇总。

    - symbol 强制大写，便于与下游 CLI / 日志口径一致；
    - series_id / indicator_count / rows_upserted / status
      字段缺失时走 payload.get(...) 缺省。
    """

    return [
        "指标回填完成："
        f"symbol={symbol.upper()} interval={interval} "
        f"series_id={payload.get('series_id')} "
        f"indicators={payload.get('indicator_count')} "
        f"rows_upserted={payload.get('rows_upserted')} "
        f"status={payload.get('status')}"
    ]

def format_indicators_check_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`check_indicators` payload 折叠为 stdout 行。

    - 单行汇总 symbol / interval / bars / status / missing / stale；
    - indicators 列表逐行 - indicator_key: points=... last_bar=... version=...；
    - last_bar_time 缺位时显示 -，避免 None 污染日志。
    """

    summary = (
        "指标覆盖检查："
        f"symbol={payload.get('symbol')} interval={payload.get('interval')} "
        f"bars={payload.get('bar_count')} status={payload.get('status')} "
        f"missing={payload.get('missing_count')} stale={payload.get('stale_count')}"
    )
    lines: list[str] = [summary]
    rows = payload.get('indicators')
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            last_bar = row.get('last_bar_time') or '-'
            lines.append(
                "- "
                f"{row.get('indicator_key')}: points={row.get('point_count')} "
                f"last_bar={last_bar} "
                f"version={row.get('formula_version')}"
            )
    return lines

def format_platform_cleanup_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`cleanup_aged_platform_jobs` payload 折叠为 stdout 单行汇总。

    - 必出 window / backtest / ingestion / exports / files；
    - deleted_files 缺位时按空 list 计算长度 0，避免 len(None)。
    """

    deleted_files = payload.get('deleted_files') or []
    return [
        "平台清理结果："
        f"window={payload.get('older_than_days')}d "
        f"backtest={payload.get('deleted_backtest_jobs')} "
        f"ingestion={payload.get('deleted_ingestion_jobs')} "
        f"exports={payload.get('deleted_export_records')} "
        f"files={len(deleted_files)}"
    ]

def format_rebuild_coverage_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`rebuild_market_data_coverage` payload 折叠为 stdout 单行汇总。"""

    return [
        "覆盖摘要重建完成："
        f"market_data_series={payload.get('market_data_series')} "
        f"total={payload.get('total')}"
    ]

def format_task_summary_line(task: object) -> str:
    """把 TaskConfig 子类折叠为单行中文/英文描述。

    - 各具体子类走 isinstance 分支；
    - 未匹配的具体子类走兜底字段，假设它至少有
      kind / name / symbol / interval / signal_key / years_total /
      window_years / step_years / export.format。
    """
    # 延迟导入 task_config 避免循环
    from strategy_studio.application.tasks.models import (
        InstrumentPipelineTaskConfig,
        MarketUniverseRefreshTaskConfig,
        MarketSignalPipelineTaskConfig,
        SymbolPoolUpdateTaskConfig,
        SymbolPoolSignalBacktestTaskConfig,
        SymbolPoolCsvImportTaskConfig,
    )

    if isinstance(task, InstrumentPipelineTaskConfig):
        return f"{task.kind} name={task.name} symbol={task.symbol}"
    if isinstance(task, MarketUniverseRefreshTaskConfig):
        return f"{task.kind} name={task.name} market={task.market} max_symbols={task.max_symbols or '-'}"
    if isinstance(task, SymbolPoolUpdateTaskConfig):
        return f"{task.kind} name={task.name} pool={task.pool}"
    if isinstance(task, SymbolPoolCsvImportTaskConfig):
        version = task.version_date or task.source_date
        version_text = f" version_date={version}" if version else ""
        return f"{task.kind} name={task.name} pool={task.pool_key}{version_text} csv={task.csv_path} strict={task.strict}"
    if isinstance(task, MarketSignalPipelineTaskConfig):
        scope_parts = []
        if task.symbol_pool:
            scope_parts.append(f"symbol_pool={task.symbol_pool}")
        if task.market:
            scope_parts.append(f"market={task.market}")
        scope = " ".join(scope_parts)
        return (
            f"{task.kind} name={task.name} {scope} interval={task.interval} "
            f"signal_keys={','.join(task.signal_keys)} max_symbols={task.max_symbols or '-'}"
        )
    if isinstance(task, SymbolPoolSignalBacktestTaskConfig):
        return (
            f"{task.kind} name={task.name} symbol_pool={task.symbol_pool} interval={task.interval} "
            f"signal_key={task.signal_key} window={task.window_years}y/{task.years_total}y step={task.step_years}y "
            f"export={task.export.format}"
        )
    window = ""
    years_total = getattr(task, 'years_total', None)
    window_years = getattr(task, 'window_years', None)
    step_years = getattr(task, 'step_years', None)
    if years_total and window_years and step_years:
        window = f" window={window_years}y/{years_total}y step={step_years}y"
    return (
        f"{task.kind} name={task.name} symbol={task.symbol} interval={task.interval} "
        f"signal_key={task.signal_key}{window} export={task.export.format}"
    )


def format_symbol_pool_update_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`update_symbol_pool` payload 折叠为单行中文汇总。"""

    return [
        "合约池更新完成: "
        f"pool={payload.get('pool_key')} "
        f"name={payload.get('pool_name')} "
        f"members={payload.get('inserted_member_count')} "
        f"source={payload.get('source_mode')} "
        f"date={payload.get('source_date')}"
    ]


def format_symbol_pool_sync_fixed_lines(payload: dict[str, Any]) -> list[str]:
    """把 :func:`ensure_fixed_symbol_pools` payload 折叠为 stdout 行列表。

    - 首行汇总 fixed / inserted / deleted_retired_* 等指标；
    - signals 段合计 = points + events + segments 三段相加；
    - 当 ``missing_fixed_pool_keys`` 非空时再追一行快照缺失提示。
    """

    deleted_retired_signals = (
        int(payload.get("deleted_retired_signal_points", 0) or 0)
        + int(payload.get("deleted_retired_signal_events", 0) or 0)
        + int(payload.get("deleted_retired_signal_segments", 0) or 0)
    )
    lines: list[str] = [
        "固定研究池同步完成: "
        f"fixed={payload.get('fixed_pool_count')} "
        f"inserted_pools={payload.get('inserted_pool_count')} "
        f"inserted_members={payload.get('inserted_member_count')} "
        f"deleted_retired_pools={payload.get('deleted_retired_pool_count', 0)} "
        f"deleted_retired_members={payload.get('deleted_retired_member_count', 0)} "
        f"deleted_retired_signals={deleted_retired_signals}"
    ]
    missing_keys = payload.get("missing_fixed_pool_keys") or []
    if missing_keys:
        lines.append(f"快照缺失固定池: {', '.join(str(item) for item in missing_keys)}")
    return lines


