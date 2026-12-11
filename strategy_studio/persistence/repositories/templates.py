from __future__ import annotations

"""策略参数模板仓储。"""

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import BacktestReport, Instrument, StrategyParameterTemplate


def list_template_report_context(session: Session) -> list[dict[str, object]]:
    """模板页沿用最近 200 份可见报告，只读取关联展示需要的字段。"""
    statement = (
        select(
            BacktestReport.id, Instrument.symbol, BacktestReport.interval,
            BacktestReport.strategy_kind, BacktestReport.report_name, BacktestReport.created_at,
            BacktestReport.summary_metrics_json["validation"]["NetReturnPct"].label("validation_net_return_pct"),
        )
        .select_from(BacktestReport)
        .outerjoin(Instrument, Instrument.id == BacktestReport.instrument_id)
        .where(BacktestReport.is_library_visible.is_(True))
        .order_by(BacktestReport.created_at.desc())
        .limit(200)
    )
    return [
        {"id": row.id, "symbol": row.symbol, "interval": row.interval,
         "strategy_kind": row.strategy_kind, "report_name": row.report_name,
         "created_at": row.created_at.isoformat(sep=" "),
         "validation_net_return_pct": row.validation_net_return_pct}
        for row in session.execute(statement)
    ]


def list_strategy_templates(
    session: Session,
    strategy_kind: str | None = None,
    interval: str | None = None,
    active_only: bool = False,
    *,
    limit: int | None = None,
) -> list[StrategyParameterTemplate]:
    statement = select(StrategyParameterTemplate)
    if strategy_kind:
        statement = statement.where(StrategyParameterTemplate.strategy_kind == strategy_kind)
    if interval:
        statement = statement.where(StrategyParameterTemplate.interval == interval)
    if active_only:
        statement = statement.where(StrategyParameterTemplate.is_active.is_(True))
    statement = statement.order_by(
        StrategyParameterTemplate.strategy_kind,
        StrategyParameterTemplate.interval,
        StrategyParameterTemplate.is_default.desc(),
        StrategyParameterTemplate.template_name,
    )
    if limit is not None:
        statement = statement.limit(limit)
    return session.scalars(statement).all()


def get_strategy_template(session: Session, template_id: int) -> StrategyParameterTemplate | None:
    return session.get(StrategyParameterTemplate, template_id)


def get_strategy_template_by_key(session: Session, template_key: str) -> StrategyParameterTemplate | None:
    return session.scalars(select(StrategyParameterTemplate).where(StrategyParameterTemplate.template_key == template_key)).first()


def create_strategy_template(session: Session, payload: dict[str, object]) -> StrategyParameterTemplate:
    template = StrategyParameterTemplate(**payload)
    session.add(template)
    session.flush()
    return template


def update_strategy_template(
    session: Session,
    template: StrategyParameterTemplate,
    payload: dict[str, object],
) -> StrategyParameterTemplate:
    for key, value in payload.items():
        setattr(template, key, value)
    session.flush()
    return template


def delete_strategy_template(session: Session, template: StrategyParameterTemplate) -> None:
    """硬删除模板；调用方负责先校验依赖（默认模板 / 引用报告数）。"""

    session.execute(delete(StrategyParameterTemplate).where(StrategyParameterTemplate.id == template.id))
    session.flush()


def count_reports_using_template(session: Session, template_id: int) -> int:
    """统计引用该模板的报告数量（基于 ``parameters_json.template_id``）。"""

    statement = select(func.count()).select_from(BacktestReport).where(
        BacktestReport.parameters_json["template_id"].astext == str(template_id)
    )
    return int(session.execute(statement).scalar() or 0)


def clear_default_template_flag(
    session: Session,
    strategy_kind: str,
    interval: str,
    exclude_id: int | None = None,
) -> None:
    statement = (
        update(StrategyParameterTemplate)
        .where(
            StrategyParameterTemplate.strategy_kind == strategy_kind,
            StrategyParameterTemplate.interval == interval,
            StrategyParameterTemplate.is_default.is_(True),
        )
        .values(is_default=False)
    )
    if exclude_id is not None:
        statement = statement.where(StrategyParameterTemplate.id != exclude_id)
    session.execute(statement)
