"""单标的滚动内存研究编排。"""
from __future__ import annotations

from strategy_studio.application.tasks.backtest_inputs import (
    _build_rolling_windows,
    _pool_download_done_today,
    _resolve_signal_trade_event_types,
)
from strategy_studio.application.tasks.memory_samples import _pool_equity_curve_payload_from_signal_run
from strategy_studio.application.tasks.backtest_results import (
    _execution_report_fields,
    _extract_benchmark_summary_columns,
    _extract_signal_metrics,
    _runs_for_db_storage,
)
from strategy_studio.application.tasks.backtest_cache import (
    _try_load_single_symbol_cache,
    _write_single_symbol_cache,
)
from strategy_studio.application.tasks.job_status import _update_pool_item
from strategy_studio.application.tasks.report_exports import (
    _price_frame_to_bars,
    _resolve_in_memory_single_rolling_export_target,
    _write_pool_report_bundle,
)
import time
from dataclasses import dataclass
from datetime import UTC, datetime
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

def _single_signal_rolling_enabled(task: SignalBacktestTaskConfig) -> bool:
    return bool(task.years_total and task.window_years and task.step_years)

def _execute_signal_backtest_rolling_in_memory(
    item_id: int,
    *,
    task: SignalBacktestTaskConfig,
    run_key: str,
    progress: TaskProgress,
) -> None:
    """单合约滚动窗口回测：一个标的 × 多个窗口，输出横截面汇总报告包。"""

    task_handle = progress.add_task(f"{task.name}: 解析滚动窗口（内存通道）", total=100.0)
    started_at = time.monotonic()
    parameters = normalize_signal_parameters(task.signal_key, dict(task.signal_parameters or {}))
    stable_hash = parameter_hash(parameters)
    entry_event_types, exit_event_types = _resolve_signal_trade_event_types(
        task.signal_key,
        entry_event_types=task.entry_event_types,
        exit_event_types=task.exit_event_types,
    )

    try:
        if task.export.format == "pdf":
            raise RuntimeError("单合约滚动窗口汇总暂不支持 pdf，请使用 html、svg 或 csv。")
        windows = _build_rolling_windows(
            years_total=int(task.years_total or 10),
            window_years=int(task.window_years or 5),
            step_years=int(task.step_years or 1),
            end_date_text=task.end_date,
        )
        if not windows:
            raise RuntimeError("单合约滚动窗口配置没有生成可回测窗口。")

        _update_pool_item(
            item_id,
            status="running",
            progress_pct=2.0,
            stage_key="resolved_task",
            stage_message=f"已解析单合约滚动回测：{task.symbol}，{len(windows)} 个窗口。",
            result_json={
                "symbol": task.symbol,
                "signal_key": task.signal_key,
                "window_count": len(windows),
                "mode": "in_memory_rolling",
            },
        )
        progress.update(task_handle, completed=2.0, description=f"{task.name}: 已解析 {len(windows)} 个窗口")

        if not _pool_download_done_today([_SyntheticSymbolSpec(symbol=task.symbol, name=task.symbol)]):
            progress.print(
                f"单合约 symbol={task.symbol} 今日 Yahoo 水位不完整，"
                "若 K 线缺失请先执行 instrument_pipeline。"
            )

        progress.update(task_handle, completed=25.0, description=f"{task.name}: 预加载 K 线与信号事件")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=25.0,
            stage_key="loading_market_data",
            stage_message="正在从数据库预加载 K 线与信号事件。",
        )

        cached = _try_load_single_symbol_cache(task) if task.cache_payload else None
        snapshot = cached["snapshot"] if cached is not None else None
        from strategy_studio.persistence.session import open_session

        session = open_session()
        try:
            if snapshot is None:
                snapshot = load_backtest_price_frame_from_database(session, task.symbol, task.interval)
                if snapshot is None or snapshot.frame.empty:
                    raise RuntimeError(f"数据库中找不到 {task.symbol}/{task.interval} 的可用 K 线，请先执行 download。")
                if task.cache_payload:
                    _write_single_symbol_cache(task, snapshot=snapshot, events=[])

            preloaded_events = list_signal_events(
                session,
                series_id=int(snapshot.series_id),
                signal_key=task.signal_key,
                parameter_hash_value=stable_hash,
                limit=20000,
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
            if not entry_event_types and not exit_event_types:
                from dataclasses import replace as _dc_replace

                execution_config = _dc_replace(execution_config, stop_loss_pct=0)

            runs: list[dict[str, object]] = []
            total = len(windows)
            for index, window in enumerate(windows, start=1):
                percent = 30.0 + (index - 1) / max(total, 1) * 55.0
                progress.update(task_handle, completed=round(percent, 1), description=f"{task.name}: 回测窗口 {index}/{total}")
                clipped_frame, _ = _clip_price_frame_to_validation_window(
                    snapshot.frame,
                    validation_start=window["start"],
                    validation_end=window["end"],
                    lookback_days=task.lookback_days,
                    interval=task.interval,
                    backtest_mode="signal",
                )
                try:
                    signal_run = run_signal_event_backtest(
                        session=session,
                        price_frame=clipped_frame,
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
                    from strategy_studio.domains.signals.benchmarks import run_all_benchmarks

                    benchmarks = run_all_benchmarks(
                        clipped_frame,
                        execution_config=execution_config,
                        benchmark_keys=execution_config.benchmarks,
                    )
                    # 把策略引擎原始 trades DataFrame 翻译成报告层可直接消费的 list-of-dict。
                    # 单合约滚动报告需要 trades 画 K 线买卖点 + 每笔交易后回撤 vs 夏普 双轴图。
                    trades_df = signal_run.get("trades")
                    trades: list[dict[str, object]] = []
                    if isinstance(trades_df, pd.DataFrame) and not trades_df.empty:
                        synthetic_run_result = {
                            "trades": trades_df,
                            "equity_curve": signal_run.get("equity_curve"),
                            "summary": dict(signal_run.get("summary") or {}),
                        }
                        for row in _build_trade_rows(synthetic_run_result):
                            trades.append(_to_jsonable(row))
                    runs.append(
                        {
                            "symbol": task.symbol.upper(),
                            "name": task.symbol.upper(),
                            "window_label": window["label"],
                            "validation_start": window["start"],
                            "validation_end": window["end"],
                            "status": "succeeded",
                            "report_id": None,
                            "equity_curve": _pool_equity_curve_payload_from_signal_run(signal_run),
                            "price_bars": _price_frame_to_bars(clipped_frame),
                            "trades": trades,
                            "events": signal_run.get("events"),
                            "benchmarks": benchmarks,
                            "entry_event_types": list(entry_event_types),
                            "exit_event_types": list(exit_event_types),
                            **_execution_report_fields(execution_config),
                            **_extract_signal_metrics(signal_run),
                            **_extract_benchmark_summary_columns(
                                benchmarks,
                                benchmark_keys=execution_config.benchmarks,
                            ),
                        }
                    )
                except Exception as exc:
                    runs.append(
                        {
                            "symbol": task.symbol.upper(),
                            "name": task.symbol.upper(),
                            "window_label": window["label"],
                            "validation_start": window["start"],
                            "validation_end": window["end"],
                            "status": "failed",
                            "error_message": str(exc)[:500],
                            "report_id": None,
                        }
                    )
                if index % 2 == 0 or index == total:
                    succeeded = sum(1 for item in runs if item.get("status") == "succeeded")
                    failed = len(runs) - succeeded
                    _update_pool_item(
                        item_id,
                        status="running",
                        progress_pct=round(30.0 + index / max(total, 1) * 55.0, 1),
                        stage_key="running_backtests",
                        stage_message=f"单合约滚动回测中：完成 {index}/{total}，成功 {succeeded}，失败 {failed}",
                    )
        finally:
            try:
                session.close()
            except Exception:
                pass

        progress.update(task_handle, completed=90.0, description=f"{task.name}: 生成滚动汇总报告")
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=90.0,
            stage_key="writing_report",
            stage_message="正在生成单合约滚动窗口汇总报告。",
        )
        runs.sort(key=lambda item: str(item.get("window_label") or ""))
        success_count = sum(1 for item in runs if item.get("status") == "succeeded")
        failed_count = len(runs) - success_count
        elapsed = round(time.monotonic() - started_at, 3)
        payload = {
            "report_kind": "single_symbol_rolling",
            "title": task.name,
            "symbol_pool": task.symbol.upper(),
            "pool_name": f"{task.symbol.upper()} 单合约滚动窗口",
            "signal_key": task.signal_key,
            "signal_parameters": parameters,
            "signal_parameter_hash": stable_hash,
            "interval": task.interval,
            "years_total": task.years_total,
            "window_years": task.window_years,
            "step_years": task.step_years,
            "entry_event_types": entry_event_types,
            "exit_event_types": exit_event_types,
            **_execution_report_fields(execution_config),
            "provider": getattr(snapshot, "provider_key", "yahoo"),
            "adjustment_kind": getattr(snapshot, "adjustment_kind", "raw"),
            "data_source": getattr(snapshot, "source_label", ""),
            "kline_rows": int(len(snapshot.frame)),
            "preloaded_signal_events": int(len(preloaded_events)),
            "benchmark_keys": list(execution_config.benchmarks),
            "generated_at": datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "elapsed_seconds": elapsed,
            "runs": runs,
        }
        export_path, payload_path = _resolve_in_memory_single_rolling_export_target(task)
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
            stage_message=f"单合约滚动汇总报告已导出：{payload_path}（耗时 {elapsed}s）",
            result_json={
                **payload,
                "runs": _runs_for_db_storage(runs),
                "total_runs": len(runs),
                "success_runs": success_count,
                "failed_runs": failed_count,
                "signal_events": sum(int(item.get("signal_event_count") or 0) for item in runs),
                "export_path": payload_path,
                "export_paths": list(artifact_paths.values()),
                "artifact_paths": artifact_paths,
                "mode": "in_memory_rolling",
                "data_source": getattr(snapshot, "source_label", ""),
                "kline_rows": int(len(snapshot.frame)),
                "preloaded_signal_events": int(len(preloaded_events)),
            },
            export_path=payload_path,
        )
        progress.finish(task_handle, message=f"{task.name}: 滚动窗口完成 {success_count}/{len(runs)} 样本，报告 {payload_path}")
        progress.print(
            f"单合约滚动窗口完成: symbol={task.symbol} 样本 {len(runs)}（成功 {success_count}，失败 {failed_count}），"
            f"耗时 {elapsed:.1f}s，报告 {payload_path}"
        )
        # 子任务 3：CLI 跑完顺手入 DB。runs 里已带 trades / equity_curve
        # list-of-dict（上方循环内已翻译），直接交给持久化 helper。
        from strategy_studio.domains.backtests.persistence import persist_in_memory_backtest_runs

        persist_in_memory_backtest_runs(
            task_name=task.name,
            run_key=run_key,
            source_label=getattr(snapshot, "source_label", ""),
            source_path=payload_path,
            runs=runs,
            interval=task.interval,
            signal_key=task.signal_key,
            signal_parameters=parameters,
            signal_parameter_hash=stable_hash,
            entry_event_types=list(task.entry_event_types or []),
            exit_event_types=list(task.exit_event_types or []),
            execution_summary=_execution_report_fields(execution_config),
            symbol_pool_key=task.symbol.upper(),
            extra_tags=["cli_in_memory_rolling"],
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
            result_json={"symbol": task.symbol, "error_message": message, "mode": "in_memory_rolling"},
        )
        progress.finish(task_handle, message=f"{task.name}: {message}")
        raise

@dataclass(frozen=True, slots=True)
class _SyntheticSymbolSpec:
    """最小占位的 SymbolSpec，让 _pool_download_done_today 可以接收单 symbol。"""

    symbol: str
    name: str

    @property
    def category(self) -> str:
        return "single"
