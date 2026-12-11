from __future__ import annotations

"""策略实验仓储。"""

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload, selectinload

from strategy_studio.persistence.models import BacktestJob, BacktestReport, StrategyExperiment, StrategyExperimentRun


def create_strategy_experiment(
    session: Session,
    *,
    experiment_key: str,
    experiment_name: str,
    requested_by: str,
    description: str,
    tags_json: list[str],
    config_json: dict[str, object],
    summary_json: dict[str, object],
) -> StrategyExperiment:
    experiment = StrategyExperiment(
        experiment_key=experiment_key,
        experiment_name=experiment_name,
        status="queued",
        requested_by=requested_by,
        description=description,
        tags_json=tags_json,
        config_json=config_json,
        summary_json=summary_json,
    )
    session.add(experiment)
    session.flush()
    return experiment


def create_strategy_experiment_run(
    session: Session,
    *,
    experiment: StrategyExperiment,
    run_order: int,
    run_label: str,
    status: str,
    symbol: str,
    interval: str,
    strategy_kind: str,
    request_payload_json: dict[str, object],
    backtest_job_id: int | None = None,
    report_id: int | None = None,
    result_summary_json: dict[str, object] | None = None,
    error_message: str = "",
) -> StrategyExperimentRun:
    run = StrategyExperimentRun(
        experiment_id=experiment.id,
        run_order=run_order,
        run_label=run_label,
        status=status,
        symbol=symbol,
        interval=interval,
        strategy_kind=strategy_kind,
        backtest_job_id=backtest_job_id,
        report_id=report_id,
        request_payload_json=request_payload_json,
        result_summary_json=result_summary_json or {},
        error_message=error_message,
    )
    session.add(run)
    session.flush()
    return run


def _experiment_read_options():
    """实验响应只消费任务状态与报告 ID；批量加载报告回退，避免逐任务懒加载。"""
    return (
        selectinload(StrategyExperiment.runs)
        .joinedload(StrategyExperimentRun.backtest_job).load_only(BacktestJob.status)
        .selectinload(BacktestJob.reports).load_only(BacktestReport.id),
        selectinload(StrategyExperiment.runs)
        .joinedload(StrategyExperimentRun.report).load_only(BacktestReport.id),
    )


def list_strategy_experiments(session: Session, limit: int | None = 100) -> list[StrategyExperiment]:
    statement = (
        select(StrategyExperiment)
        .options(*_experiment_read_options())
        .order_by(StrategyExperiment.created_at.desc(), StrategyExperiment.id.desc())
    )
    if limit is not None:
        statement = statement.limit(limit)
    return session.scalars(statement).all()


def get_strategy_experiment(session: Session, experiment_id: int) -> StrategyExperiment | None:
    return session.scalar(
        select(StrategyExperiment)
        .options(*_experiment_read_options())
        .where(StrategyExperiment.id == experiment_id)
    )


def get_strategy_experiment_run_by_job_id(session: Session, backtest_job_id: int) -> StrategyExperimentRun | None:
    return session.scalar(
        select(StrategyExperimentRun)
        .options(joinedload(StrategyExperimentRun.experiment))
        .where(StrategyExperimentRun.backtest_job_id == backtest_job_id)
    )
