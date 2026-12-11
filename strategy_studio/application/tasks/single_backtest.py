"""单标的直跑与内存回测编排。"""
from __future__ import annotations

from strategy_studio.application.tasks.single_rolling import (
    _SyntheticSymbolSpec,
    _execute_signal_backtest_rolling_in_memory,
    _single_signal_rolling_enabled,
)
from strategy_studio.application.tasks.backtest_inputs import (
    _pool_download_done_today,
    _resolve_signal_trade_event_types,
)
from strategy_studio.application.tasks.memory_samples import _pool_equity_curve_payload_from_signal_run
from strategy_studio.application.tasks.backtest_results import _build_in_memory_report_payload
from strategy_studio.application.tasks.backtest_cache import (
    _try_load_single_symbol_cache,
    _write_single_symbol_cache,
)
from strategy_studio.application.tasks.job_status import _update_pool_item
from strategy_studio.application.tasks.report_exports import (
    _resolve_direct_single_export_target,
    _resolve_in_memory_single_export_target,
    _write_single_report_bundle,
)
import time
from dataclasses import asdict
import pandas as pd
from strategy_studio.application.tasks.models import SignalBacktestTaskConfig
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.domains.backtests.execution import _clip_price_frame_to_validation_window
from strategy_studio.domains.backtests.report_payload import _build_trade_rows, _to_jsonable
from strategy_studio.persistence.repositories.market_data import load_backtest_price_frame_from_database
from strategy_studio.persistence.repositories.signals import list_signal_events
from strategy_studio.domains.signals.calculation import normalize_signal_parameters
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.core.settings import build_execution_config
from strategy_studio.domains.signals.backtest import run_signal_event_backtest

def _execute_direct_signal_backtest(
    task: SignalBacktestTaskConfig,
    *,
    progress: TaskProgress,
) -> dict[str, object]:
    parameters = normalize_signal_parameters(task.signal_key, dict(task.signal_parameters or {}))
    entry_event_types, exit_event_types = _resolve_signal_trade_event_types(
        task.signal_key,
        entry_event_types=task.entry_event_types,
        exit_event_types=task.exit_event_types,
    )
    stable_hash = parameter_hash(parameters)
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
    if not entry_event_types and not exit_event_types:
        from dataclasses import replace as _dc_replace

        execution_config = _dc_replace(execution_config, stop_loss_pct=0)

    from strategy_studio.persistence.session import open_session

    progress.print(f"{task.name}: 直接执行单合约回测 {task.symbol}/{task.interval}")
    session = open_session()
    try:
        snapshot = load_backtest_price_frame_from_database(session, task.symbol, task.interval)
        if snapshot is None or snapshot.frame.empty:
            raise RuntimeError(f"数据库中找不到 {task.symbol}/{task.interval} 的可用 K 线，请先执行行情更新。")
        clipped_frame, resolved_validation_end = _clip_price_frame_to_validation_window(
            snapshot.frame,
            validation_start=task.validation_start,
            validation_end=task.validation_end,
            lookback_days=task.lookback_days,
            interval=task.interval,
            backtest_mode="signal",
        )
        from dataclasses import replace as _dc_replace

        snapshot = _dc_replace(snapshot, frame=clipped_frame)
        preloaded_events = list_signal_events(
            session,
            series_id=int(snapshot.series_id),
            signal_key=task.signal_key,
            parameter_hash_value=stable_hash,
            limit=20000,
        )
        signal_run = run_signal_event_backtest(
            session=session,
            price_frame=snapshot.frame,
            series_id=int(snapshot.series_id),
            symbol=task.symbol,
            interval=task.interval,
            signal_key=task.signal_key,
            signal_parameters=parameters,
            entry_event_types=entry_event_types,
            exit_event_types=exit_event_types,
            execution_config=execution_config,
            preloaded_events=preloaded_events,
        )
    finally:
        try:
            session.close()
        except Exception:
            pass

    from strategy_studio.domains.signals.benchmarks import run_all_benchmarks

    benchmarks = run_all_benchmarks(
        snapshot.frame,
        execution_config=execution_config,
        benchmark_keys=execution_config.benchmarks,
    )
    report_payload = _build_in_memory_report_payload(
        task=task,
        signal_run=signal_run,
        snapshot=snapshot,
        validation_end=resolved_validation_end,
        execution_config=execution_config,
        stable_hash=stable_hash,
        entry_event_types=entry_event_types,
        exit_event_types=exit_event_types,
        benchmarks=benchmarks,
    )
    export_path, payload_path = _resolve_direct_single_export_target(task)
    artifact_paths, _ = _write_single_report_bundle(
        report_payload,
        export_path=export_path,
        payload_path=payload_path,
        fmt="html",
        include_sidecars=False,
    )
    progress.print(f"{task.name}: 静态 HTML 报告已导出：{payload_path}")
    return {
        "status": "succeeded",
        "symbol": task.symbol,
        "signal_key": task.signal_key,
        "signal_events": int(len(preloaded_events)),
        "kline_rows": int(len(snapshot.frame)),
        "export_path": payload_path,
        "export_paths": list(artifact_paths.values()),
        "artifact_paths": artifact_paths,
    }

def _execute_signal_backtest_in_memory(
    item_id: int,
    *,
    task: SignalBacktestTaskConfig,
    run_key: str,
    progress: TaskProgress,
) -> None:
    """单合约 signal_backtest 的内存快速通道。

    与合约池的 :func:`_execute_symbol_pool_signal_backtest_in_memory` 同构：
    一次性预加载 K 线 + 信号事件 → 复用 ``preloaded_events`` 跑
    :func:`run_signal_event_backtest` → 不写 BacktestReport，
    把渲染好的报告直接落到 ``task.export.path``。单合约场景因为只有一个样本，
    不需要 ThreadPoolExecutor；用 ``open_session()`` 一次性直跑。
    """

    if _single_signal_rolling_enabled(task):
        _execute_signal_backtest_rolling_in_memory(
            item_id,
            task=task,
            run_key=run_key,
            progress=progress,
        )
        return

    task_handle = progress.add_task(f"{task.name}: 解析（内存通道）", total=100.0)
    started_at = time.monotonic()
    parameters = normalize_signal_parameters(task.signal_key, dict(task.signal_parameters or {}))
    entry_event_types, exit_event_types = _resolve_signal_trade_event_types(
        task.signal_key,
        entry_event_types=task.entry_event_types,
        exit_event_types=task.exit_event_types,
    )
    stable_hash = parameter_hash(parameters)
    spec = _SyntheticSymbolSpec(symbol=task.symbol, name=task.symbol)
    specs = [spec]

    try:
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=2.0,
            stage_key="resolved_task",
            stage_message=f"已解析单合约：{task.symbol}（{task.interval} / {task.signal_key}）。",
            result_json={"symbol": task.symbol, "signal_key": task.signal_key, "mode": "in_memory"},
        )
        progress.update(task_handle, completed=2.0, description=f"{task.name}: 已解析 {task.symbol}")

        # 注意：单合约 signal_backtest 任务本身不带 download 字段，
        # K 线齐备性由前面的 instrument_pipeline 任务保证。这里只做
        # watermark 自检：水位不完整时给用户一个明确提示，由其自己
        # 在 YAML 里拆出一个 instrument_pipeline 任务来补数据。
        if not _pool_download_done_today(specs):
            progress.print(
                f"单合约 symbol={task.symbol} 今日 Yahoo 水位不完整，"
                f"若 K 线缺失请在前面追加一个 instrument_pipeline 任务。"
            )

        progress.update(task_handle, completed=30.0, description=f"{task.name}: 预加载 K 线与信号事件")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=30.0,
            stage_key="loading_market_data",
            stage_message="正在从数据库预加载 K 线与信号事件。",
        )

        cached = _try_load_single_symbol_cache(task) if task.cache_payload else None
        if cached is not None:
            snapshot = cached["snapshot"]
            progress.print(
                f"单合约 K 线缓存命中: symbol={task.symbol} K线 {len(snapshot.frame)} 条，"
                "信号事件按需从 DB 重读。"
            )
        else:
            snapshot = None  # 留给下面统一的 session 里读

        # 复用合约池的窗口裁剪逻辑（按 validation_start/validation_end/lookback_days 切）。
        if snapshot is not None:
            clipped_frame, resolved_validation_end = _clip_price_frame_to_validation_window(
                snapshot.frame,
                validation_start=task.validation_start,
                validation_end=task.validation_end,
                lookback_days=task.lookback_days,
                interval=task.interval,
                backtest_mode="signal",
            )
            from dataclasses import replace as _dc_replace
            snapshot = _dc_replace(snapshot, frame=clipped_frame)

        progress.update(task_handle, completed=50.0, description=f"{task.name}: 执行回测")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=50.0,
            stage_key="running_research",
            stage_message="正在 CLI 进程内执行信号事件回测。",
        )

        # 内存通道快路径：未指定入场 / 出场事件类型时把 stop_loss_pct 置 0，
        # 让回测引擎走 numpy 一次性生成权益曲线。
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
        if not entry_event_types and not exit_event_types:
            from dataclasses import replace as _dc_replace

            execution_config = _dc_replace(execution_config, stop_loss_pct=0)

        # 把"读 K 线 + 读事件 + 跑回测"放在同一个 session 里，
        # 避免事件对象 detached 后访问 bar_time 触发 lazy refresh 报错。
        from strategy_studio.persistence.session import open_session

        session = open_session()
        try:
            if snapshot is None:
                snapshot = load_backtest_price_frame_from_database(
                    session, task.symbol, task.interval
                )
                if snapshot is None or snapshot.frame.empty:
                    raise RuntimeError(
                        f"数据库中找不到 {task.symbol}/{task.interval} 的可用 K 线，请先执行 download。"
                    )
                if task.cache_payload:
                    # 事件对象是 ORM 实例，不能直接 pickle；缓存里只放 K 线快照，
                    # 事件在 cache hit 时按需重读。
                    _write_single_symbol_cache(task, snapshot=snapshot, events=[])
                # 缓存只覆盖 K 线，重新做窗口裁剪。
                clipped_frame, resolved_validation_end = _clip_price_frame_to_validation_window(
                    snapshot.frame,
                    validation_start=task.validation_start,
                    validation_end=task.validation_end,
                    lookback_days=task.lookback_days,
                    interval=task.interval,
                    backtest_mode="signal",
                )
                from dataclasses import replace as _dc_replace
                snapshot = _dc_replace(snapshot, frame=clipped_frame)
            preloaded_events = list_signal_events(
                session,
                series_id=int(snapshot.series_id),
                signal_key=task.signal_key,
                parameter_hash_value=stable_hash,
                limit=20000,
            )
            signal_run = run_signal_event_backtest(
                session=session,
                price_frame=snapshot.frame,
                series_id=int(snapshot.series_id),
                symbol=task.symbol,
                interval=task.interval,
                signal_key=task.signal_key,
                signal_parameters=parameters,
                entry_event_types=entry_event_types,
                exit_event_types=exit_event_types,
                execution_config=execution_config,
                preloaded_events=preloaded_events,
            )
        finally:
            try:
                session.close()
            except Exception:
                pass

        from strategy_studio.domains.signals.benchmarks import run_all_benchmarks

        benchmarks = run_all_benchmarks(
            snapshot.frame,
            execution_config=execution_config,
            benchmark_keys=execution_config.benchmarks,
        )

        progress.update(task_handle, completed=85.0, description=f"{task.name}: 生成报告")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=85.0,
            stage_key="writing_report",
            stage_message="正在生成单合约回测报告（本地 HTML）。",
        )

        # 构造与 fetch_report_detail 一致的 report_payload，供 HTML 渲染器使用。
        best_summary = signal_run["summary"]
        validation_summary = best_summary
        signal_definition = signal_run.get("signal_definition") or {}
        report_payload = _build_in_memory_report_payload(
            task=task,
            signal_run=signal_run,
            snapshot=snapshot,
            validation_end=resolved_validation_end,
            execution_config=execution_config,
            stable_hash=stable_hash,
            entry_event_types=entry_event_types,
            exit_event_types=exit_event_types,
            benchmarks=benchmarks,
        )
        export_path, payload_path = _resolve_in_memory_single_export_target(task)
        artifact_paths, _ = _write_single_report_bundle(
            report_payload,
            export_path=export_path,
            payload_path=payload_path,
            fmt=task.export.format,
        )

        elapsed = round(time.monotonic() - started_at, 3)
        _update_pool_item(
            item_id,
            status="succeeded",
            progress_pct=100.0,
            stage_key="succeeded",
            stage_message=f"单合约报告（内存通道）已导出：{payload_path}（耗时 {elapsed}s）",
            result_json={
                "symbol": task.symbol,
                "signal_key": task.signal_key,
                "summary": best_summary,
                "signal_event_count": signal_run.get("signal_event_count"),
                "signal_parameter_hash": signal_run.get("signal_parameter_hash"),
                "elapsed_seconds": elapsed,
                "export_path": payload_path,
                "export_paths": list(artifact_paths.values()),
                "artifact_paths": artifact_paths,
                "mode": "in_memory",
                "data_source": snapshot.source_label,
                "kline_rows": int(len(snapshot.frame)),
                "signal_events": int(len(preloaded_events)),
            },
            export_path=payload_path,
        )
        progress.finish(
            task_handle,
            message=f"{task.name}: 内存通道完成，耗时 {elapsed}s，报告 {payload_path}",
        )
        progress.print(
            f"单合约内存通道完成: symbol={task.symbol} signal={task.signal_key} "
            f"K线 {len(snapshot.frame)} 条，事件 {len(preloaded_events)} 条，"
            f"耗时 {elapsed:.1f}s，报告 {payload_path}"
        )
        # 子任务 3：CLI 跑完顺手入 DB。本地 HTML 已经导出，这里额外
        # 把结果批量落到 backtest_reports + StrategyExperiment，让前
        # 端 /api/reports 与 /api/report-batches 能直接看到。失败仅记
        # warning，不影响 CLI 主路径的成功状态。
        from strategy_studio.domains.backtests.persistence import persist_in_memory_backtest_runs

        # 单合约场景下：把 trades / equity_curve 翻译成 run dict
        # 形态（与滚动 / 合约池路径一致），让 persist_in_memory helper
        # 不区分三种入口。
        single_run_trades_df = signal_run.get("trades")
        single_trade_rows: list[dict[str, object]] = []
        if isinstance(single_run_trades_df, pd.DataFrame) and not single_run_trades_df.empty:
            synthetic = {
                "trades": single_run_trades_df,
                "equity_curve": signal_run.get("equity_curve"),
                "summary": dict(signal_run.get("summary") or {}),
            }
            for row in _build_trade_rows(synthetic):
                single_trade_rows.append(_to_jsonable(row))
        single_equity_rows: list[dict[str, object]] = _pool_equity_curve_payload_from_signal_run(signal_run)
        single_run_payload = {
            "symbol": task.symbol.upper(),
            "name": task.symbol.upper(),
            "window_label": (
                f"{resolved_validation_end or ''}".strip()
                if not task.validation_start and not task.validation_end
                else f"{task.validation_start or ''}~{task.validation_end or resolved_validation_end or ''}"
            ),
            "validation_start": str(task.validation_start or ""),
            "validation_end": str(task.validation_end or resolved_validation_end or ""),
            "dataset_start": str(snapshot.frame["Date"].min()) if not snapshot.frame.empty else "",
            "dataset_end": str(snapshot.frame["Date"].max()) if not snapshot.frame.empty else "",
            "status": "succeeded",
            "strategy_kind": "signal_event",
            "summary": _to_jsonable(best_summary),
            "equity_curve": single_equity_rows,
            "trades": single_trade_rows,
            "events": signal_run.get("events"),
            "signal_key": task.signal_key,
            "signal_display_name": str(signal_run.get("signal_definition", {}).get("display_name") or task.signal_key),
            "signal_event_count": int(signal_run.get("signal_event_count") or 0),
            "entry_event_types": list(task.entry_event_types or []),
            "exit_event_types": list(task.exit_event_types or []),
        }
        persist_in_memory_backtest_runs(
            task_name=task.name,
            run_key=run_key,
            source_label=getattr(snapshot, "source_label", ""),
            source_path=payload_path,
            runs=[single_run_payload],
            interval=task.interval,
            signal_key=task.signal_key,
            signal_parameters=parameters,
            signal_parameter_hash=stable_hash,
            entry_event_types=list(task.entry_event_types or []),
            exit_event_types=list(task.exit_event_types or []),
            execution_summary=asdict(execution_config),
            extra_tags=["cli_in_memory_single"],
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
            result_json={"symbol": task.symbol, "error_message": message, "mode": "in_memory"},
        )
        progress.finish(task_handle, message=f"{task.name}: {message}")
        raise
