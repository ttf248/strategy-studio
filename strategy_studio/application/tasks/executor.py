"""CLI 任务编排执行器。

CLI 主路径使用进程内直跑入口，不保留 ``task_runs`` / ``task_run_items``。
辅助模式仍复用 WorkPool 和队列记录，便于 Web/API 观察任务状态。
"""

from __future__ import annotations


from strategy_studio.application.tasks.job_status import (
    TERMINAL_STATUSES,
    _market_data_timing_lines,
    _read_job_status,
    _task_item_progress_description,
)

from strategy_studio.application.tasks.run_summary import (
    _aggregate_run_summary,
    _format_direct_task_failure_message,
    _is_direct_success_status,
    _print_run_summary,
)


from strategy_studio.application.tasks.cancellation import (
    _register_cancel_event,
    _trigger_cancel_for_run,
    _unregister_cancel_event,
)


import hashlib
import threading
import time
from dataclasses import asdict, dataclass
from uuid import uuid4

from loguru import logger
from sqlalchemy import select

from strategy_studio.application.use_cases.symbols import import_symbol_pool_csv, refresh_symbol_pool
from strategy_studio.application.tasks.models import (
    CliTaskPlan,
    InstrumentPipelineTaskConfig,
    MarketUniverseRefreshTaskConfig,
    MarketSignalPipelineTaskConfig,
    SignalBacktestTaskConfig,
    SymbolPoolUpdateTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
    SymbolPoolCsvImportTaskConfig,
    TaskConfig,
)
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.core.resource_monitor import RuntimeResourceMonitor
from strategy_studio.domains.market_data.derivatives import ensure_derivative_storage_ready
from strategy_studio.domains.market_data.runtime_config import load_market_data_runtime_config
from strategy_studio.domains.market_data.sync import (
    enqueue_market_data_sync,
    enqueue_market_universe_refresh,
)
from strategy_studio.domains.market_data.job_lifecycle import cancel_market_data_ingestion_job
from strategy_studio.persistence.models import BacktestJob, DataIngestionJob, TaskRunItem
from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.modules import ResolvedModuleGraph, get_active_module_graph
from strategy_studio.modules.manifest import CLI_TASK_MODULES
from strategy_studio.persistence.repositories.task_runs import (
    create_task_run,
    create_task_run_item,
    get_task_run,
    list_task_run_items,
    mark_task_run_item_submitted,
    mark_task_run_started,
    recalculate_task_run_status,
    update_task_run_item_progress,
)
from strategy_studio.persistence.session import managed_session
from strategy_studio.runtime.work_pool import WorkPool


def validate_plan_against_modules(plan: CliTaskPlan, module_graph: ResolvedModuleGraph) -> None:
    conflicts = []
    for index, task in enumerate(plan.tasks, start=1):
        required = CLI_TASK_MODULES[task.kind]
        missing = [module_id for module_id in required if not module_graph.is_enabled(module_id)]
        if missing:
            conflicts.append(f"任务 {index} ({task.kind}) 缺少模块：{', '.join(missing)}")
    if conflicts:
        raise ValueError("\n".join(conflicts))


class _CliDirectTaskFailure(RuntimeError):
    """CLI 直跑已完成但至少一个业务任务失败。"""


@dataclass(frozen=True, slots=True)
class TaskRunItemSnapshot:
    id: int
    item_order: int
    name: str
    kind: str


def execute_task_plan_with_work_pool(
    plan: CliTaskPlan,
    *,
    progress: TaskProgress,
    max_processes: int = 1,
    worker_poll_interval_seconds: float = 1.0,
    monitor_interval_seconds: float = 1.0,
) -> dict[str, object]:
    """按 YAML 顺序提交任务，并用 CLI 内置 WorkPool 执行当前 run 的队列任务。"""

    graph = get_active_module_graph()
    validate_plan_against_modules(plan, graph)
    run_id, run_key = _create_task_run_snapshot(plan)
    pool = WorkPool(
        max_processes=max_processes,
        poll_interval_seconds=worker_poll_interval_seconds,
        task_run_key=run_key,
        runtime_config=get_runtime_config(),
        module_graph=graph,
    )
    worker_thread = threading.Thread(
        target=pool.run,
        kwargs={"install_signal_handlers": False, "configure_logs": False},
        name=f"strategy-studio-cli-work-{run_key}",
        daemon=False,
    )
    worker_thread.start()
    logger.info("CLI WorkPool 已启动: run_key={} max_processes={}", run_key, max_processes)

    try:
        with managed_session() as session:
            run = get_task_run(session, run_id)
            if run is None:
                raise RuntimeError(f"CLI 任务运行记录不存在：run_id={run_id}")
            mark_task_run_started(session, run)
            session.commit()

        overall = progress.add_task("执行任务编排", total=float(len(plan.tasks)))
        progress.print(f"run_key={run_key}")
        for item in _load_ordered_items(run_id):
            progress.print(f"[{item.item_order}/{len(plan.tasks)}] {item.name}")
            task = plan.tasks[item.item_order - 1]
            _submit_task_item(
                item,
                task=task,
                run_key=run_key,
                progress=progress,
                max_workers=pool.max_processes,
            )
            _wait_task_item(
                item.id,
                task=task,
                run_key=run_key,
                progress=progress,
                monitor_interval_seconds=monitor_interval_seconds,
                max_workers=pool.max_processes,
            )
            progress.update(overall, advance=1)

        with managed_session() as session:
            run = get_task_run(session, run_id)
            if run is None:
                raise RuntimeError(f"CLI 任务运行记录不存在：run_id={run_id}")
            recalculate_task_run_status(session, run)
            run_summary = _aggregate_run_summary(list(run.items))
            run.summary_json = {**dict(run.summary_json or {}), "run_summary": run_summary}
            session.commit()
            status = run.status
            summary = dict(run.summary_json or {})
        progress.finish(overall, message=f"全部任务执行完成：run_key={run_key} status={status}")
        _print_run_summary(run_summary)
        if status != "succeeded":
            raise RuntimeError(f"CLI 任务编排失败：run_key={run_key} status={status}")
        return {"run_id": run_id, "run_key": run_key, "status": status, "summary": summary}
    except BaseException as exc:
        _cancel_active_jobs_for_run(run_key)
        _mark_task_run_aborted(run_id, cancelled=isinstance(exc, KeyboardInterrupt), message=str(exc) or exc.__class__.__name__)
        raise
    finally:
        pool.request_stop()
        worker_thread.join(timeout=30)
        if worker_thread.is_alive():
            logger.warning("CLI WorkPool 未在关闭窗口内退出: run_key={}", run_key)


def execute_task_plan_direct(
    plan: CliTaskPlan,
    *,
    progress: TaskProgress,
    max_processes: int = 1,
    compute_workers: int = 1,
    skip_download_stage: bool = False,
    force_derivative_recalculation: bool = False,
    force_read_model_rebuild: bool = False,
    progress_interval_seconds: int = 15,
    derivative_memory_limit_mb: int | None = None,
    derivative_batch_symbols: int | None = None,
    worker_poll_interval_seconds: float = 1.0,
    monitor_interval_seconds: float = 1.0,
) -> dict[str, object]:
    """CLI 直跑执行器：不保留 task_runs / 回测任务 / 回测报告库记录。

    行情和标的资料更新现阶段仍复用 ingestion 执行内核，并在每个 CLI
    数据任务完成后清理临时 ``data_ingestion_jobs`` 记录；回测直接在 CLI
    进程内运行，只输出静态 HTML。业务数据表（K 线、指标、信号、基础资料、
    财务数据）仍正常写入。
    """

    run_key = f"cli-{int(time.time())}-{uuid4().hex}"
    overall = progress.add_task("执行 CLI 直跑任务", total=float(len(plan.tasks)))
    progress.print(f"execution_id={run_key}")
    results: list[dict[str, object]] = []
    started_at = time.monotonic()
    cancel_event = _register_cancel_event(run_key)
    resource_monitor = RuntimeResourceMonitor(interval_seconds=1.0).start()
    monitor_stopped = False
    try:
        for index, task in enumerate(plan.tasks, start=1):
            progress.print(f"[{index}/{len(plan.tasks)}] {task.name}")
            task_started_at = time.monotonic()
            result = _execute_direct_task(
                task,
                run_key=run_key,
                progress=progress,
                max_workers=max_processes,
                compute_workers=compute_workers,
                skip_download_stage=skip_download_stage,
                force_derivative_recalculation=force_derivative_recalculation,
                force_read_model_rebuild=force_read_model_rebuild,
                progress_interval_seconds=progress_interval_seconds,
                derivative_memory_limit_mb=derivative_memory_limit_mb,
                derivative_batch_symbols=derivative_batch_symbols,
                resource_monitor=resource_monitor,
                cancel_event=cancel_event,
                monitor_interval_seconds=monitor_interval_seconds,
            )
            elapsed = round(time.monotonic() - task_started_at, 3)
            results.append(
                {
                    "name": task.name,
                    "kind": task.kind,
                    "status": result.get("status") or "succeeded",
                    "elapsed_seconds": elapsed,
                    **result,
                }
            )
            progress.update(overall, advance=1)

        status = "succeeded" if all(_is_direct_success_status(item.get("status")) for item in results) else "failed"
        export_paths = [
            str(path)
            for item in results
            for path in (
                list(item.get("export_paths") or [])
                if isinstance(item.get("export_paths"), list)
                else ([item.get("export_path")] if item.get("export_path") else [])
            )
            if path
        ]
        resource_usage = resource_monitor.stop()
        monitor_stopped = True
        summary = {
            "run_summary": {
                "execution_id": run_key,
                "total_items": len(results),
                "completed_items": sum(1 for item in results if _is_direct_success_status(item.get("status"))),
                "failed_items": sum(1 for item in results if not _is_direct_success_status(item.get("status"))),
                "elapsed_seconds": round(time.monotonic() - started_at, 3),
                "items": results,
                "export_paths": export_paths,
                "resource_usage": resource_usage,
            }
        }
        progress.finish(overall, message=f"全部 CLI 直跑任务完成：execution_id={run_key} status={status}")
        if status != "succeeded":
            raise _CliDirectTaskFailure(_format_direct_task_failure_message(run_key, results))
        return {"run_id": None, "run_key": run_key, "status": status, "summary": summary}
    except _CliDirectTaskFailure:
        raise
    except BaseException:
        progress.print(f"execution_id={run_key}: 检测到中断或异常，开始取消活动任务。")
        _cancel_active_jobs_for_run(run_key)
        raise
    finally:
        if not monitor_stopped:
            resource_monitor.stop()
        _unregister_cancel_event(run_key)


def _execute_direct_task(
    task: TaskConfig,
    *,
    run_key: str,
    progress: TaskProgress,
    max_workers: int,
    compute_workers: int,
    skip_download_stage: bool,
    force_derivative_recalculation: bool,
    force_read_model_rebuild: bool,
    progress_interval_seconds: int,
    derivative_memory_limit_mb: int | None,
    derivative_batch_symbols: int | None,
    resource_monitor: RuntimeResourceMonitor,
    cancel_event: threading.Event | None,
    monitor_interval_seconds: float,
) -> dict[str, object]:
    if isinstance(task, InstrumentPipelineTaskConfig):
        from strategy_studio.application.tasks.market_download import _execute_direct_market_data_task

        return _execute_direct_market_data_task(
            task.name,
            enqueue_market_data_sync(
                symbol=task.symbol,
                symbol_set=None,
                market=None,
                interval="all",
                proxy=task.proxy,
                period=None,
                provider="yahoo",
                mode="pipeline",
                force=task.force,
                requested_via="cli-direct",
                requested_by="cli",
                task_run_key=run_key,
                task_run_item_id=0,
            ),
            progress=progress,
            max_workers=max_workers,
            run_key=run_key,
            cancel_event=cancel_event,
        )

    if isinstance(task, MarketUniverseRefreshTaskConfig):
        from strategy_studio.application.tasks.market_download import _execute_direct_market_data_task

        return _execute_direct_market_data_task(
            task.name,
            enqueue_market_universe_refresh(
                market=task.market,
                max_symbols=task.max_symbols,
                requested_via="cli-direct",
                requested_by="cli",
                task_run_key=run_key,
                task_run_item_id=0,
            ),
            progress=progress,
            max_workers=max_workers,
            run_key=run_key,
            cancel_event=cancel_event,
        )

    if isinstance(task, SymbolPoolUpdateTaskConfig):
        from strategy_studio.domains.symbols.pool_updaters import SUPPORTED_POOL_UPDATE_KEYS

        pool_keys = SUPPORTED_POOL_UPDATE_KEYS if task.pool == "all" else (task.pool,)
        results: list[dict[str, object]] = []
        for pool_key in pool_keys:
            result = refresh_symbol_pool(pool_key)
            results.append(result)
            progress.print(
                f"{task.name}: 已更新 {pool_key} 版本 {result.get('version_date') or result.get('source_date') or '-'}，"
                f"成员 {result.get('inserted_member_count', 0)} 个"
            )
        return {"status": "succeeded", "pool": task.pool, "results": results}

    if isinstance(task, SymbolPoolCsvImportTaskConfig):
        result = import_symbol_pool_csv(
            payload={
                "csv_path": task.csv_path,
                "pool_key": task.pool_key,
                "name": task.pool_name,
                "description": task.description,
                "market_code": "",
                "index_provider": "",
                "source_name": "Yahoo Finance 富报价 CSV",
                "source_url": "",
                "source_date": task.source_date,
                "version_date": task.version_date,
                "is_active": True,
                "strict": task.strict,
            }
        )
        progress.print(
            f"{task.name}: 合约池 {task.pool_key} 已导入 {result['imported_member_count']} 个成员，"
            f"市场 {result['market_counts']}，转换代码 {result['converted_symbol_count']}；"
            f"跳过指数 {result['skipped_index_count']}、重复 {result['skipped_duplicate_count']}、"
            f"不支持 {result['skipped_unsupported_count']}"
        )
        for label, key in (
            ("指数", "skipped_index_samples"),
            ("重复", "skipped_duplicate_samples"),
            ("不支持", "skipped_unsupported_samples"),
        ):
            samples = list(result.get(key) or [])
            if samples:
                progress.print(f"{task.name}: 跳过{label}样例：{', '.join(str(item) for item in samples)}")
        return {"status": "succeeded", **result}

    if isinstance(task, MarketSignalPipelineTaskConfig):
        from strategy_studio.application.tasks.market_pipeline import _execute_direct_market_signal_pipeline_task

        return _execute_direct_market_signal_pipeline_task(
            task,
            progress=progress,
            download_workers=max_workers,
            compute_workers=compute_workers,
            skip_download_stage=skip_download_stage,
            force_derivative_recalculation=force_derivative_recalculation,
            force_read_model_rebuild=force_read_model_rebuild,
            progress_interval_seconds=progress_interval_seconds,
            derivative_memory_limit_mb=derivative_memory_limit_mb,
            derivative_batch_symbols=derivative_batch_symbols,
            resource_monitor=resource_monitor,
            run_key=run_key,
            cancel_event=cancel_event,
        )

    if isinstance(task, SignalBacktestTaskConfig):
        from strategy_studio.application.tasks.single_backtest import _execute_direct_signal_backtest

        return _execute_direct_signal_backtest(task, progress=progress)

    if isinstance(task, SymbolPoolSignalBacktestTaskConfig):
        from strategy_studio.application.tasks.pool_backtest import _execute_direct_symbol_pool_signal_backtest

        return _execute_direct_symbol_pool_signal_backtest(
            task,
            progress=progress,
            run_key=run_key,
            monitor_interval_seconds=monitor_interval_seconds,
            max_workers=max_workers,
        )

    raise RuntimeError(f"不支持的 CLI 任务类型：{task.kind}")


def _create_task_run_snapshot(plan: CliTaskPlan) -> tuple[int, str]:
    source_bytes = plan.source_path.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    run_key = f"cli-{int(time.time())}-{uuid4().hex}"
    config_json = {
        "version": plan.version,
        "source_path": str(plan.source_path),
        "tasks": [_task_to_json(task) for task in plan.tasks],
    }
    with managed_session() as session:
        run = create_task_run(
            session,
            run_key=run_key,
            source_path=str(plan.source_path),
            source_hash=source_hash,
            version=plan.version,
            config_json=config_json,
            runtime_config_json=dict(plan.market_data_runtime),
            requested_by="cli",
        )
        for index, task in enumerate(plan.tasks, start=1):
            create_task_run_item(
                session,
                run=run,
                item_order=index,
                kind=task.kind,
                name=task.name,
                config_json=_task_to_json(task),
            )
        run.total_items = len(plan.tasks)
        session.commit()
        return int(run.id), run.run_key


def _load_ordered_items(run_id: int) -> list[TaskRunItemSnapshot]:
    with managed_session() as session:
        return [
            TaskRunItemSnapshot(
                id=int(item.id),
                item_order=int(item.item_order),
                name=str(item.name),
                kind=str(item.kind),
            )
            for item in list_task_run_items(session, run_id)
        ]


def _cancel_active_jobs_for_run(run_key: str) -> None:
    """CLI 异常退出或被中断时，取消本次 run 尚未结束的队列任务。"""

    # 先把内存通道的 cancel_event set 起来，让 fast_persist / in_memory
    # 立刻短路后续样本（不再 submit 新 future）。这一步在 DB 查询之前，
    # 因为内存样本在跑时也会争用同一连接池，先 set 可缩短总等待时间。
    _trigger_cancel_for_run(run_key)

    try:
        with managed_session() as session:
            market_job_ids = [
                int(job_id)
                for job_id in session.scalars(
                    select(DataIngestionJob.id)
                    .where(DataIngestionJob.status.in_(("queued", "waiting", "running", "cancel_requested")))
                    .where(DataIngestionJob.options_json["task_run_key"].as_string() == run_key)
                    .order_by(DataIngestionJob.parent_job_id.nulls_first(), DataIngestionJob.id)
                )
            ]
            backtest_job_ids = [
                int(job_id)
                for job_id in session.scalars(
                    select(BacktestJob.id)
                    .where(BacktestJob.status.in_(("queued", "running", "cancel_requested")))
                    .where(BacktestJob.request_payload_json["task_run_key"].as_string() == run_key)
                    .order_by(BacktestJob.id)
                )
            ]
    except Exception as exc:
        logger.warning("CLI 收口取消任务查询失败: run_key={} error={}", run_key, exc)
        return

    cancelled_market = 0
    cancelled_backtests = 0
    for job_id in market_job_ids:
        try:
            result = cancel_market_data_ingestion_job(job_id)
            if result.get("changed"):
                cancelled_market += 1
        except Exception as exc:
            logger.warning("CLI 收口取消行情任务失败: run_key={} job_id={} error={}", run_key, job_id, exc)
    for job_id in backtest_job_ids:
        try:
            from strategy_studio.domains.backtests.service import cancel_backtest

            result = cancel_backtest(job_id)
            if result.get("changed"):
                cancelled_backtests += 1
        except Exception as exc:
            logger.warning("CLI 收口取消回测任务失败: run_key={} job_id={} error={}", run_key, job_id, exc)
    if market_job_ids or backtest_job_ids:
        logger.warning(
            "CLI 异常收口已请求取消本次 run 的活动任务: run_key={} market_jobs={}/{} backtest_jobs={}/{}",
            run_key,
            cancelled_market,
            len(market_job_ids),
            cancelled_backtests,
            len(backtest_job_ids),
        )


def _mark_task_run_aborted(run_id: int, *, cancelled: bool, message: str) -> None:
    """CLI 中断/异常收口时，把本次编排仍未结束的 item 推到终态。"""

    status = "cancelled" if cancelled else "failed"
    stage_key = "cancelled" if cancelled else "failed"
    stage_message = "用户中断，已请求取消本次 CLI run 的活动任务。" if cancelled else f"CLI run 异常结束：{message}"
    try:
        with managed_session() as session:
            run = get_task_run(session, run_id)
            if run is None:
                return
            for item in list_task_run_items(session, run_id):
                if str(item.status or "") in TERMINAL_STATUSES:
                    continue
                update_task_run_item_progress(
                    session,
                    item,
                    status=status,
                    progress_pct=100.0,
                    stage_key=stage_key,
                    stage_message=stage_message,
                    error_message=stage_message,
                    result_json={**dict(item.result_json or {}), "abort_reason": message},
                )
            recalculate_task_run_status(session, run)
            session.commit()
    except Exception as exc:
        logger.warning("CLI 收口更新 run 状态失败: run_id={} error={}", run_id, exc)


def _submit_task_item(
    item: TaskRunItem | TaskRunItemSnapshot,
    *,
    task: TaskConfig,
    run_key: str,
    progress: TaskProgress,
    max_workers: int = 1,
) -> None:
    if isinstance(task, InstrumentPipelineTaskConfig):
        payload = enqueue_market_data_sync(
            symbol=task.symbol,
            symbol_set=None,
            market=None,
            interval="all",
            proxy=task.proxy,
            period=None,
            provider="yahoo",
            mode="pipeline",
            force=task.force,
            requested_via="cli-task",
            requested_by="cli",
            task_run_key=run_key,
            task_run_item_id=item.id,
        )
        job_id = int(payload["ingestion_job_id"])
        with managed_session() as session:
            current = session.get(TaskRunItem, item.id)
            if current is None:
                raise RuntimeError(f"任务项不存在：item_id={item.id}")
            mark_task_run_item_submitted(
                session,
                current,
                job_kind="market_data",
                job_id=job_id,
                stage_message=f"行情 pipeline 已入队：job_id={job_id}",
            )
            recalculate_task_run_status(session, current.run)
            session.commit()
        progress.print(f"行情任务已入队: job_id={job_id}")
        return

    if isinstance(task, MarketUniverseRefreshTaskConfig):
        payload = enqueue_market_universe_refresh(
            market=task.market,
            max_symbols=task.max_symbols,
            requested_via="cli-task",
            requested_by="cli",
            task_run_key=run_key,
            task_run_item_id=item.id,
        )
        job_id = int(payload["ingestion_job_id"])
        with managed_session() as session:
            current = session.get(TaskRunItem, item.id)
            if current is None:
                raise RuntimeError(f"任务项不存在：item_id={item.id}")
            mark_task_run_item_submitted(
                session,
                current,
                job_kind="market_data",
                job_id=job_id,
                stage_message=f"{task.market} 市场码表刷新已入队：job_id={job_id}",
            )
            recalculate_task_run_status(session, current.run)
            session.commit()
        progress.print(f"{task.market} 市场码表刷新已入队: job_id={job_id}")
        return

    if isinstance(task, MarketSignalPipelineTaskConfig):
        runtime_config = load_market_data_runtime_config().with_signal_keys(task.signal_keys)
        with managed_session() as session:
            ensure_derivative_storage_ready(session)
        scope_label = _market_signal_pipeline_scope_label(task)
        payload = enqueue_market_data_sync(
            symbol=None,
            symbol_set=task.symbol_pool,
            market=task.market,
            interval=task.interval,
            proxy=task.proxy,
            period=None,
            provider="yahoo",
            mode="pipeline",
            force=task.force_download,
            limit=task.max_symbols,
            requested_via="cli-task",
            requested_by="cli",
            task_run_key=run_key,
            task_run_item_id=item.id,
            runtime_config=runtime_config,
            derivative_pool_shards=max(1, int(max_workers or 1)),
            include_historical_pool_members=task.include_historical_pool_members,
        )
        job_id = int(payload["ingestion_job_id"])
        with managed_session() as session:
            current = session.get(TaskRunItem, item.id)
            if current is None:
                raise RuntimeError(f"任务项不存在：item_id={item.id}")
            mark_task_run_item_submitted(
                session,
                current,
                job_kind="market_data",
                job_id=job_id,
                stage_message=f"{scope_label}信号 pipeline 已入队：job_id={job_id}",
            )
            current.result_json = {
                **dict(current.result_json or {}),
                "symbol_pool": task.symbol_pool,
                "symbol_pool_scope": "all" if task.symbol_pool == "all" else "single",
                "include_historical_pool_members": task.include_historical_pool_members,
                "market": task.market,
                "signal_keys": list(task.signal_keys),
                "runtime_config": runtime_config.to_summary(),
                "mode": "market_signal_pipeline",
            }
            recalculate_task_run_status(session, current.run)
            session.commit()
        progress.print(f"{scope_label}信号 pipeline 已入队: job_id={job_id}")
        return

    if isinstance(task, SignalBacktestTaskConfig):
        # 内存通道：跳过 WorkPool 派发与 BacktestReport 持久化，
        # 在 _wait_task_item 里走单样本快速路径。
        if getattr(task, "in_memory", False):
            with managed_session() as session:
                current = session.get(TaskRunItem, item.id)
                if current is None:
                    raise RuntimeError(f"任务项不存在：item_id={item.id}")
                current.job_kind = "backtest"
                current.job_id = None
                update_task_run_item_progress(
                    session,
                    current,
                    status="running",
                    progress_pct=1.0,
                    stage_key="submitted",
                    stage_message=f"单合约信号回测（内存通道）准备中：symbol={task.symbol}",
                    result_json={
                        "symbol": task.symbol,
                        "signal_key": task.signal_key,
                        "mode": "in_memory",
                    },
                )
                recalculate_task_run_status(session, current.run)
                session.commit()
            progress.print(f"单合约回测（内存通道）已进入编排: symbol={task.symbol}")
            return

        from strategy_studio.domains.backtests.service import BacktestRequest, submit_backtest

        request = BacktestRequest(
            symbol=task.symbol,
            interval=task.interval,
            backtest_mode="signal",
            signal_key=task.signal_key,
            signal_parameters=task.signal_parameters,
            entry_event_types=task.entry_event_types,
            exit_event_types=task.exit_event_types,
            validation_start=task.validation_start,
            validation_end=task.validation_end,
            lookback_days=task.lookback_days,
            validation_ratio=task.validation_ratio,
            execution_profile=task.execution_profile,
            commission_bps=task.commission_bps,
            slippage_bps=task.slippage_bps,
            max_position_ratio=task.max_position_ratio,
            stop_loss_pct=task.stop_loss_pct,
            cooldown_bars=task.cooldown_bars,
            benchmark=task.benchmark,
            benchmarks=task.benchmarks,
            left_side_policy=task.left_side_policy,
            force_exit_loss_pct=task.force_exit_loss_pct,
            jobs=task.jobs or 1,
            task_run_key=run_key,
            task_run_item_id=item.id,
        )
        submit_result = submit_backtest(request)
        job_id = int(submit_result["job_id"])
        with managed_session() as session:
            current = session.get(TaskRunItem, item.id)
            if current is None:
                raise RuntimeError(f"任务项不存在：item_id={item.id}")
            mark_task_run_item_submitted(
                session,
                current,
                job_kind="backtest",
                job_id=job_id,
                stage_message=f"信号回测已入队：job_id={job_id}",
            )
            recalculate_task_run_status(session, current.run)
            session.commit()
        progress.print(f"回测任务已入队: job_id={job_id}")
        return

    if isinstance(task, SymbolPoolSignalBacktestTaskConfig):
        with managed_session() as session:
            current = session.get(TaskRunItem, item.id)
            if current is None:
                raise RuntimeError(f"任务项不存在：item_id={item.id}")
            current.job_kind = "pool_backtest"
            current.job_id = None
            update_task_run_item_progress(
                session,
                current,
                status="running",
                progress_pct=1.0,
                stage_key="submitted",
                stage_message=f"合约池滚动信号回测准备中：pool={task.symbol_pool}",
                result_json={"symbol_pool": task.symbol_pool, "signal_key": task.signal_key},
            )
            recalculate_task_run_status(session, current.run)
            session.commit()
        progress.print(f"合约池回测任务已进入编排: pool={task.symbol_pool}")
        return

    raise RuntimeError(f"未知任务类型：{task}")


def _market_signal_pipeline_scope_label(task: MarketSignalPipelineTaskConfig) -> str:
    if task.symbol_pool == "all":
        base = "全部合约池"
    elif task.symbol_pool:
        base = f"合约池 {task.symbol_pool}"
    elif task.market:
        return f"市场 {task.market}"
    else:
        base = "市场"
    if task.market:
        return f"{base}（市场={task.market}）"
    return base


def _wait_task_item(
    item_id: int,
    *,
    task: TaskConfig,
    run_key: str,
    progress: TaskProgress,
    monitor_interval_seconds: float,
    max_workers: int = 8,
) -> None:
    if isinstance(task, SymbolPoolSignalBacktestTaskConfig):
        from strategy_studio.application.tasks.pool_backtest import _execute_symbol_pool_signal_backtest_item

        _execute_symbol_pool_signal_backtest_item(
            item_id,
            task=task,
            run_key=run_key,
            progress=progress,
            monitor_interval_seconds=monitor_interval_seconds,
            max_workers=max_workers,
        )
        return

    from strategy_studio.application.tasks.single_backtest import _execute_signal_backtest_in_memory

    if isinstance(task, SignalBacktestTaskConfig) and getattr(task, "in_memory", False):
        _execute_signal_backtest_in_memory(
            item_id,
            task=task,
            run_key=run_key,
            progress=progress,
        )
        return

    task_handle = None
    last_message = ""
    from strategy_studio.application.tasks.report_exports import _export_backtest_report

    while True:
        with managed_session() as session:
            item = session.get(TaskRunItem, item_id)
            if item is None:
                raise RuntimeError(f"任务项不存在：item_id={item_id}")
            status_payload = _read_job_status(session, item)
            update_task_run_item_progress(session, item, **status_payload)
            if item.status == "succeeded" and item.job_kind == "backtest" and not item.export_path:
                _export_backtest_report(session, item)
            recalculate_task_run_status(session, item.run)
            session.commit()
            result_json = dict(item.result_json or {})
            description = _task_item_progress_description(item, task=task, result_json=result_json)
            completed = item.progress_pct
            status = item.status
            error_message = item.error_message
            job_kind = item.job_kind
        if task_handle is None:
            task_handle = progress.add_task(description, total=100.0)
        progress.update(task_handle, completed=completed, description=description)
        if description != last_message:
            logger.info("CLI 任务进度: item_id={} {}", item_id, description)
            last_message = description
        if status in TERMINAL_STATUSES:
            progress.finish(task_handle, message=description)
            if job_kind == "market_data":
                for line in _market_data_timing_lines(result_json):
                    progress.print(line)
            if status != "succeeded":
                raise RuntimeError(error_message or description)
            return
        time.sleep(max(0.2, monitor_interval_seconds))


    # ---- 单合约内存通道：单次回测入口 ----
    # _run_in_memory_single_backtest_with_benchmarks(…) 替代旧 _run_in_memory_single_backtest


def _task_to_json(task: TaskConfig) -> dict[str, object]:
    return asdict(task)


