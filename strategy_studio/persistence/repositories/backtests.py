from __future__ import annotations

"""回测任务与报告仓储。"""

from bisect import bisect_left
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from strategy_studio.persistence.models import (
    BacktestEquityCurve,
    BacktestEvent,
    BacktestJob,
    BacktestReport,
    BacktestTrade,
    Instrument,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def create_backtest_job(session: Session, payload: dict[str, object]) -> BacktestJob:
    job = BacktestJob(request_payload_json=payload, status="queued", progress_pct=0.0, runtime_details_json={})
    session.add(job)
    session.flush()
    return job


def list_backtest_jobs(session: Session, limit: int | None = 100) -> list[BacktestJob]:
    statement = (
        select(BacktestJob)
        # 任务行只展示报告入口；job_id 还供批量删除同步会话中的报告状态。
        # 指标、参数与产物由报告详情读取。
        .options(selectinload(BacktestJob.reports).load_only(
            BacktestReport.id,
            BacktestReport.job_id,
            BacktestReport.report_name,
            BacktestReport.strategy_kind,
            BacktestReport.backtest_mode,
            BacktestReport.signal_key,
            BacktestReport.interval,
        ))
        .order_by(BacktestJob.submitted_at.desc())
    )
    if limit is not None:
        statement = statement.limit(limit)
    return session.scalars(statement).all()


def count_backtest_jobs_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(select(BacktestJob.status, func.count()).group_by(BacktestJob.status)).all()
    return {str(status): int(count) for status, count in rows}


# 轻量聚合：仅取 status / job_type / JSONB 关键字段，避免 list_backtest_jobs
# + selectinload(reports) 在首屏/工作台做 N+1 抓取。专供 ``summarize_backtest_jobs``
# 这样的 Python 端 Counter 逻辑，单次 SQL 把全部字段压平成元组返回。
_SUMMARY_PAYLOAD_KEYS = (
    "interval",
    "strategy_kind",
    "symbol",
    "market_data_provider",
    "market_data_adjustment_kind",
)


def stream_backtest_jobs_for_summary(
    session: Session,
    limit: int | None = None,
) -> list[dict[str, object]]:
    """只投影 ``summarize_backtest_jobs`` 需要的字段；不加载 reports 关系。

    字段含义见 ``_SUMMARY_PAYLOAD_KEYS``；``submitted_at`` / ``completed_at``
    用于计算 latest_*_at，``status`` / ``job_type`` 直接 GROUP BY 即可。
    """

    payload_columns = [
        BacktestJob.request_payload_json[key].astext.label(key)
        for key in _SUMMARY_PAYLOAD_KEYS
    ]
    statement = (
        select(
            BacktestJob.id,
            BacktestJob.status,
            BacktestJob.job_type,
            *payload_columns,
            BacktestJob.submitted_at,
            BacktestJob.completed_at,
        )
        .order_by(BacktestJob.submitted_at.desc())
    )
    if limit is not None:
        statement = statement.limit(limit)
    rows = session.execute(statement).all()
    return [
        {
            "id": int(row.id),
            "status": str(row.status or ""),
            "job_type": str(row.job_type or ""),
            "interval": str(getattr(row, "interval", "") or ""),
            "strategy_kind": str(getattr(row, "strategy_kind", "") or ""),
            "symbol": str(getattr(row, "symbol", "") or ""),
            "provider_key": str(getattr(row, "market_data_provider", "") or ""),
            "adjustment_kind": str(getattr(row, "market_data_adjustment_kind", "") or ""),
            "submitted_at": row.submitted_at,
            "completed_at": row.completed_at,
        }
        for row in rows
    ]


def stream_reports_for_summary(session: Session) -> list[dict[str, object]]:
    """只投影 ``summarize_reports`` 需要的字段；不加载 instrument 关系。

    替代 ``list_reports(limit=None) + serialize_report_summary`` 这样的"全表
    加载 + 全量序列化"路径。报告量大时（千条以上）这一步骤能从 O(N) JSON 解析
    降到单次 SQL 投影。
    """

    statement = select(
        BacktestReport.id,
        BacktestReport.interval,
        BacktestReport.strategy_kind,
        BacktestReport.created_at,
        BacktestReport.summary_metrics_json["validation"]["NetReturnPct"].astext.label("net_return_pct_text"),
        BacktestReport.summary_metrics_json["validation"]["ReturnPct"].astext.label("return_pct_text"),
        Instrument.exchange.label("instrument_exchange"),
        Instrument.symbol.label("instrument_symbol"),
        Instrument.asset_type.label("instrument_asset_type"),
        BacktestReport.artifacts_json["market_data_provider"].astext.label("market_data_provider"),
        BacktestReport.artifacts_json["market_data_adjustment_kind"].astext.label("market_data_adjustment_kind"),
        BacktestReport.artifacts_json["data_source_kind"].astext.label("data_source_kind"),
    ).join(Instrument, Instrument.id == BacktestReport.instrument_id)
    rows = session.execute(statement).all()
    parsed: list[dict[str, object]] = []
    for row in rows:
        try:
            net_return = float(row.net_return_pct_text) if row.net_return_pct_text else None
        except (TypeError, ValueError):
            try:
                net_return = float(row.return_pct_text) if row.return_pct_text else None
            except (TypeError, ValueError):
                net_return = None
        parsed.append(
            {
                "id": int(row.id),
                "interval": str(row.interval or ""),
                "strategy_kind": str(row.strategy_kind or ""),
                "exchange": str(row.instrument_exchange or ""),
                "symbol": str(row.instrument_symbol or ""),
                "asset_type": str(row.instrument_asset_type or ""),
                "provider_key": str(getattr(row, "market_data_provider", "") or ""),
                "adjustment_kind": str(getattr(row, "market_data_adjustment_kind", "") or ""),
                "data_source_kind": str(getattr(row, "data_source_kind", "") or ""),
                "created_at": row.created_at,
                "validation_net_return_pct": net_return,
            }
        )
    return parsed


def count_queued_jobs_ahead(session: Session, job: BacktestJob) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(BacktestJob)
            .where(BacktestJob.status == "queued")
            .where(
                (BacktestJob.submitted_at < job.submitted_at)
                | ((BacktestJob.submitted_at == job.submitted_at) & (BacktestJob.id < job.id))
            )
        )
        or 0
    )


def get_backtest_queue_positions(session: Session, jobs: list[BacktestJob]) -> dict[int, int]:
    """一次读取队列排序键，按已加载任务的时间与 ID 计算全局位置。"""

    queued_jobs = [job for job in jobs if job.status == "queued"]
    if not queued_jobs:
        return {}
    if len(queued_jobs) == 1:
        job = queued_jobs[0]
        # 单个目标直接聚合，避免为一次排名搬运整个队列前缀。
        return {job.id: count_queued_jobs_ahead(session, job) + 1}
    targets = [(job.submitted_at, job.id) for job in queued_jobs]
    latest_time, latest_id = max(targets)
    # 只需最晚目标之前的队列前缀。目标已被领取、删除或改期时，仍按列表
    # 读取到的排序键计数，保持原逐任务 count(... before target) + 1 的含义。
    statement = (
        select(BacktestJob.submitted_at, BacktestJob.id)
        .where(BacktestJob.status == "queued")
        .where(
            (BacktestJob.submitted_at < latest_time)
            | ((BacktestJob.submitted_at == latest_time) & (BacktestJob.id < latest_id))
        )
        .order_by(BacktestJob.submitted_at, BacktestJob.id)
    )
    queue_keys = [(row.submitted_at, row.id) for row in session.execute(statement)]
    return {job_id: bisect_left(queue_keys, (submitted_at, job_id)) + 1 for submitted_at, job_id in targets}


def get_backtest_job(session: Session, job_id: int) -> BacktestJob | None:
    return session.scalar(select(BacktestJob).options(selectinload(BacktestJob.reports)).where(BacktestJob.id == job_id))


def claim_next_queued_job(session: Session) -> BacktestJob | None:
    statement = (
        select(BacktestJob)
        .where(BacktestJob.status == "queued")
        .order_by(BacktestJob.submitted_at)
        .with_for_update(skip_locked=True)
    )
    job = session.scalars(statement).first()
    if job is None:
        return None
    job.status = "running"
    job.progress_pct = 5.0
    job.started_at = utc_now()
    job.runtime_details_json = {}
    session.flush()
    return job


def mark_job_failed(session: Session, job: BacktestJob, error_message: str) -> None:
    job.status = "failed"
    job.progress_pct = 100.0
    job.error_message = error_message
    job.completed_at = utc_now()


def mark_job_cancel_requested(session: Session, job: BacktestJob) -> None:
    job.status = "cancel_requested"
    job.error_message = "用户请求取消任务。"
    session.flush()


def mark_job_cancelled(session: Session, job: BacktestJob, message: str = "任务已取消。") -> None:
    job.status = "cancelled"
    job.progress_pct = 100.0
    job.error_message = message
    job.completed_at = utc_now()
    session.flush()


def mark_job_completed(session: Session, job: BacktestJob) -> None:
    job.status = "succeeded"
    job.progress_pct = 100.0
    job.completed_at = utc_now()
    job.error_message = ""


def mark_job_progress(session: Session, job: BacktestJob, progress_pct: float) -> None:
    job.progress_pct = progress_pct


def create_backtest_report(
    session: Session,
    job: BacktestJob,
    instrument: Instrument,
    interval: str,
    strategy_kind: str,
    report_name: str,
    dataset_start: datetime,
    dataset_end: datetime,
    validation_start: str,
    summary_metrics: dict[str, object],
    parameters: dict[str, object],
    artifacts: dict[str, object],
    backtest_mode: str = "strategy",
    signal_key: str = "",
    signal_parameter_hash: str = "",
    validation_end: str = "",
) -> BacktestReport:
    report = BacktestReport(
        job_id=job.id,
        instrument_id=instrument.id,
        interval=interval,
        strategy_kind=strategy_kind,
        backtest_mode=backtest_mode,
        signal_key=signal_key,
        signal_parameter_hash=signal_parameter_hash,
        report_name=report_name,
        dataset_start=dataset_start,
        dataset_end=dataset_end,
        validation_start=validation_start,
        validation_end=validation_end,
        summary_metrics_json=summary_metrics,
        parameters_json=parameters,
        artifacts_json=artifacts,
    )
    session.add(report)
    session.flush()
    return report


def replace_report_details(
    session: Session,
    report: BacktestReport,
    equity_rows: list[dict[str, object]],
    trade_rows: list[dict[str, object]],
    event_rows: list[dict[str, object]],
) -> None:
    session.query(BacktestEquityCurve).filter(BacktestEquityCurve.report_id == report.id).delete()
    session.query(BacktestTrade).filter(BacktestTrade.report_id == report.id).delete()
    session.query(BacktestEvent).filter(BacktestEvent.report_id == report.id).delete()

    session.add_all(
        [
            BacktestEquityCurve(
                report_id=report.id,
                curve_time=row["curve_time"],
                equity=float(row["equity"]),
                drawdown_pct=float(row["drawdown_pct"]),
                return_pct=float(row["return_pct"]),
            )
            for row in equity_rows
        ]
    )
    session.add_all(
        [
            BacktestTrade(
                report_id=report.id,
                trade_time=row["trade_time"],
                side=str(row["side"]),
                price=float(row["price"]),
                quantity=int(row["quantity"]),
                amount=float(row["amount"]),
                fee=float(row["fee"]),
                slippage_cost=float(row["slippage_cost"]),
                trade_type=str(row["trade_type"]),
                note=str(row["note"]),
                pnl=float(row["pnl"]) if row.get("pnl") is not None else None,
                cumulative_pnl=float(row["cumulative_pnl"]) if row.get("cumulative_pnl") is not None else None,
                cumulative_return_pct=float(row["cumulative_return_pct"]) if row.get("cumulative_return_pct") is not None else None,
            )
            for row in trade_rows
        ]
    )
    session.add_all(
        [
            BacktestEvent(
                report_id=report.id,
                event_time=row["event_time"],
                event_type=str(row["event_type"]),
                price=float(row["price"]),
                payload_json=row["payload_json"],
            )
            for row in event_rows
        ]
    )


def list_reports(
    session: Session,
    limit: int | None = 100,
    *,
    sort: str = "latest",
    order: str = "desc",
    search: str | None = None,
    favorite_only: bool = False,
    principal_key: str | None = None,
    symbol: str | None = None,
    interval: str | None = None,
    experiment_id: int | None = None,
) -> list[BacktestReport]:
    """报告列表查询；支持排序 / 模糊搜索 / 收藏过滤。

    排序字段限定 ``latest / return / drawdown / sharpe``，默认按
    ``created_at desc``；其余值回落到默认排序。``search`` 模糊匹配
    ``report_name`` / ``instrument.symbol`` / ``strategy_kind`` 三列。
    ``favorite_only=True`` 时仅返回当前 principal 已收藏的报告。

    子任务 4 扩展：
    - ``symbol`` / ``interval`` 精确匹配标的与周期；
    - ``experiment_id`` 通过 ``StrategyExperimentRun`` 反向关联
      到 ``BacktestReport``，按"批量任务"维度过滤。
    """

    from strategy_studio.persistence.models import Instrument, ReportFavorite, StrategyExperimentRun

    statement = select(BacktestReport).options(joinedload(BacktestReport.instrument))
    statement = statement.where(BacktestReport.is_library_visible.is_(True))

    if favorite_only and principal_key:
        statement = statement.join(ReportFavorite, ReportFavorite.report_id == BacktestReport.id)
        statement = statement.where(ReportFavorite.principal_key == principal_key)

    if search or symbol:
        # search 与 symbol 都需要 join Instrument。
        statement = statement.join(Instrument, Instrument.id == BacktestReport.instrument_id)
    if search:
        pattern = f"%{search.strip()}%"
        statement = statement.where(
            (BacktestReport.report_name.ilike(pattern))
            | (Instrument.symbol.ilike(pattern))
            | (BacktestReport.strategy_kind.ilike(pattern))
            | (BacktestReport.signal_key.ilike(pattern))
        )
    if symbol:
        statement = statement.where(Instrument.symbol == symbol.strip().upper())
    if interval:
        statement = statement.where(BacktestReport.interval == interval.strip())
    if experiment_id is not None:
        statement = statement.join(
            StrategyExperimentRun,
            StrategyExperimentRun.report_id == BacktestReport.id,
        )
        statement = statement.where(StrategyExperimentRun.experiment_id == int(experiment_id))

    if sort == "return" and order == "asc":
        statement = statement.order_by(
            BacktestReport.summary_metrics_json["performance"]["net_return_pct"].astext.asc()
        )
    elif sort == "return":
        statement = statement.order_by(
            BacktestReport.summary_metrics_json["performance"]["net_return_pct"].astext.desc()
        )
    elif sort == "drawdown" and order == "asc":
        statement = statement.order_by(
            BacktestReport.summary_metrics_json["risk"]["max_drawdown_pct"].astext.desc()
        )
    elif sort == "drawdown":
        statement = statement.order_by(
            BacktestReport.summary_metrics_json["risk"]["max_drawdown_pct"].astext.asc()
        )
    elif sort == "sharpe" and order == "asc":
        statement = statement.order_by(
            BacktestReport.summary_metrics_json["risk_adjusted"]["sharpe_ratio"].astext.asc()
        )
    elif sort == "sharpe":
        statement = statement.order_by(
            BacktestReport.summary_metrics_json["risk_adjusted"]["sharpe_ratio"].astext.desc()
        )
    else:
        # 默认 / sort=latest：按 created_at
        if order == "asc":
            statement = statement.order_by(BacktestReport.created_at.asc())
        else:
            statement = statement.order_by(BacktestReport.created_at.desc())

    if limit is not None:
        statement = statement.limit(limit)
    return session.scalars(statement).all()


def get_report(session: Session, report_id: int) -> BacktestReport | None:
    return session.scalar(
        select(BacktestReport)
        .options(
            joinedload(BacktestReport.instrument),
            selectinload(BacktestReport.equity_curves),
            selectinload(BacktestReport.trades),
            selectinload(BacktestReport.events),
        )
        .where(BacktestReport.id == report_id)
    )


def list_reports_for_symbol(session: Session, symbol: str, limit: int = 8) -> list[BacktestReport]:
    """按合约读取最近报告，包含可通过 ID 访问的批次子报告。"""

    from strategy_studio.persistence.models import Instrument

    statement = (
        select(BacktestReport)
        .join(Instrument, Instrument.id == BacktestReport.instrument_id)
        .options(joinedload(BacktestReport.instrument))
        .where(Instrument.symbol == symbol.strip().upper())
        .order_by(BacktestReport.created_at.desc(), BacktestReport.id.desc())
        .limit(max(1, min(limit, 50)))
    )
    return list(session.scalars(statement).all())


def get_report_summary(session: Session, report_id: int) -> BacktestReport | None:
    return session.scalar(
        select(BacktestReport)
        .options(joinedload(BacktestReport.instrument))
        .where(BacktestReport.id == report_id)
    )


def delete_report(session: Session, report: BacktestReport) -> None:
    """删除单份报告；曲线、成交和事件明细依赖外键级联一并清理。"""

    session.delete(report)


def delete_backtest_job(session: Session, job: BacktestJob) -> int:
    """删除回测任务，并一并删除其挂载的报告。返回受影响的报告数。"""

    report_count = int(
        session.scalar(
            select(func.count())
            .select_from(BacktestReport)
            .where(BacktestReport.job_id == job.id)
        )
        or 0
    )
    session.query(BacktestReport).filter(BacktestReport.job_id == job.id).delete()
    session.delete(job)
    return report_count
