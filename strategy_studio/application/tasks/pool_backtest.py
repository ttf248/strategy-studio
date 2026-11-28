"""合约池队列、内存与批量持久化模式编排。"""
from __future__ import annotations

from strategy_studio.application.tasks.pool_pipeline import _run_pool_in_memory_pipeline
from strategy_studio.application.tasks.backtest_inputs import (
    _build_rolling_windows,
    _enqueue_pool_download,
    _load_symbol_pool_specs,
    _resolve_signal_trade_event_types,
)
from strategy_studio.application.tasks.memory_samples import _bulk_load_pool_data, _run_in_memory_sample
from strategy_studio.application.tasks.backtest_results import (
    _build_pool_fast_persist_result_json,
    _execution_report_fields,
)
from strategy_studio.application.tasks.job_status import (
    _update_pool_item,
    _wait_pool_backtest_jobs,
    _wait_pool_download_job,
)
from strategy_studio.application.tasks.report_exports import (
    _resolve_direct_pool_export_target,
    _resolve_pool_export_target,
    _write_pool_report_bundle,
)
from strategy_studio.application.tasks.cancellation import _register_cancel_event, _unregister_cancel_event
from strategy_studio.application.tasks.market_download import _execute_direct_market_data_task
import time
from datetime import UTC, datetime
from strategy_studio.application.tasks.models import SymbolPoolSignalBacktestTaskConfig
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.domains.backtests.service import BacktestRequest, submit_backtest
from strategy_studio.domains.market_data.sync import enqueue_market_data_sync
from strategy_studio.domains.signals.calculation import normalize_signal_parameters
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.core.settings import build_execution_config

def _resolve_pool_in_memory_mode(value: object) -> str:
    """把 ``SymbolPoolSignalBacktestTaskConfig.in_memory`` 归一为派发枚举。

    - ``False`` / ``'false'`` / ``'0'`` → ``'per_sample'``：默认 WorkPool 派发。
    - ``True`` / ``'true'`` / ``'1'`` → ``'in_memory'``：内存通道 + 占位 BacktestJob。
    - ``'fast_persist'`` / ``'batch'`` → ``'fast_persist'``：内存通道 + N 个真 BacktestJob。
    """

    if value in (False, None, ""):
        return "per_sample"
    if value is True:
        return "in_memory"
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return "in_memory"
    if text in {"0", "false", "no", "off"}:
        return "per_sample"
    if text in {"fast_persist", "fastpersist", "fast-persist", "batch_persist", "batch"}:
        return "fast_persist"
    raise ValueError(f"合约池 in_memory 收到未知值 {value!r}")

def _symbol_pool_backtest_source_label() -> str:
    """合约池内存/fast_persist 回测的 K 线与信号事件来自 Yahoo raw pipeline。"""

    return "yahoo:raw"

def _execute_direct_symbol_pool_signal_backtest(
    task: SymbolPoolSignalBacktestTaskConfig,
    *,
    progress: TaskProgress,
    run_key: str,
    monitor_interval_seconds: float,
    max_workers: int,
) -> dict[str, object]:
    started_at = time.monotonic()
    specs = _load_symbol_pool_specs(task)
    windows = _build_rolling_windows(
        years_total=task.years_total,
        window_years=task.window_years,
        step_years=task.step_years,
        end_date_text=task.end_date,
    )
    total_samples = len(specs) * len(windows)
    if total_samples <= 0:
        raise RuntimeError(f"合约池 {task.symbol_pool} 没有可回测样本。")

    if task.download:
        download_payload = enqueue_market_data_sync(
            symbol=None,
            symbol_set=task.symbol_pool,
            market=None,
            interval="all",
            proxy=None,
            period=None,
            provider="yahoo",
            mode="pipeline",
            force=task.force_download,
            limit=task.download_limit or task.max_symbols,
            requested_via="cli-direct",
            requested_by="cli",
            task_run_key=run_key,
            task_run_item_id=0,
        )
        _execute_direct_market_data_task(
            f"{task.name}: 合约池行情",
            download_payload,
            progress=progress,
            max_workers=max_workers,
            run_key=run_key,
        )

    progress.print(f"{task.name}: 执行合约池回测样本 {total_samples} 个")
    parameters = normalize_signal_parameters(task.signal_key, dict(task.signal_parameters or {}))
    entry_event_types, exit_event_types = _resolve_signal_trade_event_types(
        task.signal_key,
        entry_event_types=task.entry_event_types,
        exit_event_types=task.exit_event_types,
    )
    execution_config = build_execution_config(
        profile=task.execution_profile,
        commission_bps=task.commission_bps,
        slippage_bps=task.slippage_bps,
        max_position_ratio=task.max_position_ratio,
        stop_loss_pct=task.stop_loss_pct,
        cooldown_bars=task.cooldown_bars,
        benchmark=task.benchmark,
        benchmarks=task.benchmarks,
        left_side_policy=task.left_side_policy,
        force_exit_loss_pct=task.force_exit_loss_pct,
        position_sizing_kind=task.position_sizing_kind,
        risk_per_trade_pct=task.risk_per_trade_pct,
    )
    price_frames, signal_events_by_symbol, missing_symbols = _bulk_load_pool_data(
        task,
        specs,
        progress=progress,
    )
    runs: list[dict[str, object]] = []
    sample_plan = [(spec, window) for spec in specs for window in windows]
    for spec, window in sample_plan:
        run_row = _run_in_memory_sample(
            {"symbol": spec.symbol, "name": spec.name},
            window,
            price_frames,
            signal_events_by_symbol,
            interval=task.interval,
            signal_key=task.signal_key,
            parameters=parameters,
            entry_event_types=entry_event_types,
            exit_event_types=exit_event_types,
            execution_config=execution_config,
            lookback_days=task.lookback_days,
        )
        runs.append(run_row)
        done = len(runs)
        if done == 1 or done % 10 == 0 or done == total_samples:
            progress.print(f"{task.name}: 回测进度 {done}/{total_samples}")

    payload = {
        "title": task.name,
        "symbol_pool": task.symbol_pool,
        "pool_name": specs[0].category if specs else task.symbol_pool,
        "signal_key": task.signal_key,
        "signal_parameters": parameters,
        "signal_parameter_hash": parameter_hash(parameters),
        "entry_event_types": entry_event_types,
        "exit_event_types": exit_event_types,
        "interval": task.interval,
        "years_total": task.years_total,
        "window_years": task.window_years,
        "step_years": task.step_years,
        **_execution_report_fields(execution_config),
        "missing_symbols": missing_symbols[:50],
        "benchmark_keys": list(execution_config.benchmarks),
        "generated_at": datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_seconds": round(time.monotonic() - started_at, 3),
        "runs": runs,
    }
    export_path, payload_path = _resolve_direct_pool_export_target(task)
    artifact_paths, _ = _write_pool_report_bundle(
        payload,
        export_path=export_path,
        payload_path=payload_path,
        fmt="html",
        include_sidecars=False,
    )
    progress.print(f"{task.name}: 合约池静态 HTML 报告已导出：{payload_path}")
    success_count = sum(1 for item in runs if item.get("status") == "succeeded")
    return {
        "status": "succeeded" if success_count == len(runs) else "failed",
        "samples_total": len(runs),
        "samples_succeeded": success_count,
        "export_path": payload_path,
        "export_paths": list(artifact_paths.values()),
        "artifact_paths": artifact_paths,
    }


def _execute_symbol_pool_signal_backtest_item(
    item_id: int,
    *,
    task: SymbolPoolSignalBacktestTaskConfig,
    run_key: str,
    progress: TaskProgress,
    monitor_interval_seconds: float,
    max_workers: int = 8,
) -> None:
    """执行合约池滚动信号回测复合任务。

    这个任务本身不进入 WorkPool；它负责把行情下载和每个“标的 × 窗口”的回测
    展开成已有队列任务，再等待当前 CLI WorkPool 消费完成。

    当 ``task.in_memory=True`` 时，走 CLI 进程内的快速通道：
    一次性预加载全部 K 线 + 信号事件，再用线程池执行所有 (标的 × 窗口) 组合，
    跳过逐样本 DB 报告持久化，把汇总报告直接落到 export 路径。
    """

    in_memory_mode = _resolve_pool_in_memory_mode(getattr(task, "in_memory", False))
    if in_memory_mode == "fast_persist":
        _execute_symbol_pool_signal_backtest_fast_persist(
            item_id,
            task=task,
            run_key=run_key,
            progress=progress,
            monitor_interval_seconds=monitor_interval_seconds,
            max_workers=max_workers,
        )
        return
    if in_memory_mode == "in_memory":
        _execute_symbol_pool_signal_backtest_in_memory(
            item_id,
            task=task,
            run_key=run_key,
            progress=progress,
            monitor_interval_seconds=monitor_interval_seconds,
            max_workers=max_workers,
        )
        return

    task_handle = progress.add_task(f"{task.name}: 解析合约池", total=100.0)
    runs: list[dict[str, object]] = []
    job_plan: dict[int, dict[str, object]] = {}
    started_at = time.monotonic()

    try:
        specs = _load_symbol_pool_specs(task)
        windows = _build_rolling_windows(
            years_total=task.years_total,
            window_years=task.window_years,
            step_years=task.step_years,
            end_date_text=task.end_date,
        )
        total_samples = len(specs) * len(windows)
        if total_samples <= 0:
            raise RuntimeError(f"合约池 {task.symbol_pool} 没有可回测样本。")

        # 默认路径下"逐样本入队 + WorkPool 派发"在大池子上会比内存通道慢一个量级。
        # 内存通道 (in_memory=true) 已经实现"一次预加载 K 线 + 信号事件 → 线程池并行
        # 跑 (标的 × 窗口) → 一次性写汇总报告"。在这里给一个明显提示，引导用户在
        # 大样本场景下切到 in_memory=true。
        if total_samples >= 50:
            progress.print(
                f"提示：本次合约池将跑 {total_samples} 个 (标的 × 窗口) 样本。"
                f"默认路径按 (样本 → WorkPool → BacktestReport) 逐条落库，"
                f"在 200+ 样本时建议在 YAML 任务里加 in_memory: true + cache_payload: true，"
                f"走内存通道 + 本地 pickle 缓存，效率提升一个量级。"
            )

        _update_pool_item(
            item_id,
            status="running",
            progress_pct=2.0,
            stage_key="resolved_pool",
            stage_message=f"已解析 {len(specs)} 个成分股、{len(windows)} 个滚动窗口。",
            result_json={"symbol_pool": task.symbol_pool, "symbol_count": len(specs), "window_count": len(windows)},
        )
        progress.update(task_handle, completed=2.0, description=f"{task.name}: 已解析 {len(specs)} 个成分股")

        if task.download:
            download_job_id = _enqueue_pool_download(task, run_key=run_key, task_run_item_id=item_id)
            progress.print(
                f"合约池行情与信号任务已入队: pool={task.symbol_pool} job_id={download_job_id} "
                "（今日水位仅跳过重复K线下载，指标/信号/闭环仍会重算）"
            )
            _wait_pool_download_job(
                item_id,
                download_job_id=download_job_id,
                task_name=task.name,
                task_handle=task_handle,
                progress=progress,
                monitor_interval_seconds=monitor_interval_seconds,
            )

        progress.update(task_handle, completed=25.0, description=f"{task.name}: 提交 {total_samples} 个回测样本")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=25.0,
            stage_key="submitting_backtests",
            stage_message=f"开始提交回测样本：{len(specs)} 个成分股 × {len(windows)} 个窗口。",
            result_json={"symbol_pool": task.symbol_pool, "symbol_count": len(specs), "window_count": len(windows)},
        )

        for spec in specs:
            for window in windows:
                submit_result = submit_backtest(
                    BacktestRequest(
                        symbol=spec.symbol,
                        interval=task.interval,
                        backtest_mode="signal",
                        signal_key=task.signal_key,
                        signal_parameters=task.signal_parameters,
                        entry_event_types=task.entry_event_types,
                        exit_event_types=task.exit_event_types,
                        validation_start=window["start"],
                        validation_end=window["end"],
                        lookback_days=task.lookback_days,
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
                        task_run_item_id=item_id,
                    )
                )
                job_id = int(submit_result["job_id"])
                job_plan[job_id] = {
                    "symbol": spec.symbol,
                    "name": spec.name,
                    "window_label": window["label"],
                    "validation_start": window["start"],
                    "validation_end": window["end"],
                }

        progress.print(f"合约池回测已入队: pool={task.symbol_pool} samples={len(job_plan)}")
        runs = _wait_pool_backtest_jobs(
            item_id,
            job_plan=job_plan,
            task_name=task.name,
            task_handle=task_handle,
            progress=progress,
            monitor_interval_seconds=monitor_interval_seconds,
        )

        execution_config = build_execution_config(
            profile=task.execution_profile,
            benchmark=task.benchmark,
            benchmarks=task.benchmarks,
        )

        payload = {
            "title": task.name,
            "symbol_pool": task.symbol_pool,
            "pool_name": specs[0].category if specs else task.symbol_pool,
            "signal_key": task.signal_key,
            "interval": task.interval,
            "years_total": task.years_total,
            "window_years": task.window_years,
            "step_years": task.step_years,
            "benchmark_keys": list(execution_config.benchmarks),
            "generated_at": datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_seconds": round(time.monotonic() - started_at, 3),
            "runs": runs,
        }
        progress.update(task_handle, completed=96.0, description=f"{task.name}: 生成汇总报告")
        export_path, payload_path = _resolve_pool_export_target(task)
        artifact_paths, _ = _write_pool_report_bundle(
            payload,
            export_path=export_path,
            payload_path=payload_path,
            fmt=task.export.format,
        )

        success_count = sum(1 for item in runs if item.get("status") == "succeeded")
        _update_pool_item(
            item_id,
            status="succeeded",
            progress_pct=100.0,
            stage_key="succeeded",
            stage_message=f"池级汇总报告已导出：{payload_path}",
            result_json={
                **payload,
                "runs": runs[:500],
                "total_runs": len(runs),
                "success_runs": success_count,
                "failed_runs": len(runs) - success_count,
                "export_path": payload_path,
                "export_paths": list(artifact_paths.values()),
                "artifact_paths": artifact_paths,
            },
            export_path=payload_path,
        )
        progress.finish(task_handle, message=f"{task.name}: 池级汇总报告已导出：{payload_path}")
        if success_count != len(runs):
            progress.print(f"合约池回测部分失败: 成功 {success_count}/{len(runs)}，请查看报告失败明细。")
    except Exception as exc:
        message = str(exc)
        _update_pool_item(
            item_id,
            status="failed",
            progress_pct=100.0,
            stage_key="failed",
            stage_message=message,
            error_message=message,
            result_json={"symbol_pool": task.symbol_pool, "error_message": message},
        )
        progress.finish(task_handle, message=f"{task.name}: {message}")
        raise

def _execute_symbol_pool_signal_backtest_in_memory(
    item_id: int,
    *,
    task: SymbolPoolSignalBacktestTaskConfig,
    run_key: str,
    progress: TaskProgress,
    monitor_interval_seconds: float,
    max_workers: int = 8,
) -> None:
    """合约池回测的内存快速通道。

    与默认路径（每个样本入队一个回测任务、由 WorkPool 子进程并发执行）相比，
    该路径在 CLI 进程内一次性把所有 K 线 + 信号事件加载到内存，
    再用 ``ThreadPoolExecutor`` 串起所有 (标的 × 窗口) 组合：

    - 跳过 N 次 ``load_backtest_price_frame_from_database`` DB IO；
    - 跳过 N 次 ``BacktestReport`` / equity / trade / event 行写库；
    - 把汇总 HTML 直接落盘，输出路径仍由 ``task.export.path`` 控制。

    只适合本地快速验证 / 模板样例场景；如果需要把每份报告持久化到数据库，
    请保留默认 ``in_memory=false`` 走 WorkPool 路径。
    """

    task_handle = progress.add_task(f"{task.name}: 解析合约池（内存通道）", total=100.0)
    started_at = time.monotonic()

    try:
        # === 内存执行：预加载 K 线 + 线程池跑 (标的 × 窗口) ===
        result = _run_pool_in_memory_pipeline(
            task,
            run_key=run_key,
            item_id=item_id,
            progress=progress,
            progress_handle=task_handle,
            started_at=started_at,
            monitor_interval_seconds=monitor_interval_seconds,
            max_workers=max_workers,
            cancel_event=None,
            pipeline_label="in_memory",
        )
        runs = result.runs
        specs = result.specs
        windows = result.windows
        price_frames = result.price_frames
        missing_symbols = result.missing_symbols
        execution_config = result.execution_config
        stable_hash = result.stable_hash
        entry_event_types = result.entry_event_types
        exit_event_types = result.exit_event_types
        worker_count = result.worker_count
        total_samples = result.total_samples
        elapsed = result.elapsed

        progress.update(task_handle, completed=90.0, description=f"{task.name}: 生成汇总报告")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=90.0,
            stage_key="writing_report",
            stage_message="正在生成池级汇总报告（本地 HTML）。",
        )
        runs.sort(key=lambda item: (str(item.get("symbol") or ""), str(item.get("window_label") or "")))
        success_count = sum(1 for item in runs if item.get("status") == "succeeded")
        failed_count = len(runs) - success_count
        signal_event_count = sum(int(item.get("signal_event_count") or 0) for item in runs)
        payload = {
            "report_kind": "symbol_pool_rolling",
            "title": task.name,
            "symbol_pool": task.symbol_pool,
            "pool_name": specs[0].category if specs else task.symbol_pool,
            "signal_key": task.signal_key,
            "signal_parameters": dict(task.signal_parameters or {}),
            "signal_parameter_hash": stable_hash,
            "interval": task.interval,
            "years_total": task.years_total,
            "window_years": task.window_years,
            "step_years": task.step_years,
            "entry_event_types": entry_event_types,
            "exit_event_types": exit_event_types,
            **_execution_report_fields(execution_config),
            "provider": "yahoo",
            "adjustment_kind": "raw",
            "benchmark_keys": list(execution_config.benchmarks),
            "generated_at": datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_seconds": elapsed,
            "runs": runs,
        }
        export_path, payload_path = _resolve_pool_export_target(task)
        artifact_paths, _ = _write_pool_report_bundle(
            payload,
            export_path=export_path,
            payload_path=payload_path,
            fmt=task.export.format,
        )

        _update_pool_item(
            item_id,
            status="succeeded",
            progress_pct=100.0,
            stage_key="succeeded",
            stage_message=f"池级汇总报告（内存通道）已导出：{payload_path}（耗时 {elapsed}s）",
            result_json={
                **payload,
                "runs": runs[:500],
                "total_runs": len(runs),
                "success_runs": success_count,
                "failed_runs": failed_count,
                "signal_events": signal_event_count,
                "export_path": payload_path,
                "export_paths": list(artifact_paths.values()),
                "artifact_paths": artifact_paths,
                "mode": "in_memory",
                "in_memory_workers": worker_count,
                "in_memory_kline_coverage": len(price_frames),
                "in_memory_missing_symbols": len(missing_symbols),
            },
            export_path=payload_path,
        )
        progress.finish(task_handle, message=f"{task.name}: 内存通道完成 {success_count}/{len(runs)} 样本，耗时 {elapsed}s")
        progress.print(
            f"合约池内存通道完成: pool={task.symbol_pool} 样本 {len(runs)}（成功 {success_count}，失败 {failed_count}），"
            f"线程 {worker_count}，耗时 {elapsed:.1f}s，报告 {payload_path}"
        )
        if failed_count:
            progress.print("合约池内存通道存在失败样本，请查看报告失败明细。")
        # 末尾入库：占位 BacktestJob + 1 个 StrategyExperiment + N 个 BacktestReport。
        from strategy_studio.domains.backtests.persistence import persist_in_memory_backtest_runs

        persist_in_memory_backtest_runs(
            task_name=task.name,
            run_key=run_key,
            source_label=_symbol_pool_backtest_source_label(),
            source_path=payload_path,
            runs=runs,
            interval=task.interval,
            signal_key=task.signal_key,
            signal_parameters=dict(task.signal_parameters or {}),
            signal_parameter_hash=stable_hash,
            entry_event_types=list(task.entry_event_types or []),
            exit_event_types=list(task.exit_event_types or []),
            execution_summary=_execution_report_fields(execution_config),
            symbol_pool_key=task.symbol_pool,
            extra_tags=["cli_in_memory_pool"],
        )
    except Exception as exc:
        message = str(exc)
        _update_pool_item(
            item_id,
            status="failed",
            progress_pct=100.0,
            stage_key="failed",
            stage_message=message,
            error_message=message,
            result_json={"symbol_pool": task.symbol_pool, "error_message": message, "mode": "in_memory"},
        )
        progress.finish(task_handle, message=f"{task.name}: {message}")
        raise

def _execute_symbol_pool_signal_backtest_fast_persist(
    item_id: int,
    *,
    task: SymbolPoolSignalBacktestTaskConfig,
    run_key: str,
    progress: TaskProgress,
    monitor_interval_seconds: float,
    max_workers: int = 8,
) -> None:
    """合约池 fast_persist 通道：内存执行 + 1 事务写 N 个真 BacktestJob。

    与 :func:`_execute_symbol_pool_signal_backtest_in_memory` 的关键差异：

    - 末尾调用 :func:`persist_pool_runs_with_real_jobs` 而不是
      :func:`persist_in_memory_backtest_runs`，为每样本创建独立的
      ``BacktestJob`` + ``BacktestReport``，``/api/backtest-jobs`` 仍能
      按 ``run_key`` 看到这 N 个 job 行（保留可观测性）。
    - 支持 Ctrl-C 取消：通过 ``_CANCEL_REGISTRY`` 注册 event，线程池
      在跑样本前会 ``event.is_set()`` 检查；已 set 时未开始的样本标
      ``status='cancelled'`` 直接返回，不发起回测计算。
    - ``result_json`` 带 ``report_ids`` / ``job_ids`` / ``experiment_id``，
      配合 ``fast_persist`` 标识让前端 / 运维能区分"内存占位 job"与
      "fast_persist 真 job"。
    """

    task_handle = progress.add_task(f"{task.name}: 解析合约池（fast_persist）", total=100.0)
    started_at = time.monotonic()
    cancel_event = _register_cancel_event(run_key)
    cancelled = False

    try:
        # === 内存执行：与 in_memory 同一份流水线，传入 cancel_event ===
        result = _run_pool_in_memory_pipeline(
            task,
            run_key=run_key,
            item_id=item_id,
            progress=progress,
            progress_handle=task_handle,
            started_at=started_at,
            monitor_interval_seconds=monitor_interval_seconds,
            max_workers=max_workers,
            cancel_event=cancel_event,
            pipeline_label="fast_persist",
        )
        cancelled = cancel_event.is_set()
        runs = result.runs
        specs = result.specs
        windows = result.windows
        price_frames = result.price_frames
        missing_symbols = result.missing_symbols
        execution_config = result.execution_config
        stable_hash = result.stable_hash
        entry_event_types = result.entry_event_types
        exit_event_types = result.exit_event_types
        worker_count = result.worker_count
        elapsed = result.elapsed

        success_count = sum(1 for item in runs if item.get("status") == "succeeded")
        failed_count = sum(1 for item in runs if item.get("status") == "failed")
        cancelled_count = sum(1 for item in runs if item.get("status") == "cancelled")
        signal_event_count = sum(int(item.get("signal_event_count") or 0) for item in runs)

        progress.update(task_handle, completed=90.0, description=f"{task.name}: 生成汇总报告")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=90.0,
            stage_key="writing_report",
            stage_message="正在生成池级汇总报告（fast_persist 通道）。",
        )
        runs.sort(key=lambda item: (str(item.get("symbol") or ""), str(item.get("window_label") or "")))

        # === 写本地 HTML 报告：与 in_memory 同 bundle ===
        payload = {
            "report_kind": "symbol_pool_rolling",
            "title": task.name,
            "symbol_pool": task.symbol_pool,
            "pool_name": specs[0].category if specs else task.symbol_pool,
            "signal_key": task.signal_key,
            "signal_parameters": dict(task.signal_parameters or {}),
            "signal_parameter_hash": stable_hash,
            "interval": task.interval,
            "years_total": task.years_total,
            "window_years": task.window_years,
            "step_years": task.step_years,
            "entry_event_types": entry_event_types,
            "exit_event_types": exit_event_types,
            **_execution_report_fields(execution_config),
            "provider": "yahoo",
            "adjustment_kind": "raw",
            "benchmark_keys": list(execution_config.benchmarks),
            "generated_at": datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_seconds": elapsed,
            "runs": runs,
        }
        export_path, payload_path = _resolve_pool_export_target(task)
        artifact_paths, _ = _write_pool_report_bundle(
            payload,
            export_path=export_path,
            payload_path=payload_path,
            fmt=task.export.format,
        )

        # === 末尾 1 事务入 DB：N 个真 BacktestJob + N 个 BacktestReport ===
        from strategy_studio.domains.backtests.persistence import persist_pool_runs_with_real_jobs

        persist_summary = persist_pool_runs_with_real_jobs(
            task_name=task.name,
            run_key=run_key,
            source_label=_symbol_pool_backtest_source_label(),
            source_path=payload_path,
            runs=runs,
            interval=task.interval,
            signal_key=task.signal_key,
            signal_parameters=dict(task.signal_parameters or {}),
            signal_parameter_hash=stable_hash,
            entry_event_types=list(task.entry_event_types or []),
            exit_event_types=list(task.exit_event_types or []),
            execution_summary=_execution_report_fields(execution_config),
            symbol_pool_key=task.symbol_pool,
            task_run_item_id=item_id,
            extra_tags=["cli_fast_persist"],
        )

        final_status = "cancelled" if cancelled else "succeeded"
        stage_msg = (
            f"池级汇总报告（fast_persist）已导出：{payload_path}（耗时 {elapsed}s，"
            f"成功 {success_count}，失败 {failed_count}，取消 {cancelled_count}，"
            f"入 DB {persist_summary.get('persisted', 0)} 份）"
        )
        if cancelled:
            stage_msg = (
                f"池级汇总报告（fast_persist，已取消）已导出：{payload_path}"
                f"（耗时 {elapsed}s，成功 {success_count}，"
                f"已写 DB {persist_summary.get('persisted', 0)} 份，"
                f"取消 {cancelled_count} 份未入库）"
            )
        _update_pool_item(
            item_id,
            status=final_status,
            progress_pct=100.0,
            stage_key=final_status,
            stage_message=stage_msg,
            result_json=_build_pool_fast_persist_result_json(
                payload=payload,
                runs=runs,
                success_count=success_count,
                failed_count=failed_count,
                cancelled_count=cancelled_count,
                signal_event_count=signal_event_count,
                payload_path=payload_path,
                artifact_paths=artifact_paths,
                worker_count=worker_count,
                price_frames=price_frames,
                missing_symbols=missing_symbols,
                persist_summary=persist_summary,
            ),
            export_path=payload_path,
        )
        progress.finish(
            task_handle,
            message=f"{task.name}: fast_persist 完成 {success_count}/{len(runs)} 样本，耗时 {elapsed}s",
        )
        if cancelled:
            progress.print(
                f"合约池 fast_persist 已取消: pool={task.symbol_pool} "
                f"成功 {success_count}，失败 {failed_count}，取消 {cancelled_count}，"
                f"已写 DB {persist_summary.get('persisted', 0)} 份，报告 {payload_path}"
            )
        else:
            progress.print(
                f"合约池 fast_persist 完成: pool={task.symbol_pool} "
                f"样本 {len(runs)}（成功 {success_count}，失败 {failed_count}），"
                f"线程 {worker_count}，耗时 {elapsed:.1f}s，"
                f"入 DB {persist_summary.get('persisted', 0)} 份，报告 {payload_path}"
            )
            if failed_count:
                progress.print("合约池 fast_persist 存在失败样本，请查看报告失败明细。")
    except Exception as exc:
        message = str(exc)
        _update_pool_item(
            item_id,
            status="failed",
            progress_pct=100.0,
            stage_key="failed",
            stage_message=message,
            error_message=message,
            result_json={
                "symbol_pool": task.symbol_pool,
                "error_message": message,
                "mode": "fast_persist",
            },
        )
        progress.finish(task_handle, message=f"{task.name}: {message}")
        raise
    finally:
        _unregister_cancel_event(run_key)
