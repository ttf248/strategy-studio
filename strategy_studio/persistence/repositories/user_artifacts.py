from __future__ import annotations

"""用户级资料仓储。

集中存放报告导出 / 分享 / 收藏 / 备注与模板版本五张表的 CRUD 入口。
所有函数都以 :class:`Session` 作为首个参数，遵循项目内其他仓储的风格
（``repositories/backtests.py`` / ``repositories/templates.py``）。

约定：
- 收藏 / 备注 / 分享使用 ``principal_key`` 作为逻辑隔离维度；
- 重复添加收藏走 ``INSERT ... ON CONFLICT DO NOTHING`` 语义，由调用层负责；
- 模板版本自增 ``version``，由 ``record_template_revision`` 集中处理。
"""

from datetime import UTC, datetime
from typing import Iterable

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import (
    BacktestReport,
    ReportArtifactExport,
    ReportFavorite,
    ReportNote,
    ReportShare,
    StrategyParameterTemplate,
    TemplateRevision,
)


# ---------------------------------------------------------------------------
# 报告导出产物
# ---------------------------------------------------------------------------


def create_export_record(
    session: Session,
    *,
    report_id: int,
    principal_key: str,
    format: str,
    payload_path: str,
    status: str = "completed",
    error_message: str = "",
    requested_by: str | None = None,
) -> ReportArtifactExport:
    """新增一条导出记录。

    :param report_id: 关联的报告主键；不存在时由调用层先校验。
    :param principal_key: 操作人。
    :param format: ``"pdf"`` / ``"csv"``。
    :param payload_path: 实际文件路径，存放在 ``outputs/exports/`` 下。
    :param status: ``completed`` / ``failed`` 等终态标签。
    :param error_message: 仅失败时填写。
    :param requested_by: 与 principal 一致时无需重复传，留给运维场景。
    """

    record = ReportArtifactExport(
        report_id=report_id,
        principal_key=principal_key,
        format=format,
        payload_path=payload_path,
        status=status,
        error_message=error_message,
        requested_by=requested_by or principal_key,
    )
    session.add(record)
    session.flush()
    return record


def list_export_records(
    session: Session,
    *,
    report_id: int,
    principal_key: str | None = None,
    limit: int = 50,
) -> list[ReportArtifactExport]:
    """列出某份报告最近的导出记录（按时间倒序）。"""

    statement = select(ReportArtifactExport).where(ReportArtifactExport.report_id == report_id)
    if principal_key:
        statement = statement.where(ReportArtifactExport.principal_key == principal_key)
    statement = statement.order_by(ReportArtifactExport.created_at.desc()).limit(limit)
    return list(session.scalars(statement))


# ---------------------------------------------------------------------------
# 报告分享链接
# ---------------------------------------------------------------------------


def create_share_record(
    session: Session,
    *,
    report_id: int,
    principal_key: str,
    share_token: str,
    expires_at: datetime,
) -> ReportShare:
    """插入一条分享链接。"""

    record = ReportShare(
        report_id=report_id,
        principal_key=principal_key,
        share_token=share_token,
        expires_at=expires_at,
    )
    session.add(record)
    session.flush()
    return record


def get_share_by_token(session: Session, token: str) -> ReportShare | None:
    return session.scalars(select(ReportShare).where(ReportShare.share_token == token)).first()


def revoke_share(session: Session, record: ReportShare) -> ReportShare:
    record.revoked_at = datetime.now(UTC)
    session.flush()
    return record


def list_active_shares(
    session: Session,
    *,
    report_id: int,
    principal_key: str,
) -> list[ReportShare]:
    """列出当前 principal 对某份报告的未撤销未过期分享。"""

    now = datetime.now(UTC)
    statement = (
        select(ReportShare)
        .where(
            ReportShare.report_id == report_id,
            ReportShare.principal_key == principal_key,
            ReportShare.revoked_at.is_(None),
            ReportShare.expires_at > now,
        )
        .order_by(ReportShare.created_at.desc())
    )
    return list(session.scalars(statement))


# ---------------------------------------------------------------------------
# 用户级收藏
# ---------------------------------------------------------------------------


def add_favorite(
    session: Session,
    *,
    principal_key: str,
    report_id: int,
) -> ReportFavorite:
    """幂等添加收藏。

    重复添加同一份报告不会抛异常：PostgreSQL 通过 ``ON CONFLICT DO NOTHING``
    实现幂等；SQLite（开发用 / 测试用）则跳过冲突行。
    """

    insert_stmt = pg_insert(ReportFavorite).values(
        principal_key=principal_key, report_id=report_id
    )
    insert_stmt = insert_stmt.on_conflict_do_nothing(
        index_elements=["principal_key", "report_id"]
    )
    session.execute(insert_stmt)
    session.flush()
    record = session.scalars(
        select(ReportFavorite).where(
            ReportFavorite.principal_key == principal_key,
            ReportFavorite.report_id == report_id,
        )
    ).first()
    if record is None:
        # 极端情况：被并发删除；返回空记录会让调用方再次创建。
        raise RuntimeError("收藏记录写入失败：未找到刚刚插入的行")
    return record


def remove_favorite(
    session: Session,
    *,
    principal_key: str,
    report_id: int,
) -> int:
    """移除收藏；返回受影响行数。"""

    statement = delete(ReportFavorite).where(
        ReportFavorite.principal_key == principal_key,
        ReportFavorite.report_id == report_id,
    )
    result = session.execute(statement)
    return int(result.rowcount or 0)


def list_favorite_report_ids(
    session: Session,
    *,
    principal_key: str,
) -> list[int]:
    """按 principal 列出收藏的报告 id，按收藏时间倒序。"""

    statement = (
        select(ReportFavorite.report_id)
        .where(ReportFavorite.principal_key == principal_key)
        .order_by(ReportFavorite.created_at.desc())
    )
    return [int(value) for value in session.scalars(statement).all()]


def list_favorite_report_records(
    session: Session,
    *,
    principal_key: str,
) -> list[tuple[ReportFavorite, BacktestReport]]:
    """联表拉取收藏与对应报告，供前端展示。"""

    statement = (
        select(ReportFavorite, BacktestReport)
        .join(BacktestReport, BacktestReport.id == ReportFavorite.report_id)
        .where(ReportFavorite.principal_key == principal_key)
        .order_by(ReportFavorite.created_at.desc())
    )
    return [(row[0], row[1]) for row in session.execute(statement).all()]


# ---------------------------------------------------------------------------
# 用户级备注
# ---------------------------------------------------------------------------


def get_note(
    session: Session,
    *,
    principal_key: str,
    report_id: int,
) -> ReportNote | None:
    return session.scalars(
        select(ReportNote).where(
            ReportNote.principal_key == principal_key,
            ReportNote.report_id == report_id,
        )
    ).first()


def upsert_note(
    session: Session,
    *,
    principal_key: str,
    report_id: int,
    body: str,
) -> ReportNote:
    """写入或更新备注。空字符串等价于"清空并保存"。"""

    insert_stmt = pg_insert(ReportNote).values(
        principal_key=principal_key, report_id=report_id, body=body
    )
    insert_stmt = insert_stmt.on_conflict_do_update(
        index_elements=["principal_key", "report_id"],
        set_={"body": body, "updated_at": datetime.now(UTC)},
    )
    session.execute(insert_stmt)
    session.flush()
    return get_note(session, principal_key=principal_key, report_id=report_id)  # type: ignore[return-value]


def delete_note(
    session: Session,
    *,
    principal_key: str,
    report_id: int,
) -> int:
    statement = delete(ReportNote).where(
        ReportNote.principal_key == principal_key,
        ReportNote.report_id == report_id,
    )
    result = session.execute(statement)
    return int(result.rowcount or 0)


# ---------------------------------------------------------------------------
# 模板版本快照
# ---------------------------------------------------------------------------


def list_template_revisions(
    session: Session,
    template_id: int,
) -> list[TemplateRevision]:
    """按版本号倒序返回某模板的版本历史。"""

    statement = (
        select(TemplateRevision)
        .where(TemplateRevision.template_id == template_id)
        .order_by(TemplateRevision.version.desc())
    )
    return list(session.scalars(statement))


def get_latest_template_version(session: Session, template_id: int) -> int:
    """返回某模板当前最大版本号；没有历史时返回 0。"""

    statement = (
        select(TemplateRevision.version)
        .where(TemplateRevision.template_id == template_id)
        .order_by(TemplateRevision.version.desc())
        .limit(1)
    )
    latest = session.scalars(statement).first()
    return int(latest or 0)


def record_template_revision(
    session: Session,
    *,
    template: StrategyParameterTemplate,
    change_summary: str = "manual update",
    created_by: str = "default",
    snapshot_fields: Iterable[str] | None = None,
) -> TemplateRevision:
    """写入一条新版本。

    :param template: 已持久化的模板实体。
    :param change_summary: 简短描述（默认 ``"manual update"``）。
    :param created_by: principal 标识；批量同步时可改为 ``"migration"`` 等。
    :param snapshot_fields: 需要快照的字段名集合；默认覆盖核心业务字段。
    """

    fields = tuple(
        snapshot_fields
        or (
            "template_key",
            "template_name",
            "strategy_kind",
            "interval",
            "execution_profile",
            "validation_start",
            "lookback_days",
            "validation_ratio",
            "jobs",
            "execution_overrides_json",
            "parameter_space_json",
            "description",
            "is_active",
            "is_default",
        )
    )
    snapshot = {field: getattr(template, field) for field in fields}
    next_version = get_latest_template_version(session, template.id) + 1
    record = TemplateRevision(
        template_id=template.id,
        version=next_version,
        snapshot_json=snapshot,
        change_summary=change_summary,
        created_by=created_by,
    )
    session.add(record)
    session.flush()
    return record