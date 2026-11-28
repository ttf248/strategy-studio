from __future__ import annotations

"""策略实验编排服务。"""

from dataclasses import dataclass
from datetime import UTC, datetime
import re

from strategy_studio.core.cache import TTLCache
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.experiments import (
    create_strategy_experiment,
    create_strategy_experiment_run,
    get_strategy_experiment,
    get_strategy_experiment_run_by_job_id,
    list_strategy_experiments,
)
from strategy_studio.domains.backtests.service import BacktestRequest, enqueue_backtest_request

_experiments_list_cache = TTLCache(default_ttl_seconds=15.0)


@dataclass(frozen=True)
class StrategyExperimentRunRequest:
    symbol: str
    interval: str | None = None
    backtest_mode: str = "strategy"
    strategy_kind: str | None = None
    signal_key: str | None = None
    signal_parameters: dict[str, object] | None = None
    entry_event_types: list[str] | None = None
    exit_event_types: list[str] | None = None
    market_data_provider: str | None = None
    market_data_adjustment_kind: str | None = None
    validation_start: str | None = None
    validation_end: str | None = None
    lookback_days: int | None = None
    validation_ratio: float | None = None
    execution_profile: str | None = None
    commission_bps: float | None = None
    slippage_bps: float | None = None
    max_position_ratio: float | None = None
    stop_loss_pct: float | None = None
    cooldown_bars: int | None = None
    benchmark: str | None = None
    left_side_policy: str | None = None
    force_exit_loss_pct: float | None = None
    jobs: int | None = None
    template_id: int | None = None
    template_snapshot: dict[str, object] | None = None
    parameter_space: dict[str, object] | None = None
    run_label: str | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _format_timestamp(value: datetime | None) -> str:
    return value.isoformat(sep=" ") if value else ""


def _normalize_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    normalized = [str(item).strip() for item in tags if str(item).strip()]
    return list(dict.fromkeys(normalized))


def _experiment_key(experiment_name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", experiment_name.strip().lower()).strip("-")
    slug = slug[:32] or "experiment"
    return f"{slug}-{_utc_now().strftime('%Y%m%d%H%M%S')}"


def _to_backtest_request(run_request: StrategyExperimentRunRequest) -> BacktestRequest:
    return BacktestRequest(
        symbol=run_request.symbol,
        interval=run_request.interval,
        backtest_mode=run_request.backtest_mode,
        strategy_kind=run_request.strategy_kind,
        signal_key=run_request.signal_key,
        signal_parameters=run_request.signal_parameters,
        entry_event_types=run_request.entry_event_types,
        exit_event_types=run_request.exit_event_types,
        market_data_provider=run_request.market_data_provider,
        market_data_adjustment_kind=run_request.market_data_adjustment_kind,
        validation_start=run_request.validation_start,
        validation_end=run_request.validation_end,
        lookback_days=run_request.lookback_days,
        validation_ratio=run_request.validation_ratio,
        execution_profile=run_request.execution_profile,
        commission_bps=run_request.commission_bps,
        slippage_bps=run_request.slippage_bps,
        max_position_ratio=run_request.max_position_ratio,
        stop_loss_pct=run_request.stop_loss_pct,
        cooldown_bars=run_request.cooldown_bars,
        benchmark=run_request.benchmark,
        left_side_policy=run_request.left_side_policy,
        force_exit_loss_pct=run_request.force_exit_loss_pct,
        jobs=run_request.jobs,
        template_id=run_request.template_id,
        template_snapshot=run_request.template_snapshot,
        parameter_space=run_request.parameter_space,
    )


def _request_snapshot(run_request: StrategyExperimentRunRequest) -> dict[str, object]:
    return {
        "symbol": run_request.symbol,
        "interval": run_request.interval,
        "backtest_mode": run_request.backtest_mode,
        "strategy_kind": run_request.strategy_kind,
        "signal_key": run_request.signal_key,
        "signal_parameters": run_request.signal_parameters,
        "entry_event_types": run_request.entry_event_types,
        "exit_event_types": run_request.exit_event_types,
        "market_data_provider": run_request.market_data_provider,
        "market_data_adjustment_kind": run_request.market_data_adjustment_kind,
        "validation_start": run_request.validation_start,
        "validation_end": run_request.validation_end,
        "lookback_days": run_request.lookback_days,
        "validation_ratio": run_request.validation_ratio,
        "execution_profile": run_request.execution_profile,
        "commission_bps": run_request.commission_bps,
        "slippage_bps": run_request.slippage_bps,
        "max_position_ratio": run_request.max_position_ratio,
        "stop_loss_pct": run_request.stop_loss_pct,
        "cooldown_bars": run_request.cooldown_bars,
        "benchmark": run_request.benchmark,
        "left_side_policy": run_request.left_side_policy,
        "force_exit_loss_pct": run_request.force_exit_loss_pct,
        "jobs": run_request.jobs,
        "template_id": run_request.template_id,
        "template_snapshot": run_request.template_snapshot,
        "parameter_space": run_request.parameter_space,
    }


def _effective_run_status(run) -> str:
    if str(getattr(run, "status", "")) in {"succeeded", "failed", "cancelled"}:
        return str(run.status)
    if getattr(run, "backtest_job", None) is not None:
        return str(run.backtest_job.status or run.status)
    return str(run.status or "queued")


def _effective_report_id(run) -> int | None:
    if getattr(run, "report", None) is not None:
        return int(run.report.id)
    if getattr(run, "backtest_job", None) is not None and getattr(run.backtest_job, "reports", None):
        return int(run.backtest_job.reports[0].id)
    if getattr(run, "report_id", None) is not None:
        return int(run.report_id)
    return None


def _derive_experiment_status(statuses: list[str]) -> str:
    if not statuses:
        return "queued"
    status_set = set(statuses)
    has_active = bool(status_set & {"queued", "running", "cancel_requested"})
    has_failed = bool(status_set & {"failed", "cancelled"})
    has_succeeded = "succeeded" in status_set
    if status_set <= {"queued"}:
        return "queued"
    if has_active:
        if has_failed:
            return "partial_failed"
        if has_succeeded:
            return "running"
        return "running" if status_set & {"running", "cancel_requested"} else "queued"
    if status_set == {"succeeded"}:
        return "succeeded"
    if has_failed and not has_succeeded:
        return "failed"
    return "partial_failed"


def _build_experiment_summary(experiment) -> dict[str, object]:
    runs = sorted(getattr(experiment, "runs", []), key=lambda item: int(item.run_order))
    status_counts: dict[str, int] = {}
    backtest_job_ids: list[int] = []
    report_ids: list[int] = []
    for run in runs:
        status = _effective_run_status(run)
        status_counts[status] = status_counts.get(status, 0) + 1
        if getattr(run, "backtest_job_id", None):
            backtest_job_ids.append(int(run.backtest_job_id))
        report_id = _effective_report_id(run)
        if report_id is not None:
            report_ids.append(report_id)
    return {
        "run_count": len(runs),
        "status_counts": status_counts,
        "backtest_job_ids": backtest_job_ids,
        "report_ids": list(dict.fromkeys(report_ids)),
    }


def _serialize_experiment_run(run) -> dict[str, object]:
    return {
        "id": int(run.id),
        "run_order": int(run.run_order),
        "run_label": str(run.run_label or ""),
        "status": _effective_run_status(run),
        "symbol": str(run.symbol),
        "interval": str(run.interval),
        "strategy_kind": str(run.strategy_kind),
        "backtest_job_id": int(run.backtest_job_id) if run.backtest_job_id is not None else None,
        "report_id": _effective_report_id(run),
        "request_payload": dict(run.request_payload_json or {}),
        "result_summary": dict(run.result_summary_json or {}),
        "error_message": str(run.error_message or ""),
        "created_at": _format_timestamp(run.created_at),
        "updated_at": _format_timestamp(run.updated_at),
    }


def _serialize_experiment(experiment) -> dict[str, object]:
    summary = _build_experiment_summary(experiment)
    statuses: list[str] = []
    for status, count in summary["status_counts"].items():
        statuses.extend([status] * int(count))
    return {
        "id": int(experiment.id),
        "experiment_key": str(experiment.experiment_key),
        "experiment_name": str(experiment.experiment_name),
        "status": _derive_experiment_status(statuses),
        "requested_by": str(experiment.requested_by),
        "experiment_kind": str(getattr(experiment, "experiment_kind", "ad_hoc")),
        "symbol_pool_key": str(getattr(experiment, "symbol_pool_key", "")),
        "is_library_visible": bool(getattr(experiment, "is_library_visible", False)),
        "description": str(experiment.description or ""),
        "tags": list(experiment.tags_json or []),
        "config": dict(experiment.config_json or {}),
        "summary": summary,
        "created_at": _format_timestamp(experiment.created_at),
        "updated_at": _format_timestamp(experiment.updated_at),
        "runs": [_serialize_experiment_run(run) for run in sorted(experiment.runs, key=lambda item: int(item.run_order))],
    }


def _persist_experiment_state(experiment) -> None:
    summary = _build_experiment_summary(experiment)
    statuses: list[str] = []
    for status, count in summary["status_counts"].items():
        statuses.extend([status] * int(count))
    experiment.status = _derive_experiment_status(statuses)
    experiment.summary_json = summary


def submit_strategy_experiment(
    *,
    experiment_name: str,
    run_requests: list[StrategyExperimentRunRequest],
    description: str = "",
    requested_by: str = "api",
    tags: list[str] | None = None,
    config: dict[str, object] | None = None,
    experiment_kind: str = "ad_hoc",
    symbol_pool_key: str = "",
    is_library_visible: bool = False,
) -> dict[str, object]:
    normalized_name = experiment_name.strip()
    if not normalized_name:
        raise ValueError("experiment_name 不能为空。")
    if not run_requests:
        raise ValueError("实验至少需要 1 个运行请求。")

    normalized_tags = _normalize_tags(tags)
    with open_session() as session:
        experiment = create_strategy_experiment(
            session,
            experiment_key=_experiment_key(normalized_name),
            experiment_name=normalized_name,
            requested_by=requested_by,
            description=description.strip(),
            tags_json=normalized_tags,
            config_json=dict(config or {}),
            summary_json={"run_count": 0, "status_counts": {}},
        )
        experiment.experiment_kind = experiment_kind
        experiment.symbol_pool_key = symbol_pool_key
        experiment.is_library_visible = is_library_visible
        for index, run_request in enumerate(run_requests, start=1):
            run_label = str(run_request.run_label or f"run_{index}")
            try:
                job = enqueue_backtest_request(session, _to_backtest_request(run_request))
                payload = dict(job.request_payload_json or {})
                create_strategy_experiment_run(
                    session,
                    experiment=experiment,
                    run_order=index,
                    run_label=run_label,
                    status=str(job.status),
                    symbol=str(payload.get("symbol") or run_request.symbol).upper(),
                    interval=str(payload.get("interval") or run_request.interval or ""),
                    strategy_kind=str(payload.get("strategy_kind") or run_request.strategy_kind or ""),
                    backtest_job_id=int(job.id),
                    request_payload_json=payload,
                )
            except Exception as exc:
                create_strategy_experiment_run(
                    session,
                    experiment=experiment,
                    run_order=index,
                    run_label=run_label,
                    status="failed",
                    symbol=run_request.symbol.upper(),
                    interval=str(run_request.interval or ""),
                    strategy_kind=str(run_request.strategy_kind or ""),
                    request_payload_json=_request_snapshot(run_request),
                    error_message=str(exc),
                )
        _persist_experiment_state(experiment)
        session.commit()
        _experiments_list_cache.invalidate()
        return _serialize_experiment(experiment)


def fetch_strategy_experiments(limit: int = 50) -> list[dict[str, object]]:
    cache_key = f"list:{limit}"
    cached = _experiments_list_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        experiments = list_strategy_experiments(session, limit=limit)
        result = [_serialize_experiment(item) for item in experiments]
        _experiments_list_cache.set(cache_key, result)
        return result


def fetch_strategy_experiment_detail(experiment_id: int) -> dict[str, object] | None:
    with open_session() as session:
        experiment = get_strategy_experiment(session, experiment_id)
        if experiment is None:
            return None
        return _serialize_experiment(experiment)


def _batch_metrics(payload: dict[str, object]) -> dict[str, object]:
    """从子报告标准指标生成横截面汇总，不伪造组合净值。"""

    succeeded = [run for run in payload.get("runs", []) if run.get("status") == "succeeded"]
    returns: list[float] = []
    drawdowns: list[float] = []
    for run in succeeded:
        summary = dict(run.get("result_summary") or {})
        performance = dict(summary.get("performance") or {})
        risk = dict(summary.get("risk") or {})
        # _build_standard_report_metrics 写入 cumulative_return_pct；早期版本
        # 写 net_return_pct，兼容两种 schema。
        returns.append(
            float(performance.get("cumulative_return_pct") or performance.get("net_return_pct") or 0.0)
        )
        drawdowns.append(float(risk.get("max_drawdown_pct") or 0.0))
    return {
        "completed_count": len(succeeded),
        "average_return_pct": round(sum(returns) / len(returns), 4) if returns else 0.0,
        "positive_count": sum(1 for value in returns if value > 0),
        "best_return_pct": max(returns) if returns else 0.0,
        "worst_return_pct": min(returns) if returns else 0.0,
        "average_drawdown_pct": round(sum(drawdowns) / len(drawdowns), 4) if drawdowns else 0.0,
    }


def fetch_report_batches(limit: int = 50) -> list[dict[str, object]]:
    # 实验列表由缓存共享；批次专用字段只装饰本次响应，不能写回共享字典。
    batches = [{**item, "metrics": _batch_metrics(item)}
               for item in fetch_strategy_experiments(limit=max(limit * 3, 50)) if item["is_library_visible"]]
    return batches[:limit]


def fetch_report_batch_detail(experiment_id: int) -> dict[str, object] | None:
    payload = fetch_strategy_experiment_detail(experiment_id)
    if payload is None or not payload["is_library_visible"]:
        return None
    payload["metrics"] = _batch_metrics(payload)
    return payload


def sync_experiment_run_outcome(
    session,
    *,
    backtest_job_id: int,
    status: str,
    report_id: int | None = None,
    result_summary_json: dict[str, object] | None = None,
    error_message: str | None = None,
) -> None:
    run = get_strategy_experiment_run_by_job_id(session, backtest_job_id)
    if run is None:
        return
    run.status = status
    if report_id is not None:
        run.report_id = int(report_id)
    if result_summary_json is not None:
        run.result_summary_json = dict(result_summary_json)
    if error_message is not None:
        run.error_message = error_message
    _persist_experiment_state(run.experiment)
