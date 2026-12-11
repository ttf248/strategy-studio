from __future__ import annotations

from strategy_studio.domains.reports.queries import _build_experiment_summary, _derive_experiment_status, _experiments_list_cache, _serialize_experiment

"""策略实验编排服务。"""

from dataclasses import dataclass
from datetime import UTC, datetime
import re

from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.experiments import create_strategy_experiment, create_strategy_experiment_run, get_strategy_experiment, get_strategy_experiment_run_by_job_id
from strategy_studio.domains.backtests.service import BacktestRequest, enqueue_backtest_request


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
