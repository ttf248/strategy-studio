"""合约池内存计算流水线。"""
from __future__ import annotations

from strategy_studio.application.tasks.backtest_inputs import (
    _build_rolling_windows,
    _enqueue_pool_download,
    _load_symbol_pool_specs,
    _pool_symbols_missing_klines,
    _resolve_signal_trade_event_types,
)
from strategy_studio.application.tasks.memory_samples import (
    _bulk_load_pool_data,
    _run_in_memory_sample_thread,
    _thread_local,
)
from strategy_studio.application.tasks.backtest_cache import (
    _pool_cache_dir,
    _try_load_pool_cache,
    _write_pool_cache,
)
from strategy_studio.application.tasks.job_status import _update_pool_item, _wait_pool_download_job
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any
from loguru import logger
from strategy_studio.application.tasks.models import SymbolPoolSignalBacktestTaskConfig
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.domains.signals.calculation import normalize_signal_parameters
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.core.settings import build_execution_config

@dataclass(frozen=True, slots=True)
class _PoolPipelineResult:
    """合约池内存流水线的执行产出，供 caller 渲染报告 + 持久化。

    - ``runs``：每样本 run dict 列表（与 ``in_memory`` / ``fast_persist``
      两条 caller 路径共用同一份 schema：``status`` / ``symbol`` / ``name`` /
      ``window_label`` / ``validation_start`` / ``validation_end`` /
      ``equity_curve`` / ``trades`` / ``events`` / ``benchmarks`` / 指标字段）；
    - ``specs`` / ``windows``：池成员与滚动窗口元数据，用于报告渲染；
    - ``price_frames`` / ``missing_symbols``：预加载的 K 线快照与缺失标的，
      写到 ``task_run_item.result_json`` 给运维 / 前端观测；
    - ``execution_config`` / ``parameters`` / ``stable_hash`` / 事件类型：
      持久化 helper 落库时需要的执行口径与信号指纹；
    - ``started_at`` / ``elapsed``：耗时统计（caller 传 ``started_at``
      进来、流水线结束时算 ``elapsed``，让 caller 报"汇总报告耗时"口径一致）；
    - ``total_samples`` / ``worker_count`` / ``kline_coverage``：进度汇总字段。
    """

    runs: list[dict[str, object]]
    specs: list
    windows: list[dict[str, str]]
    price_frames: dict
    missing_symbols: list[str]
    execution_config: Any
    parameters: dict[str, object]
    stable_hash: str
    entry_event_types: list[str]
    exit_event_types: list[str]
    started_at: float
    elapsed: float
    total_samples: int
    kline_coverage: int
    worker_count: int

def _run_pool_in_memory_pipeline(
    task: SymbolPoolSignalBacktestTaskConfig,
    *,
    run_key: str,
    item_id: int,
    progress: TaskProgress,
    progress_handle: Any,
    started_at: float,
    monitor_interval_seconds: float,
    max_workers: int = 8,
    cancel_event: threading.Event | None = None,
    pipeline_label: str = "in_memory",
) -> _PoolPipelineResult:
    """合约池内存执行入口：预加载 K 线 + 线程池跑 (标的 × 窗口) 组合。

    抽出这一步是为了让
    :func:`_execute_symbol_pool_signal_backtest_in_memory`（末尾走占位
    BacktestJob 批写）与 :func:`_execute_symbol_pool_signal_backtest_fast_persist`
    （末尾走 N 个真 BacktestJob 批写）共用同一份"内存执行"链路，只在末尾持久化
    分支上分叉。

    ``progress_handle`` 由 caller 通过 :func:`progress.add_task` 预创建；
    ``started_at`` 由 caller 传进来；``cancel_event`` 默认 ``None``，传
    ``threading.Event`` 时每个线程在跑样本前会检查一次：若已 set，样本标
    ``status='cancelled'`` 并直接返回，caller 据此决定是否把整批标
    ``cancelled`` 状态（见 fast_persist 路径）。
    """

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

    _update_pool_item(
        item_id,
        status="running",
        progress_pct=2.0,
        stage_key="resolved_pool",
        stage_message=f"已解析 {len(specs)} 个成分股、{len(windows)} 个滚动窗口。",
        result_json={
            "symbol_pool": task.symbol_pool,
            "symbol_count": len(specs),
            "window_count": len(windows),
            "mode": pipeline_label,
        },
    )
    progress.update(progress_handle, completed=2.0, description=f"{task.name}: 已解析 {len(specs)} 个成分股")

    if task.download:
        missing_klines = _pool_symbols_missing_klines(specs, task.interval)
        download_job_id = _enqueue_pool_download(task, run_key=run_key, task_run_item_id=item_id)
        progress.print(
            f"合约池行情与信号任务已入队: pool={task.symbol_pool} job_id={download_job_id} "
            f"（库内无K线 {len(missing_klines)} 个；今日已下载标的仅跳过K线下载，继续重算信号）"
        )
        _wait_pool_download_job(
            item_id,
            download_job_id=download_job_id,
            task_name=task.name,
            task_handle=progress_handle,
            progress=progress,
            monitor_interval_seconds=monitor_interval_seconds,
        )

    # === 一次性加载所有 K 线 + 信号事件到内存 ===
    progress.update(progress_handle, completed=25.0, description=f"{task.name}: 预加载 {len(specs)} 个标的的 K 线")
    _update_pool_item(
        item_id,
        status="running",
        progress_pct=25.0,
        stage_key="loading_market_data",
        stage_message=f"开始预加载 {len(specs)} 个标的的 K 线与信号事件。",
    )
    cache_dir = _pool_cache_dir(task)
    if task.cache_payload:
        cached = _try_load_pool_cache(cache_dir, task, specs)
        if cached is not None:
            price_frames, signal_events_by_symbol, missing_symbols = cached
            progress.print(
                f"合约池缓存命中: pool={task.symbol_pool} "
                f"覆盖 {len(price_frames)} 个标的，缺口 {len(missing_symbols)} 个"
            )
        else:
            price_frames, signal_events_by_symbol, missing_symbols = _bulk_load_pool_data(task, specs, progress=progress)
            _write_pool_cache(cache_dir, task, specs, price_frames, signal_events_by_symbol)
    else:
        price_frames, signal_events_by_symbol, missing_symbols = _bulk_load_pool_data(task, specs, progress=progress)

    if missing_symbols:
        preview = ", ".join(missing_symbols[:5])
        progress.print(
            f"合约池 K 线缺失: pool={task.symbol_pool} "
            f"缺失 {len(missing_symbols)} 个，例如 {preview}"
        )

    if not price_frames:
        raise RuntimeError(f"合约池 {task.symbol_pool} 没有可用 K 线，请先执行 download。")

    # === 在 CLI 进程内多进程跑所有 (标的 × 窗口) 组合 ===
    parameters = normalize_signal_parameters(task.signal_key, dict(task.signal_parameters or {}))
    stable_hash = parameter_hash(parameters)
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
    # 内存通道快路径：未指定入场 / 出场事件类型时，可以安全地把 stop_loss_pct
    # 置 0，让回测引擎走 numpy 一次性计算权益曲线，绕开逐行 Python 循环。
    # 此时根本没有持仓，停损阈值没有意义；这么处理对结果没有影响。
    if not entry_event_types and not exit_event_types:
        from dataclasses import replace as _dc_replace

        execution_config = _dc_replace(execution_config, stop_loss_pct=0)

    progress.update(progress_handle, completed=40.0, description=f"{task.name}: 准备执行 {total_samples} 个样本")
    _update_pool_item(
        item_id,
        status="running",
        progress_pct=40.0,
        stage_key="running_backtests",
        stage_message=f"开始执行 {total_samples} 个 (标的 × 窗口) 样本（线程池 {max_workers}）。",
        result_json={
            "symbol_pool": task.symbol_pool,
            "symbol_count": len(specs),
            "window_count": len(windows),
            "mode": pipeline_label,
            "in_memory_workers": max_workers,
            "in_memory_kline_coverage": len(price_frames),
            "in_memory_missing_symbols": len(missing_symbols),
        },
    )

    runs: list[dict[str, object]] = []
    worker_count = max(1, int(max_workers or 1))
    # 进度心跳线程
    progress_stop_event = threading.Event()
    progress_thread: threading.Thread | None = None
    last_completed = 0

    def _flush_progress():
        nonlocal last_completed
        completed = len(runs)
        if completed == last_completed:
            return
        last_completed = completed
        succeeded = sum(1 for item in runs if item.get("status") == "succeeded")
        failed = sum(1 for item in runs if item.get("status") == "failed")
        cancelled = sum(1 for item in runs if item.get("status") == "cancelled")
        percent = 40.0 + (completed / total_samples * 50.0) if total_samples else 90.0
        try:
            _update_pool_item(
                item_id,
                status="running",
                progress_pct=round(percent, 1),
                stage_key="running_backtests",
                stage_message=(
                    f"回测执行中：完成 {completed}/{total_samples}，"
                    f"成功 {succeeded}，失败 {failed}，取消 {cancelled}"
                ),
            )
        except Exception as exc:
            logger.debug("内存通道进度回写失败: {}", exc)
        progress.update(
            progress_handle,
            completed=round(percent, 1),
            description=(
                f"{task.name}: 完成 {completed}/{total_samples}"
                f"（成功 {succeeded}，失败 {failed}，取消 {cancelled}）"
            ),
        )

    def _heartbeat_loop():
        while not progress_stop_event.wait(min(2.0, max(0.5, monitor_interval_seconds))):
            try:
                _flush_progress()
            except Exception:
                pass

    progress_thread = threading.Thread(target=_heartbeat_loop, name=f"{pipeline_label}-progress", daemon=True)
    progress_thread.start()

    try:
        # 选用 ThreadPoolExecutor 是因为：
        # 1. spawn 启动 + 1800 次 pickle 大块 K 线在 Windows 上太慢（曾实测
        #    csi_300 一次任务从 71s 退化到 558s），多进程不适合大对象共享。
        # 2. 信号回测主循环持 GIL，但通过 :func:`_run_in_memory_sample_thread`
        #    让每个线程复用本地 session、关闭多余 DB IO，单样本耗时已经压到 25ms 以内。
        futures = []
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix=f"{pipeline_label}-backtest") as pool:
            for spec in specs:
                spec_payload = {"symbol": str(spec.symbol), "name": spec.name}
                for window in windows:
                    if cancel_event is not None and cancel_event.is_set():
                        # Ctrl-C 触发后：未开始的样本全部打 cancelled 占位，
                        # 已 submit 的 future 仍跑完（让资源回收干净），但 caller
                        # 在外层按 status 过滤不再持久化 / 写报告。
                        runs.append(
                            {
                                "symbol": str(spec.symbol).upper(),
                                "name": spec.name,
                                "window_label": str(window["label"]),
                                "validation_start": window["start"],
                                "validation_end": window["end"],
                                "status": "cancelled",
                                "error_message": "用户取消，未开始回测。",
                                "report_id": None,
                            }
                        )
                        continue
                    futures.append(
                        (
                            spec,
                            window,
                            pool.submit(
                                _run_in_memory_sample_thread,
                                spec_payload,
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
                                cancel_event=cancel_event,
                            ),
                        )
                    )
            for spec, window, future in futures:
                runs.append(future.result())
                if len(runs) % 20 == 0 or len(runs) == total_samples:
                    _flush_progress()
    finally:
        progress_stop_event.set()
        if progress_thread is not None:
            progress_thread.join(timeout=3.0)
        # 关闭每个线程复用的 session，避免连接泄漏。
        for thread in threading.enumerate():
            thread_session = getattr(thread, "_thread_local", None) if hasattr(thread, "_thread_local") else None
            if thread_session is not None:
                try:
                    thread_session.close()
                except Exception:
                    pass
        thread_session = getattr(_thread_local, "session", None)
        if thread_session is not None:
            try:
                thread_session.close()
            except Exception:
                pass

    elapsed = round(time.monotonic() - started_at, 3)
    return _PoolPipelineResult(
        runs=runs,
        specs=specs,
        windows=windows,
        price_frames=price_frames,
        missing_symbols=missing_symbols,
        execution_config=execution_config,
        parameters=parameters,
        stable_hash=stable_hash,
        entry_event_types=entry_event_types,
        exit_event_types=exit_event_types,
        started_at=started_at,
        elapsed=elapsed,
        total_samples=total_samples,
        kline_coverage=len(price_frames),
        worker_count=worker_count,
    )
