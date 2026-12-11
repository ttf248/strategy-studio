"""回测工作流与内存研究结果持久化。"""
from __future__ import annotations

from strategy_studio.domains.backtests.job_runtime import _set_job_runtime
from strategy_studio.domains.backtests.report_payload import (
    _build_equity_rows,
    _build_event_rows,
    _build_standard_report_metrics,
    _build_trade_rows,
    _finite_float,
    _normalize_validation_metric_aliases,
    _number_metric,
    _optional_number_metric,
    _to_jsonable,
)
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
import pandas as pd
from loguru import logger
from strategy_studio.domains.market_data.adapters.yahoo import is_intraday_interval
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.backtests import (
    create_backtest_job,
    create_backtest_report,
    mark_job_completed,
    replace_report_details,
)
from strategy_studio.persistence.repositories.experiments import (
    create_strategy_experiment,
    create_strategy_experiment_run,
)
from strategy_studio.persistence.repositories.market_data import get_instrument_by_symbol
from strategy_studio.domains.backtests.requests import BacktestRequest

def _normalize_artifacts(
    workflow_result: dict[str, object],
    template_snapshot: dict[str, object] | None = None,
    *,
    data_source_label: str = "database",
    data_source_kind: str | None = None,
    market_data_provider: str | None = None,
    market_data_adjustment_kind: str | None = None,
    market_data_currency: str | None = None,
) -> dict[str, object]:
    def _stringify(value: object) -> object:
        if isinstance(value, Path):
            return str(value)
        if isinstance(value, pd.Timestamp):
            return value.isoformat(sep=" ")
        if isinstance(value, datetime):
            return value.isoformat(sep=" ")
        if hasattr(value, "item"):
            return value.item()
        if isinstance(value, dict):
            return {key: _stringify(item) for key, item in value.items()}
        if isinstance(value, list):
            return [_stringify(item) for item in value]
        return value

    payload = {
        "storage_mode": "database_only",
        "data_source": "database",
        "data_source_label": data_source_label,
        "data_source_kind": data_source_kind,
        "artifact_transport": "embedded_database_rows",
        "in_sample_window": _to_jsonable(asdict(workflow_result["optimization"]["decline_window"]))
        if "decline_window" in workflow_result.get("optimization", {})
        else {},
        "template_snapshot": template_snapshot,
        "market_data_provider": market_data_provider,
        "market_data_adjustment_kind": market_data_adjustment_kind,
        "market_data_currency": market_data_currency or "",
    }
    return _stringify(payload)

def _derive_trade_metrics(trades: pd.DataFrame) -> dict[str, object]:
    """从成交明细补齐策略层未统一输出的盈亏质量指标。"""

    if trades.empty or "PnL" not in trades.columns:
        return {}
    pnl = pd.to_numeric(trades["PnL"], errors="coerce").dropna()
    if pnl.empty:
        return {}

    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    gross_profit = float(wins.sum()) if not wins.empty else 0.0
    gross_loss = float(losses.sum()) if not losses.empty else 0.0
    avg_win = float(wins.mean()) if not wins.empty else 0.0
    avg_loss = float(losses.mean()) if not losses.empty else 0.0
    loss_abs = abs(avg_loss)
    gross_loss_abs = abs(gross_loss)
    return {
        "ClosedTrades": int(len(pnl)),
        "WinRatePct": float((pnl > 0).mean() * 100),
        "AvgWinAmount": avg_win,
        "AvgLossAmount": avg_loss,
        "GrossProfit": gross_profit,
        "GrossLoss": gross_loss,
        "ProfitLossRatio": float(avg_win / loss_abs) if loss_abs > 0 else 0.0,
        "ProfitFactor": float(gross_profit / gross_loss_abs) if gross_loss_abs > 0 else 0.0,
    }

def _derive_drawdown_metrics(equity_curve: pd.DataFrame) -> dict[str, object]:
    """从权益曲线补齐最大回撤持续时间，bars 用于前端展示，days 用于报告对比。"""

    if equity_curve.empty or "DrawdownPct" not in equity_curve.columns:
        return {}
    drawdowns = pd.to_numeric(equity_curve["DrawdownPct"], errors="coerce").fillna(0.0)
    timestamps = pd.to_datetime(equity_curve.index, errors="coerce")

    max_bars = 0
    max_days = 0.0
    current_bars = 0
    current_start: pd.Timestamp | None = None
    current_last_underwater: pd.Timestamp | None = None

    def _close_segment(end_time: pd.Timestamp | None) -> None:
        nonlocal max_bars, max_days, current_bars, current_start, current_last_underwater
        if current_bars <= 0:
            return
        max_bars = max(max_bars, current_bars)
        if current_start is not None:
            segment_end = end_time if end_time is not None and pd.notna(end_time) else current_last_underwater
            if segment_end is not None and pd.notna(segment_end):
                max_days = max(max_days, max(0.0, (segment_end - current_start).total_seconds() / 86400))
        current_bars = 0
        current_start = None
        current_last_underwater = None

    for drawdown, timestamp in zip(drawdowns, timestamps, strict=False):
        current_time = timestamp if pd.notna(timestamp) else None
        if float(drawdown) < 0:
            if current_bars == 0:
                current_start = current_time
            current_bars += 1
            current_last_underwater = current_time
            continue
        _close_segment(current_time)
    _close_segment(current_last_underwater)

    if max_bars == 0:
        return {}
    return {
        "MaxDrawdownBars": int(max_bars),
        "MaxDrawdownDays": float(max_days),
    }

def _derive_validation_metrics_from_run(run_result: dict[str, object]) -> dict[str, object]:
    """汇总 validation.run 中可稳定派生、但各策略不一定直接输出的指标。"""

    derived: dict[str, object] = {}
    trades = run_result.get("trades")
    if isinstance(trades, pd.DataFrame):
        derived.update(_derive_trade_metrics(trades))
    equity_curve = run_result.get("equity_curve")
    if isinstance(equity_curve, pd.DataFrame):
        derived.update(_derive_drawdown_metrics(equity_curve))
    return derived

def _build_database_report_name(job_id: int, symbol: str, interval: str, strategy_kind: str | None) -> str:
    symbol_slug = symbol.lower().replace(".", "_")
    strategy_slug = (strategy_kind or "strategy").lower().replace(".", "_")
    return f"job_{job_id}_{symbol_slug}_{interval}_{strategy_slug}"

def _safe_sync_experiment_run_outcome(session, **kwargs) -> None:
    """实验批次是回测外层编排，不应影响普通单任务回测主路径。"""

    try:
        from strategy_studio.persistence.models import BacktestReport
        from strategy_studio.persistence.repositories.experiments import get_strategy_experiment_run_by_job_id
        from strategy_studio.domains.backtests.experiments import sync_experiment_run_outcome

        run = get_strategy_experiment_run_by_job_id(session, int(kwargs["backtest_job_id"]))
        if run is not None and bool(getattr(run.experiment, "is_library_visible", False)) and kwargs.get("report_id"):
            child_report = session.get(BacktestReport, int(kwargs["report_id"]))
            if child_report is not None:
                child_report.is_library_visible = False
        sync_experiment_run_outcome(session, **kwargs)
    except Exception:
        logger.bind(backtest_job_id=kwargs.get("backtest_job_id")).warning("实验子运行回写失败，已忽略。", exc_info=True)

def persist_backtest_workflow_result(
    session,
    *,
    job,
    payload: BacktestRequest,
    workflow_result: dict[str, object],
    price_snapshot,
    resolved_validation_end: str = "",
    worker_name: str | None = None,
    effective_parallelism: int = 1,
    worker_concurrency: int = 1,
    max_optimization_workers: int | None = None,
):
    """把完整回测结果持久化为报告，并同步旧任务 / 实验状态。"""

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
                "entry_event_types": payload.entry_event_types or [],
                "exit_event_types": payload.exit_event_types or [],
                "signal_event_count": signal_payload.get("signal_event_count") or 0,
            }
        )
    report_artifacts["validation_start"] = (
        actual_validation_start
        if not is_intraday_interval(payload.interval)
        else str(payload.validation_ratio)
    )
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
        validation_start=(
            actual_validation_start
            if not is_intraday_interval(payload.interval)
            else str(payload.validation_ratio)
        ),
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
    _safe_sync_experiment_run_outcome(
        session,
        backtest_job_id=job.id,
        status="succeeded",
        report_id=report.id,
        result_summary_json=summary_metrics,
        error_message="",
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
    return report

def persist_in_memory_backtest_runs(
    *,
    task_name: str,
    run_key: str,
    source_label: str,
    source_path: str,
    runs: list[dict[str, object]],
    interval: str,
    signal_key: str,
    signal_parameters: dict[str, object] | None,
    signal_parameter_hash: str,
    entry_event_types: list[str],
    exit_event_types: list[str],
    execution_summary: dict[str, object],
    symbol_pool_key: str = "",
    experiment_kind: str = "cli_in_memory",
    extra_tags: list[str] | None = None,
) -> dict[str, object]:
    """CLI 内存通道跑完后把 ``runs`` 批量落库。

    行为约定：

    1. 创建一个 ``BacktestJob`` 作为占位（status="succeeded",
       source="cli_in_memory"）满足 ``BacktestReport.job_id`` 的 NOT NULL
       FK 约束；同时给子任务 5 的"前端按 job 查报告"留入口。
    2. 每个 run 落 1 条 ``BacktestReport`` + 3 张子表（equity_curves /
       trades / events），子表行直接用 ``runs[i]["equity_curve"]`` 与
       ``runs[i]["trades"]`` 的 list-of-dict 形态；trade 级持仓期峰值 7
       字段在子任务 3 阶段不持久化（保留 trade 行完整，只是不带 7 字
       段），等待后续单独任务增 BacktestTrade 列。
    3. 创建 1 个 ``StrategyExperiment``（is_library_visible=True）+ N 条
       ``StrategyExperimentRun``，让前端 ``/api/report-batches`` 列表与
       ``/api/report-batches/{id}`` 详情能直接看到本批报告。
    4. **失败隔离**：整批入库异常只记 warning，不抛；本地 HTML 报告
       已经导出成功，不影响 CLI 主路径的成功状态。
    """

    succeeded_runs = [item for item in runs if isinstance(item, dict) and item.get("status") == "succeeded"]
    if not succeeded_runs:
        return {"report_ids": [], "experiment_id": None, "persisted": 0}

    summary_persisted: dict[str, object] = {
        "report_ids": [],
        "experiment_id": None,
        "persisted": 0,
    }
    try:
        with managed_session() as session:
            placeholder_job = create_backtest_job(
                session,
                payload={
                    "source": "cli_in_memory",
                    "run_key": run_key,
                    "task_name": task_name,
                    "interval": interval,
                    "signal_key": signal_key,
                    "symbol_pool_key": symbol_pool_key,
                },
            )
            # 立即置为 succeeded 让运维页不显示一条长期 queued 的孤儿任务。
            mark_job_completed(session, placeholder_job)
            placeholder_job.runtime_details_json = {
                "mode": "cli_in_memory",
                "task_name": task_name,
                "run_key": run_key,
                "report_count": 0,
            }

            experiment = create_strategy_experiment(
                session,
                experiment_key=f"cli_in_memory_{run_key}"[:64],
                experiment_name=task_name,
                requested_by="cli",
                description=f"CLI 内存通道自动入库：{task_name}",
                tags_json=["cli_in_memory", *(extra_tags or [])],
                config_json={
                    "interval": interval,
                    "signal_key": signal_key,
                    "signal_parameters": dict(signal_parameters or {}),
                    "entry_event_types": list(entry_event_types),
                    "exit_event_types": list(exit_event_types),
                    "execution": dict(execution_summary or {}),
                },
                summary_json={"run_count": 0, "status_counts": {}},
            )
            experiment.experiment_kind = experiment_kind
            experiment.symbol_pool_key = symbol_pool_key
            experiment.is_library_visible = True
            session.flush()

            for index, run in enumerate(succeeded_runs, start=1):
                symbol = str(run.get("symbol") or "")
                if not symbol:
                    continue
                instrument = get_instrument_by_symbol(session, symbol)
                if instrument is None:
                    logger.bind(run_key=run_key, symbol=symbol).warning(
                        "CLI 内存落库跳过：数据库中找不到标的。"
                    )
                    continue
                validation_start = str(run.get("validation_start") or "")
                validation_end = str(run.get("validation_end") or "")
                dataset_start = _coerce_datetime(run.get("dataset_start"), fallback=validation_start)
                dataset_end = _coerce_datetime(run.get("dataset_end"), fallback=validation_end)
                report_name = (
                    f"cli_in_memory_{run_key}_{symbol}_{index}"
                    if len(succeeded_runs) > 1
                    else f"cli_in_memory_{run_key}_{symbol}"
                )
                report = create_backtest_report(
                    session,
                    job=placeholder_job,
                    instrument=instrument,
                    interval=interval,
                    strategy_kind=str(run.get("strategy_kind") or "signal_event"),
                    report_name=report_name,
                    dataset_start=dataset_start,
                    dataset_end=dataset_end,
                    validation_start=validation_start,
                    validation_end=validation_end,
                    summary_metrics=_build_in_memory_report_metrics(run),
                    parameters={
                        "signal_key": signal_key,
                        "signal_parameters": dict(signal_parameters or {}),
                        "signal_parameter_hash": signal_parameter_hash,
                        "entry_event_types": list(entry_event_types),
                        "exit_event_types": list(exit_event_types),
                        "execution": dict(execution_summary or {}),
                    },
                    artifacts={
                        "source_label": source_label,
                        "cli_report_path": source_path,
                        "in_memory": True,
                    },
                    backtest_mode="signal",
                    signal_key=signal_key,
                    signal_parameter_hash=signal_parameter_hash,
                )
                replace_report_details(
                    session,
                    report,
                    equity_rows=list(run.get("equity_curve") or []),
                    trade_rows=list(run.get("trades") or []),
                    event_rows=_normalize_event_rows(run.get("events")),
                )
                create_strategy_experiment_run(
                    session,
                    experiment=experiment,
                    run_order=index,
                    run_label=str(run.get("window_label") or f"run_{index}"),
                    status="succeeded",
                    symbol=symbol,
                    interval=interval,
                    strategy_kind=str(run.get("strategy_kind") or "signal_event"),
                    backtest_job_id=int(placeholder_job.id),
                    report_id=int(report.id),
                    request_payload_json={
                        "window_label": run.get("window_label"),
                        "validation_start": validation_start,
                        "validation_end": validation_end,
                        "signal_key": signal_key,
                    },
                    result_summary_json=_build_in_memory_report_metrics(run),
                )
                summary_persisted["report_ids"].append(int(report.id))
                summary_persisted["persisted"] = int(summary_persisted["persisted"]) + 1
            session.commit()
            summary_persisted["experiment_id"] = int(experiment.id)
    except Exception as exc:
        logger.bind(run_key=run_key, task_name=task_name).warning(
            "CLI 内存通道批量入 DB 失败，已忽略（本地 HTML 报告不受影响）：{}", exc
        )
        return {"report_ids": [], "experiment_id": None, "persisted": 0, "error": str(exc)}
    return summary_persisted

def persist_pool_runs_with_real_jobs(
    *,
    task_name: str,
    run_key: str,
    source_label: str,
    source_path: str,
    runs: list[dict[str, object]],
    interval: str,
    signal_key: str,
    signal_parameters: dict[str, object] | None,
    signal_parameter_hash: str,
    entry_event_types: list[str],
    exit_event_types: list[str],
    execution_summary: dict[str, object],
    symbol_pool_key: str = "",
    task_run_item_id: int = 0,
    extra_tags: list[str] | None = None,
    experiment_kind: str = "cli_fast_persist",
) -> dict[str, object]:
    """CLI 合约池 ``in_memory='fast_persist'`` 通道跑完后把 ``runs`` 单事务批量落库。

    与 :func:`persist_in_memory_backtest_runs` 的关键差异：

    1. **N 个真 BacktestJob**（每样本一个），而不是 1 个占位 job。每个 job 的
       ``request_payload_json`` 与 ``submit_backtest`` 一致（带 symbol / interval /
       signal_key / validation_start / validation_end / jobs / task_run_key /
       task_run_item_id / ``source='cli_fast_persist'``），让 ``/api/backtest-jobs``
       仍然能按 ``run_key`` 看到这 N 个 job 行。
    2. **每个 job 挂 1 个真 BacktestReport**（``backtest_mode='signal'``），
       ``replace_report_details`` 一次性写 3 张子表（equity_curves / trades /
       events）。
    3. 仍创建 1 个 ``StrategyExperiment``（``is_library_visible=True``）+
       N 个 ``StrategyExperimentRun``，让前端 ``/api/report-batches`` 与
       ``/api/report-batches/{id}`` 详情能直接看到本批报告。
    4. **失败隔离**：整批入库异常只记 warning，不抛；本地 HTML 报告不受影响。

    返回 ``{"report_ids": [...], "job_ids": [...], "experiment_id": int | None,
    "persisted": int, "error"?: str}``，调用方可以按需把 ``report_ids`` /
    ``job_ids`` 写回 ``task_run_item.result_json``。
    """

    succeeded_runs = [item for item in runs if isinstance(item, dict) and item.get("status") == "succeeded"]
    if not succeeded_runs:
        return {
            "report_ids": [],
            "job_ids": [],
            "experiment_id": None,
            "persisted": 0,
        }

    summary_persisted: dict[str, object] = {
        "report_ids": [],
        "job_ids": [],
        "experiment_id": None,
        "persisted": 0,
    }
    try:
        with managed_session() as session:
            experiment = create_strategy_experiment(
                session,
                experiment_key=f"cli_fast_persist_{run_key}"[:64],
                experiment_name=task_name,
                requested_by="cli",
                description=f"CLI fast_persist 通道自动入库：{task_name}",
                tags_json=["cli_fast_persist", "cli_in_memory_pool", *(extra_tags or [])],
                config_json={
                    "interval": interval,
                    "signal_key": signal_key,
                    "signal_parameters": dict(signal_parameters or {}),
                    "entry_event_types": list(entry_event_types),
                    "exit_event_types": list(exit_event_types),
                    "execution": dict(execution_summary or {}),
                },
                summary_json={"run_count": 0, "status_counts": {}},
            )
            experiment.experiment_kind = experiment_kind
            experiment.symbol_pool_key = symbol_pool_key
            experiment.is_library_visible = True
            session.flush()

            for index, run in enumerate(succeeded_runs, start=1):
                symbol = str(run.get("symbol") or "")
                if not symbol:
                    continue
                instrument = get_instrument_by_symbol(session, symbol)
                if instrument is None:
                    logger.bind(run_key=run_key, symbol=symbol).warning(
                        "CLI fast_persist 落库跳过：数据库中找不到标的。"
                    )
                    continue
                validation_start = str(run.get("validation_start") or "")
                validation_end = str(run.get("validation_end") or "")
                window_label = str(run.get("window_label") or f"run_{index}")
                dataset_start = _coerce_datetime(run.get("dataset_start"), fallback=validation_start)
                dataset_end = _coerce_datetime(run.get("dataset_end"), fallback=validation_end)

                # 与 submit_backtest → resolve_backtest_request_payload 的最小子集对齐，
                # 让 /api/backtest-jobs 列表与详情页字段（symbol / interval / signal_key /
                # validation_start / validation_end / jobs / task_run_key / task_run_item_id）
                # 与 WorkPool 派发的 job 行保持同一份 schema。
                request_payload = {
                    "symbol": symbol,
                    "interval": interval,
                    "backtest_mode": "signal",
                    "strategy_kind": "signal_event",
                    "signal_key": signal_key,
                    "signal_parameters": dict(signal_parameters or {}),
                    "entry_event_types": list(entry_event_types),
                    "exit_event_types": list(exit_event_types),
                    "validation_start": validation_start,
                    "validation_end": validation_end,
                    "lookback_days": int(run.get("lookback_days") or 0),
                    "validation_ratio": 0.0,
                    "execution_profile": str(execution_summary.get("execution_profile") or "realistic"),
                    "commission_bps": execution_summary.get("commission_bps"),
                    "slippage_bps": execution_summary.get("slippage_bps"),
                    "max_position_ratio": execution_summary.get("max_position_ratio"),
                    "stop_loss_pct": execution_summary.get("stop_loss_pct"),
                    "cooldown_bars": execution_summary.get("cooldown_bars"),
                    "benchmark": execution_summary.get("benchmark"),
                    "left_side_policy": execution_summary.get("left_side_policy"),
                    "force_exit_loss_pct": execution_summary.get("force_exit_loss_pct"),
                    "position_sizing_kind": execution_summary.get("position_sizing_kind"),
                    "risk_per_trade_pct": execution_summary.get("risk_per_trade_pct"),
                    "jobs": 1,
                    "template_id": None,
                    "template_snapshot": None,
                    "parameter_space": None,
                    "task_run_key": run_key,
                    "task_run_item_id": int(task_run_item_id or 0),
                    "source": "cli_fast_persist",
                    "window_label": window_label,
                    "symbol_pool_key": symbol_pool_key,
                }
                job = create_backtest_job(session, payload=request_payload)
                mark_job_completed(session, job)
                job.started_at = job.started_at or datetime.now(UTC)
                job.runtime_details_json = {
                    "mode": "cli_fast_persist",
                    "task_name": task_name,
                    "run_key": run_key,
                    "symbol": symbol,
                    "window_label": window_label,
                    "stage_key": "succeeded",
                    "stage_message": "fast_persist 通道：内存执行 + 末尾 1 事务入库。",
                    "report_count": 1,
                }

                report_name = (
                    f"cli_fast_persist_{run_key}_{symbol}_{index}"
                    if len(succeeded_runs) > 1
                    else f"cli_fast_persist_{run_key}_{symbol}"
                )
                summary_metrics = _build_in_memory_report_metrics(run)
                report = create_backtest_report(
                    session,
                    job=job,
                    instrument=instrument,
                    interval=interval,
                    strategy_kind="signal_event",
                    backtest_mode="signal",
                    signal_key=signal_key,
                    signal_parameter_hash=signal_parameter_hash,
                    report_name=report_name,
                    dataset_start=dataset_start,
                    dataset_end=dataset_end,
                    validation_start=validation_start,
                    validation_end=validation_end,
                    summary_metrics=summary_metrics,
                    parameters={
                        "signal_key": signal_key,
                        "signal_parameters": dict(signal_parameters or {}),
                        "signal_parameter_hash": signal_parameter_hash,
                        "entry_event_types": list(entry_event_types),
                        "exit_event_types": list(exit_event_types),
                        "execution": dict(execution_summary or {}),
                        "window_label": window_label,
                    },
                    artifacts={
                        "source_label": source_label,
                        "cli_report_path": source_path,
                        "in_memory": True,
                        "mode": "cli_fast_persist",
                        "window_label": window_label,
                        "signal_pool_key": symbol_pool_key,
                    },
                )
                replace_report_details(
                    session,
                    report,
                    equity_rows=list(run.get("equity_curve") or []),
                    trade_rows=list(run.get("trades") or []),
                    event_rows=_normalize_event_rows(run.get("events")),
                )
                create_strategy_experiment_run(
                    session,
                    experiment=experiment,
                    run_order=index,
                    run_label=window_label,
                    status="succeeded",
                    symbol=symbol,
                    interval=interval,
                    strategy_kind="signal_event",
                    backtest_job_id=int(job.id),
                    report_id=int(report.id),
                    request_payload_json={
                        "window_label": window_label,
                        "validation_start": validation_start,
                        "validation_end": validation_end,
                        "signal_key": signal_key,
                        "signal_parameter_hash": signal_parameter_hash,
                        "symbol_pool_key": symbol_pool_key,
                    },
                    result_summary_json=summary_metrics,
                )
                summary_persisted["report_ids"].append(int(report.id))
                summary_persisted["job_ids"].append(int(job.id))
                summary_persisted["persisted"] = int(summary_persisted["persisted"]) + 1
            session.commit()
            summary_persisted["experiment_id"] = int(experiment.id)
    except Exception as exc:
        logger.bind(run_key=run_key, task_name=task_name).warning(
            "CLI fast_persist 通道批量入 DB 失败，已忽略（本地 HTML 报告不受影响）：{}",
            exc,
        )
        return {
            "report_ids": [],
            "job_ids": [],
            "experiment_id": None,
            "persisted": 0,
            "error": str(exc),
        }
    return summary_persisted

def _coerce_datetime(value: object, fallback: str) -> datetime:
    """把任意时间字段统一为 ``datetime``；无法解析时回落到 ``fallback`` 字符串或 epoch。"""

    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace(" ", "T"))
        except ValueError:
            pass
    if fallback:
        try:
            return datetime.fromisoformat(fallback.replace(" ", "T"))
        except ValueError:
            pass
    return datetime.fromtimestamp(0)

def _normalize_event_rows(events: object) -> list[dict[str, object]]:
    """把 in-memory run dict 里的 events 归一为 ``replace_report_details`` 期望的 row 形态。

    支持两种入参形态：

    - ``list[dict]``：键为 ``event_time`` / ``event_type`` / ``price`` / ``payload_json``
      或 ``payload``，与单合约路径 ``_build_in_memory_report_payload`` 输出一致。
    - ``pandas.DataFrame``：列为 ``Date`` / ``EventType`` / ``Price`` / ``Note`` 加上策略
      自定义 payload 字段，与滚动 / 合约池路径 ``signal_run.get("events")`` 一致，
      字段映射口径对齐 ``_build_event_rows``。

    列表为空或字段不齐时返回空列表（与 ``_build_event_rows`` 的
    "events.empty → []" 行为一致）。
    """

    if isinstance(events, pd.DataFrame):
        if events.empty:
            return []
        rows: list[dict[str, object]] = []
        for item in events.to_dict(orient="records"):
            event_time = item.get("Date")
            if event_time is None:
                continue
            event_dt = pd.to_datetime(event_time).to_pydatetime() if not isinstance(event_time, datetime) else event_time
            rows.append(
                {
                    "event_time": event_dt,
                    "event_type": str(item.get("EventType", "event")),
                    "price": _finite_float(item.get("Price", 0.0), default=0.0),
                    "payload_json": _to_jsonable(item),
                }
            )
        return rows
    if not isinstance(events, list):
        return []
    rows: list[dict[str, object]] = []
    for raw in events:
        if not isinstance(raw, dict):
            continue
        event_time = raw.get("event_time")
        if event_time is None:
            continue
        rows.append(
            {
                "event_time": event_time,
                "event_type": str(raw.get("event_type", "event")),
                "price": float(raw.get("price", 0.0) or 0.0),
                "payload_json": dict(raw.get("payload_json") or raw.get("payload") or {}),
            }
        )
    return rows

def _build_in_memory_report_metrics(run: dict[str, object]) -> dict[str, object]:
    """把 in-memory run dict 的"业绩 / 风险 / 持仓期峰值"等指标归一为报告层
    ``BacktestReport.summary_metrics_json`` 标准分组。

    与 ``_build_standard_report_metrics`` 的分组口径保持一致：performance /
    risk / risk_adjusted / trade_quality / capital / extra，让前端读取层
    （``data_access`` / API 响应）无需区分"in-memory 落库"还是"WorkPool
    落库"两条路径。
    """

    summary = _normalize_validation_metric_aliases(dict(run.get("summary") or {}))
    signal_key = str(run.get("signal_key") or summary.get("SignalKey") or "")
    signal_display_name = str(run.get("signal_display_name") or summary.get("SignalName") or signal_key)
    net_return = _number_metric(summary, "NetReturnPct", "ReturnPct")
    annual_return = _number_metric(summary, "AnnualReturnPct")
    benchmark_return = _number_metric(summary, "BuyHoldReturnPct", "BenchmarkReturnPct")
    max_drawdown = _number_metric(summary, "MaxDrawdownPct")
    volatility = _number_metric(summary, "AnnualVolatilityPct", "VolatilityPct")
    sharpe = _number_metric(summary, "SharpeRatio", "Sharpe", default=0.0)
    win_rate = _number_metric(summary, "WinRatePct")
    trade_count = int(_number_metric(summary, "ClosedTrades", "TradeCount", default=0.0))
    fee = _number_metric(summary, "TransactionCost", "Commission", default=0.0)
    slippage = _number_metric(summary, "SlippageCost", default=0.0)
    total_capital = _number_metric(summary, "TotalCapital", default=200000.0)
    final_equity = summary.get("FinalEquity")
    final_equity_val = float(final_equity) if isinstance(final_equity, (int, float)) else None
    net_pnl_val = round(final_equity_val - total_capital, 2) if final_equity_val is not None else None
    drawdown_duration_bars = _optional_number_metric(summary, "DrawdownDurationBars", "MaxDrawdownBars")
    drawdown_duration_days = _optional_number_metric(summary, "DrawdownDurationDays", "MaxDrawdownDays")
    average_hold_bars = _number_metric(summary, "AvgHoldBars", "AverageHoldBars")
    turnover_pct = _number_metric(summary, "TurnoverPct")
    original_currency = str(run.get("report_currency") or run.get("market_data_currency") or "")

    return {
        "optimization": {},
        "validation": _to_jsonable(summary),
        "performance": {
            "cumulative_return_pct": net_return,
            "annual_return_pct": annual_return,
            "benchmark_return_pct": benchmark_return,
            "excess_return_pct": _number_metric(summary, "StrategyVsBuyHold", default=net_return - benchmark_return),
            "original_currency_return_pct": net_return,
            "cny_return_pct": None,
            "original_currency": original_currency,
            "converted_currency": "CNY" if original_currency and original_currency.upper() != "CNY" else original_currency,
            "total_capital": total_capital,
            "final_equity": final_equity_val,
            "net_pnl": net_pnl_val,
        },
        "risk": {
            "max_drawdown_pct": max_drawdown,
            "max_drawdown_amount": round(total_capital * max_drawdown / 100, 2) if max_drawdown else 0.0,
            "annual_volatility_pct": volatility,
            "downside_volatility_pct": None,
            "drawdown_duration_bars": drawdown_duration_bars,
            "drawdown_duration_days": drawdown_duration_days,
        },
        "risk_adjusted": {
            "sharpe_ratio": sharpe,
            "sortino_ratio": _number_metric(summary, "SortinoRatio", "Sortino", default=0.0),
            "calmar_ratio": _number_metric(summary, "CalmarRatio", "Calmar", default=0.0),
        },
        "trade_quality": {
            "win_rate_pct": win_rate,
            "profit_loss_ratio": _number_metric(summary, "ProfitLossRatio", "ProfitFactor"),
            "average_hold_bars": average_hold_bars,
            "turnover_pct": turnover_pct,
            "trade_count": trade_count,
            "transaction_cost": fee,
            "slippage_cost": slippage,
            "average_win_amount": _number_metric(summary, "AvgWinAmount", "AverageWinAmount", default=0.0),
            "average_loss_amount": _number_metric(summary, "AvgLossAmount", "AverageLossAmount", default=0.0),
            "gross_profit": _number_metric(summary, "GrossProfit", default=0.0),
            "gross_loss": _number_metric(summary, "GrossLoss", default=0.0),
            "profit_factor": _number_metric(summary, "ProfitFactor"),
        },
        "capital": {
            "total_capital": total_capital,
            "final_equity": final_equity_val,
            "net_pnl": net_pnl_val,
            "position_sizing_kind": str(summary.get("PositionSizingKind") or "full"),
            "risk_per_trade_pct": summary.get("RiskPerTradePct"),
        },
        "explainability": {
            "indicator_specs": [],
            "uses_fx": False,
            "uses_rates": False,
            "macro_series_used": [],
            "sample_split": {
                "validation_start": str(run.get("validation_start") or ""),
                "validation_end": str(run.get("validation_end") or ""),
                "in_sample_window": {},
            },
            "parameter_search_summary": {
                "best_score": None,
                "walk_forward_window_count": 0,
            },
            "signal": {
                "signal_key": signal_key,
                "display_name": signal_display_name,
                "entry_event_types": list(run.get("entry_event_types") or []),
                "exit_event_types": list(run.get("exit_event_types") or []),
                "event_count": int(run.get("signal_event_count") or 0),
            },
        },
        # 子任务 1：持仓期峰值 / 谷值过程指标。``summary`` 里已经
        # 带了 6 个 Peak*InWindow / Trough*InWindow 字段（来自引擎层
        # _build_summary），此处直接透传，等同 WorkPool 路径。
        "extra": {
            "price_basis": summary.get("PriceBasis"),
            "execution_timing": summary.get("ExecutionTiming"),
            "accounting_model": summary.get("AccountingModel"),
            "peak_equity_in_window": summary.get("PeakEquityInWindow"),
            "trough_equity_in_window": summary.get("TroughEquityInWindow"),
            "peak_return_pct_in_window": summary.get("PeakReturnPctInWindow"),
            "trough_return_pct_in_window": summary.get("TroughReturnPctInWindow"),
            "peak_bar_time_in_window": summary.get("PeakBarTimeInWindow"),
            "trough_bar_time_in_window": summary.get("TroughBarTimeInWindow"),
        },
    }
