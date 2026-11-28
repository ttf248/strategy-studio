"""队列回测领取、执行、取消检查及结果写入协调。"""
from __future__ import annotations

from strategy_studio.domains.backtests.persistence import (
    _build_database_report_name,
    _derive_validation_metrics_from_run,
    _normalize_artifacts,
    _safe_sync_experiment_run_outcome,
)
from strategy_studio.domains.backtests.job_runtime import _set_job_runtime, _utc_now
from strategy_studio.domains.backtests.summary_cache import invalidate_summary_cache
from strategy_studio.domains.backtests.report_payload import (
    _build_equity_rows,
    _build_event_rows,
    _build_standard_report_metrics,
    _build_trade_rows,
    _normalize_validation_metric_aliases,
    _number_metric,
    _to_jsonable,
)
import os
import pandas as pd
from loguru import logger
from strategy_studio.domains.market_data.adapters.yahoo import is_intraday_interval
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.job_leases import (
    LeaseLostError, TaskLease, current_task_lease, task_lease_scope,
)
from strategy_studio.runtime.cancellation import BacktestCancelled
from strategy_studio.persistence.repositories.backtests import (
    claim_next_queued_job,
    create_backtest_report,
    get_backtest_job,
    mark_job_cancelled,
    mark_job_completed,
    mark_job_failed,
    replace_report_details,
)
from strategy_studio.persistence.repositories.market_data import (
    get_instrument_by_symbol,
    load_backtest_price_frame_from_database,
)
from strategy_studio.domains.signals.backtest import run_signal_event_backtest
from strategy_studio.domains.backtests.requests import (
    BacktestRequest,
    resolve_signal_trade_event_types as _resolve_signal_trade_event_types,
    validate_backtest_interval as _validate_backtest_interval,
)
from strategy_studio.core.settings import build_execution_config
from strategy_studio.core.workflow import run_full_workflow, run_minute_full_workflow

def _resolve_validation_window(
    validation_start: str | None,
    validation_end: str | None,
) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    """把字符串类型的回测验证起止解析为 ``pd.Timestamp``。

    空值返回 ``None``，让上游走"库内最早/最新 K 线"的默认行为；同时校验
    起点不能晚于终点，避免下游按倒置区间切出空样本。
    """

    start_ts: pd.Timestamp | None = None
    end_ts: pd.Timestamp | None = None
    if validation_start:
        start_ts = pd.Timestamp(validation_start)
    if validation_end:
        end_ts = pd.Timestamp(validation_end)
    if start_ts is not None and end_ts is not None and start_ts > end_ts:
        raise ValueError("validation_end 必须不早于 validation_start。")
    return start_ts, end_ts

def _clip_price_frame_to_validation_window(
    price_frame: pd.DataFrame,
    *,
    validation_start: str | None,
    validation_end: str | None,
    lookback_days: int | None,
    interval: str,
    backtest_mode: str = "strategy",
) -> tuple[pd.DataFrame, str | None]:
    """按样本外验证窗口裁剪价格条。

    - 日线策略 + 显式 ``validation_start`` 时，左端额外往前回退
      ``lookback_days + 1``，保证 ``build_sample_window`` 仍有完整样本内区间。
    - 分钟线策略不动左端，``validation_ratio`` 切分保持原状；只把数据上限收紧
      到 ``validation_end``，避免取到超过验证终点的样本。
    - 信号回测按时间窗裁剪两个端点，不区分日线 / 分钟线。
    - 夹紧区间超过库内最新 K 线时，按数据库实际最新时间处理。
    - 测试或旧调用方可能传入非 DataFrame 占位对象，遇到时直接原样返回，避免
      单元测试需要为裁剪逻辑重写整张 mock 数据。
    """

    if not isinstance(price_frame, pd.DataFrame) or price_frame.empty:
        return price_frame, validation_end or None

    start_ts, end_ts = _resolve_validation_window(validation_start, validation_end)
    if start_ts is None and end_ts is None:
        return price_frame, validation_end or None

    # 库内最新 K 线作为右端兜底，避免传进来的 validation_end 超过数据范围。
    latest_bar = price_frame.index.max()
    earliest_bar = price_frame.index.min()

    clipped = price_frame
    if end_ts is not None:
        right_bound = min(end_ts, latest_bar)
        clipped = clipped.loc[clipped.index <= right_bound]
    if backtest_mode == "signal":
        if start_ts is not None:
            clipped = clipped.loc[clipped.index >= start_ts]
    elif is_intraday_interval(interval):
        # 分钟线策略不动左端，避免破坏 validation_ratio 的样本切分。
        pass
    elif start_ts is not None:
        # 日线策略：按显式起点或 lookback 留出样本内。
        buffer_days = (lookback_days or 0) + 1
        left_bound = start_ts - pd.Timedelta(days=buffer_days)
        left_bound = max(left_bound, earliest_bar)
        clipped = clipped.loc[clipped.index >= left_bound]

    if clipped.empty:
        raise ValueError("validation 窗口内没有可用 K 线，请放宽起止日期或同步更多行情。")

    return clipped, validation_end or None

def _resolve_effective_parallelism(
    requested_jobs: int | None,
    max_optimization_workers: int | None = None,
    worker_concurrency: int = 1,
) -> int:
    requested = max(1, int(requested_jobs or 1))
    cpu_count = max(1, os.cpu_count() or 1)
    per_job_budget = max(1, cpu_count // max(1, worker_concurrency))
    if max_optimization_workers is None:
        return min(requested, per_job_budget)
    return min(requested, max(1, int(max_optimization_workers)), per_job_budget)

def _coerce_requested_parallelism(value: object, fallback: int = 1) -> int:
    try:
        return max(1, int(value or fallback))
    except (TypeError, ValueError):
        return max(1, fallback)

def _cancel_if_requested(session, job) -> bool:
    session.refresh(job)
    if job.status != "cancel_requested":
        return False
    mark_job_cancelled(session, job)
    _set_job_runtime(
        session,
        job,
        stage_key="cancelled",
        message="任务已按取消请求停止，不会继续执行。",
        progress_pct=100.0,
    )
    session.commit()
    return True

def execute_next_job(
    preferred_job_id: int | None = None,
    worker_name: str | None = None,
    max_optimization_workers: int | None = None,
    worker_concurrency: int = 1,
    *,
    lease_token: str | None = None,
) -> int | None:
    if lease_token and preferred_job_id is None:
        raise ValueError("租约执行必须指定任务 ID。")
    lease = TaskLease("backtest", preferred_job_id, lease_token) if lease_token else current_task_lease()
    with task_lease_scope(lease):
        return _execute_job(preferred_job_id, worker_name, max_optimization_workers, worker_concurrency, lease_token=lease_token)


def _execute_job(
    preferred_job_id: int | None,
    worker_name: str | None,
    max_optimization_workers: int | None,
    worker_concurrency: int,
    *,
    lease_token: str | None,
) -> int | None:
    target_job_id: int
    with managed_session() as session:
        if preferred_job_id is not None:
            job = get_backtest_job(session, preferred_job_id)
            if job is None:
                return None
            lease_matches = job.status == "running" and bool(lease_token) and job.lease_owner == lease_token
            if lease_token and not lease_matches:
                raise LeaseLostError(f"回测任务租约已失效: {preferred_job_id}")
            if not lease_matches and job.status != "queued":
                return None
            if job.status == "queued":
                job.status = "running"
                job.progress_pct = 5.0
                job.started_at = _utc_now()
            _set_job_runtime(
                session,
                job,
                stage_key="claimed",
                message="任务已被 worker 领取，准备读取数据库行情。",
                progress_pct=5.0,
                worker_name=worker_name,
                requested_parallelism=int(job.request_payload_json.get("jobs") or 1),
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            target_job_id = job.id
            session.commit()
        else:
            job = claim_next_queued_job(session)
            if job is None:
                session.commit()
                return None
            _set_job_runtime(
                session,
                job,
                stage_key="claimed",
                message="任务已被 worker 领取，准备读取数据库行情。",
                progress_pct=5.0,
                worker_name=worker_name,
                requested_parallelism=int(job.request_payload_json.get("jobs") or 1),
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            target_job_id = job.id
            session.commit()

    raw_payload: dict[str, object] = {}
    payload: BacktestRequest | None = None
    effective_parallelism: int | None = None
    normalized_interval = "1d"
    price_snapshot = None
    price_frame = None
    execution_config = None
    task_logger = logger.bind(job_id=target_job_id, job_kind="backtest", worker_name=worker_name or "")
    task_logger.info("回测任务已领取")

    def _should_cancel_current_job() -> bool:
        with managed_session() as cancel_session:
            current_job = get_backtest_job(cancel_session, target_job_id)
            return current_job is not None and current_job.status == "cancel_requested"

    def _mark_current_job_cancelled() -> int | None:
        with managed_session() as cancel_session:
            current_job = get_backtest_job(cancel_session, target_job_id)
            if current_job is None:
                return None
            mark_job_cancelled(cancel_session, current_job)
            _set_job_runtime(
                cancel_session,
                current_job,
                stage_key="cancelled",
                message="任务已按取消请求停止，不会继续执行。",
                progress_pct=100.0,
                worker_name=worker_name,
                requested_parallelism=_coerce_requested_parallelism(raw_payload.get("jobs"), payload.jobs if payload else 1),
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            _safe_sync_experiment_run_outcome(
                cancel_session,
                backtest_job_id=current_job.id,
                status="cancelled",
                error_message=current_job.error_message,
            )
            cancel_session.commit()
            return current_job.id

    def _update_research_progress(fraction: float) -> None:
        progress_pct = 45.0 + max(0.0, min(1.0, float(fraction))) * 30.0
        with managed_session() as progress_session:
            current_job = get_backtest_job(progress_session, target_job_id)
            if current_job is None:
                return
            if current_job.status == "cancel_requested":
                raise BacktestCancelled("任务已按取消请求停止。")
            _set_job_runtime(
                progress_session,
                current_job,
                stage_key="running_research",
                message="正在跑寻参与验证流程，已按候选参数进度更新。",
                progress_pct=progress_pct,
                worker_name=worker_name,
                requested_parallelism=payload.jobs if payload else 1,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            progress_session.commit()

    try:
        with managed_session() as session:
            job = get_backtest_job(session, target_job_id)
            if job is None:
                return None
            raw_payload = dict(job.request_payload_json or {})
            payload = BacktestRequest(**raw_payload)
            normalized_interval = _validate_backtest_interval(payload.interval)
            payload = BacktestRequest(**{**raw_payload, "interval": normalized_interval})
            if _cancel_if_requested(session, job):
                return job.id
            effective_parallelism = _resolve_effective_parallelism(
                payload.jobs,
                max_optimization_workers=max_optimization_workers,
                worker_concurrency=worker_concurrency,
            )
            _set_job_runtime(
                session,
                job,
                stage_key="loading_market_data",
                message="开始读取数据库中的历史行情与标的元数据。",
                progress_pct=20.0,
                worker_name=worker_name,
                requested_parallelism=payload.jobs or 1,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            session.commit()

            price_snapshot = load_backtest_price_frame_from_database(
                session,
                payload.symbol,
                normalized_interval,
                provider_key=payload.market_data_provider,
                adjustment_kind=payload.market_data_adjustment_kind,
            )
            price_frame = price_snapshot.frame
            price_frame, resolved_validation_end = _clip_price_frame_to_validation_window(
                price_frame,
                validation_start=payload.validation_start,
                validation_end=payload.validation_end,
                lookback_days=payload.lookback_days,
                interval=normalized_interval,
                backtest_mode=payload.backtest_mode,
            )
            instrument = get_instrument_by_symbol(session, payload.symbol)
            if instrument is None:
                raise ValueError(f"数据库中不存在标的: {payload.symbol}")
            execution_config = build_execution_config(
                profile=payload.execution_profile,
                commission_bps=payload.commission_bps,
                slippage_bps=payload.slippage_bps,
                max_position_ratio=payload.max_position_ratio,
                stop_loss_pct=payload.stop_loss_pct,
                cooldown_bars=payload.cooldown_bars,
                benchmark=payload.benchmark,
                benchmarks=payload.benchmarks,
                left_side_policy=payload.left_side_policy,
                force_exit_loss_pct=payload.force_exit_loss_pct,
                position_sizing_kind=payload.position_sizing_kind,
                risk_per_trade_pct=payload.risk_per_trade_pct,
            )
            database_source = price_snapshot.source_label

        with managed_session() as session:
            job = get_backtest_job(session, target_job_id)
            if job is None:
                return None
            if _cancel_if_requested(session, job):
                return job.id
            _set_job_runtime(
                session,
                job,
                stage_key="running_research",
                message="正在跑寻参与验证流程，耗时通常主要集中在这一阶段。",
                progress_pct=45.0,
                worker_name=worker_name,
                requested_parallelism=payload.jobs or 1,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            session.commit()

        if payload.backtest_mode == "signal":
            _update_research_progress(0.2)
            entry_event_types, exit_event_types = _resolve_signal_trade_event_types(
                payload.signal_key,
                entry_event_types=payload.entry_event_types,
                exit_event_types=payload.exit_event_types,
            )
            with managed_session() as signal_session:
                signal_run = run_signal_event_backtest(
                    session=signal_session,
                    price_frame=price_frame,
                    series_id=getattr(price_snapshot, "series_id", None),
                    symbol=payload.symbol,
                    interval=payload.interval,
                    signal_key=str(payload.signal_key or ""),
                    signal_parameters=payload.signal_parameters,
                    entry_event_types=entry_event_types,
                    exit_event_types=exit_event_types,
                    execution_config=execution_config,
                )
            _update_research_progress(0.85)
            from strategy_studio.domains.signals.benchmarks import run_all_benchmarks

            benchmarks = run_all_benchmarks(
                price_frame,
                execution_config=execution_config,
                benchmark_keys=execution_config.benchmarks,
            )
            _update_research_progress(0.9)
            workflow_result = {
                "strategy_kind": "signal_event",
                "optimization": {"best_run": {"summary": signal_run["summary"]}},
                "validation": {"run": signal_run},
                "signal": {
                    "signal_event_count": signal_run["signal_event_count"],
                    "signal_parameter_hash": signal_run["signal_parameter_hash"],
                    "signal_definition": signal_run["signal_definition"],
                },
                "benchmarks": benchmarks,
            }
        else:
            workflow_result = (
                run_minute_full_workflow(
                    data_path=database_source,
                    symbol=payload.symbol,
                    interval=payload.interval,
                    validation_ratio=payload.validation_ratio,
                    strategy_kind=payload.strategy_kind,
                    execution_config=execution_config,
                    jobs=effective_parallelism,
                    parameter_space=payload.parameter_space,
                    data=price_frame,
                    should_cancel=_should_cancel_current_job,
                    on_progress=_update_research_progress,
                )
                if is_intraday_interval(payload.interval)
                else run_full_workflow(
                    data_path=database_source,
                    symbol=payload.symbol,
                    validation_start=payload.validation_start,
                    lookback_days=payload.lookback_days,
                    strategy_kind=payload.strategy_kind,
                    execution_config=execution_config,
                    jobs=effective_parallelism,
                    parameter_space=payload.parameter_space,
                    data=price_frame,
                    should_cancel=_should_cancel_current_job,
                    on_progress=_update_research_progress,
                )
            )

        with managed_session() as session:
            job = get_backtest_job(session, target_job_id)
            if job is None:
                return None
            if _cancel_if_requested(session, job):
                return job.id
            _set_job_runtime(
                session,
                job,
                stage_key="writing_report",
                message="寻参与验证已经完成，正在把摘要、曲线和明细写回数据库。",
                progress_pct=75.0,
                worker_name=worker_name,
                requested_parallelism=payload.jobs or 1,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            session.commit()

            instrument = get_instrument_by_symbol(session, payload.symbol)
            if instrument is None:
                raise ValueError(f"数据库中不存在标的: {payload.symbol}")
            best_summary = workflow_result["optimization"]["best_run"]["summary"]
            validation_run = workflow_result["validation"]["run"]
            validation_summary = _normalize_validation_metric_aliases(
                validation_run["summary"],
                _derive_validation_metrics_from_run(validation_run),
            )
            actual_validation_start = str(
                payload.validation_start
                or validation_summary.get("StartDate")
                or best_summary.get("StartDate")
                or ""
            )
            report_artifacts = _normalize_artifacts(
                workflow_result,
                template_snapshot=payload.template_snapshot,
                data_source_label=price_snapshot.source_label,
                data_source_kind=price_snapshot.source_kind,
                market_data_provider=price_snapshot.provider_key,
                market_data_adjustment_kind=price_snapshot.adjustment_kind,
                market_data_currency=getattr(price_snapshot, "currency", ""),
            )
            report_artifacts["backtest_mode"] = payload.backtest_mode
            if payload.backtest_mode == "signal":
                signal_payload = dict(workflow_result.get("signal") or {})
                signal_definition = dict(signal_payload.get("signal_definition") or {})
                report_artifacts.update(
                    {
                        "signal_key": payload.signal_key or "",
                        "signal_display_name": signal_definition.get("display_name") or payload.signal_key or "",
                        "signal_parameters": payload.signal_parameters or {},
                        "signal_parameter_hash": signal_payload.get("signal_parameter_hash") or "",
                        "signal_definition": signal_definition,
                        "entry_event_types": entry_event_types,
                        "exit_event_types": exit_event_types,
                        "signal_event_count": signal_payload.get("signal_event_count") or 0,
                    }
                )
            report_artifacts["validation_start"] = actual_validation_start if not is_intraday_interval(payload.interval) else str(payload.validation_ratio)
            actual_validation_end = str(
                resolved_validation_end
                or validation_summary.get("EndDate")
                or best_summary.get("EndDate")
                or ""
            )
            report_artifacts["validation_end"] = actual_validation_end
            summary_metrics = _build_standard_report_metrics(
                optimization_summary=best_summary,
                validation_summary=validation_summary,
                artifacts=report_artifacts,
            )
            report = create_backtest_report(
                session=session,
                job=job,
                instrument=instrument,
                interval=payload.interval,
                strategy_kind=payload.strategy_kind,
                backtest_mode=payload.backtest_mode,
                signal_key=str(payload.signal_key or ""),
                signal_parameter_hash=str(report_artifacts.get("signal_parameter_hash") or ""),
                report_name=_build_database_report_name(job.id, payload.symbol, payload.interval, payload.strategy_kind),
                dataset_start=pd.Timestamp(best_summary["StartDate"]).to_pydatetime(),
                dataset_end=pd.Timestamp(validation_summary["EndDate"]).to_pydatetime(),
                validation_start=actual_validation_start if not is_intraday_interval(payload.interval) else str(payload.validation_ratio),
                validation_end=actual_validation_end,
                summary_metrics=summary_metrics,
                parameters={key: _to_jsonable(value) for key, value in best_summary.items() if isinstance(key, str)},
                artifacts=report_artifacts,
            )
            replace_report_details(
                session,
                report=report,
                equity_rows=_build_equity_rows(validation_run),
                trade_rows=_build_trade_rows(validation_run),
                event_rows=_build_event_rows(validation_run),
            )
            best_score = _number_metric(best_summary, "Score", "RobustScore")
            best_params = {
                key: _to_jsonable(value)
                for key, value in best_summary.items()
                if isinstance(key, str) and key not in {"Equity", "StartDate", "EndDate"}
            }
            task_logger.info(
                "回测参数寻优完成: best_score={} walk_forward_window_count={} best_params={}",
                best_score,
                int(_number_metric(best_summary, "WalkForwardWindowCount", default=0.0)),
                _to_jsonable(best_params),
            )
            _safe_sync_experiment_run_outcome(
                session,
                backtest_job_id=job.id,
                status="succeeded",
                report_id=report.id,
                result_summary_json=summary_metrics,
                error_message="",
            )
            _set_job_runtime(
                session,
                job,
                stage_key="finalizing",
                message="结果已入库，正在整理任务状态与报告入口。",
                progress_pct=92.0,
                worker_name=worker_name,
                requested_parallelism=payload.jobs or 1,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            mark_job_completed(session, job)
            _set_job_runtime(
                session,
                job,
                stage_key="succeeded",
                message="回测已完成，可直接打开报告查看收益、回撤和交易节奏。",
                progress_pct=100.0,
                worker_name=worker_name,
                requested_parallelism=payload.jobs or 1,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            session.commit()
            task_logger.info("回测任务执行完成")
            invalidate_summary_cache()
            return job.id
    except LeaseLostError:
        raise
    except BacktestCancelled:
        task_logger.info("回测任务按取消请求停止")
        return _mark_current_job_cancelled()
    except Exception as exc:
        task_logger.exception("回测任务执行失败: {}", exc)
        with managed_session() as session:
            job = get_backtest_job(session, target_job_id)
            if job is None:
                return None
            requested_parallelism = _coerce_requested_parallelism(raw_payload.get("jobs"), payload.jobs if payload else 1)
            mark_job_failed(session, job, str(exc))
            _set_job_runtime(
                session,
                job,
                stage_key="failed",
                message="回测执行失败，请先查看错误信息，再决定是否按原配置重跑。",
                progress_pct=100.0,
                worker_name=worker_name,
                requested_parallelism=requested_parallelism,
                effective_parallelism=effective_parallelism,
                worker_concurrency=worker_concurrency,
                max_optimization_workers=max_optimization_workers,
            )
            _safe_sync_experiment_run_outcome(
                session,
                backtest_job_id=job.id,
                status="failed",
                error_message=job.error_message,
            )
            session.commit()
        invalidate_summary_cache()
        return None
