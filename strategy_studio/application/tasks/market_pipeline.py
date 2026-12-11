from __future__ import annotations
"""行情下载与信号派生的两阶段编排，共享不可变执行输入。"""
import threading
import time
from strategy_studio.application.use_cases.symbols import ensure_fixed_symbol_pools
from strategy_studio.application.tasks.models import CliExecutionConfig, MarketSignalPipelineTaskConfig
from strategy_studio.application.tasks.pipeline_plan import ResolvedPipelinePlan, resolve_pipeline_runtime
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.application.tasks.market_download import _execute_direct_market_data_task
from strategy_studio.application.tasks.market_job_lifecycle import MARKET_DATA_SUCCESS_STATUSES
from strategy_studio.application.tasks.market_progress import _build_direct_pool_derivative_progress_printer, _format_key_breakdown_inline, _format_pool_derivative_completion_line, _format_pool_top_symbol_timing_line
from strategy_studio.core.resource_monitor import RuntimeResourceMonitor, format_resource_snapshot
from strategy_studio.domains.market_data.derivatives import ensure_derivative_storage_ready, validate_incremental_derivative_capabilities
from strategy_studio.domains.market_data.runtime_config import load_market_data_runtime_config
from strategy_studio.domains.market_data.sync import enqueue_market_data_sync
from strategy_studio.domains.market_data.targets import _group_specs_by_source_pool, _resolve_yahoo_targets
from strategy_studio.domains.market_data.derivative_batches import _run_pool_derivative_batch
from strategy_studio.persistence.session import managed_session
from strategy_studio.runtime.derivative_resources import _resolve_derivative_runtime_limits


def _execute_direct_market_signal_pipeline_task(
    task: MarketSignalPipelineTaskConfig,
    *,
    progress: TaskProgress,
    download_workers: int,
    compute_workers: int,
    skip_download_stage: bool = False,
    force_derivative_recalculation: bool = False,
    force_read_model_rebuild: bool = False,
    progress_interval_seconds: int = 15,
    derivative_memory_limit_mb: int | None = None,
    derivative_batch_symbols: int | None = None,
    resource_monitor: RuntimeResourceMonitor | None = None,
    run_key: str | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, object]:
    runtime_config = resolve_pipeline_runtime(task, load_market_data_runtime_config())
    validate_incremental_derivative_capabilities(runtime_config)
    effective_compute_workers, effective_batch_symbols, effective_memory_limit_mb = (
        _resolve_derivative_runtime_limits(
            compute_workers=compute_workers,
            batch_symbols=derivative_batch_symbols,
            memory_limit_mb=derivative_memory_limit_mb,
            resource_monitor=resource_monitor,
        )
    )
    started_at = time.monotonic()
    if task.symbol_pool:
        # 直接运行 CLI 时也补齐新增内置池，不依赖先打开 Web 合约池页面。
        ensure_fixed_symbol_pools()
    with managed_session() as session:
        ensure_derivative_storage_ready(session)
        target_specs = _resolve_yahoo_targets(
            session,
            symbol=None,
            symbol_set=task.symbol_pool,
            market=task.market,
            limit=task.max_symbols,
            include_historical_pool_members=task.include_historical_pool_members,
        )
        delisted_symbols_skipped = _count_market_delisted_symbols(
            session,
            market=task.market,
            has_symbol_pool=bool(task.symbol_pool),
        )
    plan = ResolvedPipelinePlan(
        task=task, runtime_config=runtime_config, target_specs=tuple(target_specs),
        execution=CliExecutionConfig(
            max_processes=max(1, int(download_workers or 1)), compute_workers=effective_compute_workers,
            skip_download_stage=skip_download_stage, force_derivative_recalculation=force_derivative_recalculation,
            force_read_model_rebuild=force_read_model_rebuild, progress_interval_seconds=progress_interval_seconds,
            derivative_batch_symbols=effective_batch_symbols, derivative_memory_limit_mb=effective_memory_limit_mb,
        ),
    )
    execution = plan.execution
    runtime_config = plan.runtime_config
    target_specs = plan.target_specs
    target_symbols = [spec.symbol for spec in target_specs]
    if delisted_symbols_skipped:
        progress.print(f"{task.name}: 发现了 {delisted_symbols_skipped} 个退市合约，无需处理")
    progress.print(
        f"{task.name}: 去重合约 {len(target_symbols)} 个，阶段 1 下载并发 {max(1, int(download_workers or 1))}，"
        f"阶段 2 计算并发上限 {max(1, int(compute_workers or 1))}，实际 {effective_compute_workers}，"
        f"分片 {effective_batch_symbols}，内存预算 {effective_memory_limit_mb}MiB"
    )

    target_resolve_seconds = round(time.monotonic() - started_at, 3)
    interval_results: list[dict[str, object]] = []
    watermark_filter_seconds = 0.0
    if execution.skip_download_stage:
        download_seconds = 0.0
        progress.print(f"{task.name}: 阶段 1/2 K线下载：已按配置跳过")
    else:
        stage1_started_at = time.monotonic()
        for interval in runtime_config.download_intervals:
            interval_runtime = runtime_config.with_download_intervals((interval,))
            enqueue_started_at = time.monotonic()
            payload = enqueue_market_data_sync(
                symbol=None,
                symbol_set=task.symbol_pool,
                market=task.market,
                interval=interval,
                proxy=task.proxy,
                period=None,
                provider="yahoo",
                mode="single",
                force=task.force_download,
                limit=task.max_symbols,
                requested_via="cli-direct",
                requested_by="cli",
                task_run_key=run_key,
                resolved_targets=plan.target_specs,
                runtime_config=interval_runtime,
                skip_derivative_calculation=True,
                include_historical_pool_members=task.include_historical_pool_members,
            )
            watermark_filter_seconds += time.monotonic() - enqueue_started_at
            stage_name = f"{task.name} 阶段 1/2 K线下载 [{interval}]"
            interval_result = _execute_direct_market_data_task(
                stage_name,
                payload,
                progress=progress,
                max_workers=execution.max_processes,
                run_key=run_key,
                cancel_event=cancel_event,
            )
            interval_results.append({"interval": interval, "payload": payload, "result": interval_result})
        download_seconds = round(time.monotonic() - stage1_started_at, 3)

    stage2_started_at = time.monotonic()
    compute_result_items: list[dict[str, object]] = []
    fallback_pool_key = str(task.symbol_pool or task.market or "batch").strip()
    grouped_specs = _group_specs_by_source_pool(target_specs, fallback_key=fallback_pool_key)
    progress.print(f"{task.name}: 阶段 2/2 内存派生")
    total_pools = len(grouped_specs)
    for pool_index, (pool_key, pool_name, pool_specs) in enumerate(grouped_specs, start=1):
        pool_symbols = [spec.symbol for spec in pool_specs]
        pool_label = f"[{pool_index}/{total_pools}] {pool_name}" if total_pools > 1 else pool_name
        progress.print(
            f"{task.name}: 内存派生 {pool_label}，合约 {len(pool_symbols)}，"
            f"线程 {effective_compute_workers}，分片 {effective_batch_symbols}"
        )
        pool_progress_callback = _build_direct_pool_derivative_progress_printer(
            task.name,
            pool_name=pool_label,
            progress=progress,
            progress_interval_seconds=execution.progress_interval_seconds,
            resource_monitor=resource_monitor,
        )
        # 预加载整池 K 线、以及首批计算 Future 完成前，都没有来自执行内核的
        # 细粒度回调。启动独立心跳，让数千合约任务在这些长操作期间也持续可见。
        heartbeat_stop = threading.Event()

        def _print_pool_derivative_heartbeat() -> None:
            while not heartbeat_stop.wait(float(execution.progress_interval_seconds)):
                pool_progress_callback.heartbeat()

        heartbeat_thread = threading.Thread(
            target=_print_pool_derivative_heartbeat,
            name="cli-pool-derivative-progress",
            daemon=True,
        )
        heartbeat_thread.start()
        try:
            batch_result = _run_pool_derivative_batch(
                symbols=pool_symbols,
                pool_key=pool_key,
                pool_name=pool_name,
                runtime_config=runtime_config,
                compute_workers=execution.compute_workers,
                on_progress=pool_progress_callback,
                force_derivative_recalculation=execution.force_derivative_recalculation,
                force_read_model_rebuild=execution.force_read_model_rebuild,
                cancel_event=cancel_event,
                batch_symbols=execution.derivative_batch_symbols,
                memory_limit_mb=execution.derivative_memory_limit_mb,
            )
        finally:
            heartbeat_stop.set()
            heartbeat_thread.join(timeout=1.0)
            clear_dashboard = getattr(progress, "clear_derivative_dashboard", None)
            if callable(clear_dashboard):
                clear_dashboard()
        compute_result_items.append(batch_result)
        progress.print(_format_pool_derivative_completion_line(task.name, pool_label, batch_result))
        top_symbols_line = _format_pool_top_symbol_timing_line(task.name, pool_label, batch_result)
        if top_symbols_line:
            progress.print(top_symbols_line)
    derivative_seconds = round(time.monotonic() - stage2_started_at, 3)

    download_required = max(
        [int(item["payload"].get("symbols_download_required") or 0) for item in interval_results] or [0]
    )
    download_skipped = max(
        [int(item["payload"].get("symbols_download_skipped_by_watermark") or 0) for item in interval_results] or [0]
    )
    symbols_failed = sum(int(item.get("symbols_derivative_failed") or 0) for item in compute_result_items)
    download_failures = [
        item for item in interval_results
        if str(item["result"].get("status") or "") not in MARKET_DATA_SUCCESS_STATUSES
    ]
    download_failed_count = sum(
        int(dict(item["result"].get("summary") or {}).get("symbols_failed") or 0)
        for item in interval_results
    )
    status = "failed" if symbols_failed or download_failures or download_failed_count else "succeeded"
    errors = [
        f"下载 [{item['interval']}]：{item['result'].get('error_message') or item['result'].get('status')}"
        for item in download_failures
    ]
    if download_failed_count and not errors:
        errors.append(f"存在 {download_failed_count} 个下载失败的合约周期。")
    if symbols_failed:
        errors.append("存在派生计算失败的合约。")
    bulk_load_seconds = round(
        sum(float(dict(item.get("timing") or {}).get("bulk_load_seconds") or 0.0) for item in compute_result_items),
        3,
    )
    indicator_seconds = round(
        sum(float(dict(item.get("timing") or {}).get("indicator_seconds") or 0.0) for item in compute_result_items),
        3,
    )
    signal_seconds = round(
        sum(float(dict(item.get("timing") or {}).get("signal_seconds") or 0.0) for item in compute_result_items),
        3,
)
    persist_seconds = round(
        sum(float(dict(item.get("timing") or {}).get("persist_seconds") or 0.0) for item in compute_result_items),
        3,
    )
    # 跨来源池合并 per-key 耗时，让汇总行也能看清哪个信号最慢。
    merged_indicator_by_key: dict[str, float] = {}
    merged_signal_by_key: dict[str, float] = {}
    for item in compute_result_items:
        timing = dict(item.get("timing") or {})
        for key, value in dict(timing.get("indicator_seconds_by_key") or {}).items():
            merged_indicator_by_key[key] = merged_indicator_by_key.get(key, 0.0) + float(value or 0.0)
        for key, value in dict(timing.get("signal_seconds_by_key") or {}).items():
            merged_signal_by_key[key] = merged_signal_by_key.get(key, 0.0) + float(value or 0.0)
    indicator_breakdown = _format_key_breakdown_inline(merged_indicator_by_key)
    signal_breakdown = _format_key_breakdown_inline(merged_signal_by_key)
    elapsed_seconds = round(time.monotonic() - started_at, 3)
    progress.print(
        f"{task.name}: [派生 4/4] 汇总完成，重算 "
        f"{sum(int(item.get('symbols_derivatives_recalculated') or 0) for item in compute_result_items)}，"
        f"跳过 {sum(int(item.get('symbols_derivatives_skipped_fresh') or 0) for item in compute_result_items)}，"
        f"失败 {symbols_failed} | "
        f"{format_resource_snapshot(resource_monitor.snapshot() if resource_monitor is not None else None)}"
    )
    progress.print(
        f"{task.name}: 汇总耗时 解析 {target_resolve_seconds}s，水位过滤 {round(watermark_filter_seconds, 3)}s，"
        f"下载 {download_seconds}s，预加载 {bulk_load_seconds}s，"
        f"指标 {indicator_seconds}s{indicator_breakdown}，"
        f"信号+闭环 {signal_seconds}s{signal_breakdown}，"
        f"写库 {persist_seconds}s，总计 {elapsed_seconds}s"
    )
    return {
        "status": status,
        "symbols_total": len(target_symbols),
        "symbols_delisted_skipped": delisted_symbols_skipped,
        "symbols_download_required": download_required,
        "symbols_download_skipped_by_watermark": download_skipped,
        "symbols_download_failed": download_failed_count,
        "download_intervals_failed": len(download_failures),
        "symbols_derivatives_recalculated": sum(
            int(item.get("symbols_derivatives_recalculated") or 0) for item in compute_result_items
        ),
        "symbols_derivatives_skipped_fresh": sum(
            int(item.get("symbols_derivatives_skipped_fresh") or 0) for item in compute_result_items
        ),
        "symbols_derivative_failed": symbols_failed,
        "pipeline_timing": {
            "target_resolve_seconds": target_resolve_seconds,
            "watermark_filter_seconds": round(watermark_filter_seconds, 3),
            "download_seconds": download_seconds,
            "bulk_load_seconds": bulk_load_seconds,
            "indicator_seconds": indicator_seconds,
            "signal_seconds": signal_seconds,
            "persist_seconds": persist_seconds,
            "derivative_seconds": derivative_seconds,
            "total_seconds": elapsed_seconds,
            "indicator_seconds_by_key": {
                key: round(value, 3) for key, value in merged_indicator_by_key.items()
            },
            "signal_seconds_by_key": {
                key: round(value, 3) for key, value in merged_signal_by_key.items()
            },
        },
        "stage1_results": interval_results,
        "stage2_results": compute_result_items,
        "resource_usage": resource_monitor.summary() if resource_monitor is not None else {},
        "effective_compute_workers": effective_compute_workers,
        "effective_batch_symbols": effective_batch_symbols,
        "effective_memory_limit_mb": effective_memory_limit_mb,
        "error_message": "；".join(errors),
    }

def _count_market_delisted_symbols(session, *, market: str | None, has_symbol_pool: bool) -> int:
    """仅在直接按市场展开目标时，统计码表中的退市代码用于 CLI 提示。"""

    if not market or has_symbol_pool:
        return 0
    from strategy_studio.persistence.repositories.market_universe import (
        MARKET_UNIVERSE_LISTING_STATUS_DELISTED,
        count_market_universe_by_listing_status,
    )

    return count_market_universe_by_listing_status(session, market, MARKET_UNIVERSE_LISTING_STATUS_DELISTED)
