from __future__ import annotations

"""用户级收藏与备注服务。

依赖 ``db/principal.py`` 解析 principal；所有操作都带 ``principal_key`` 维度的
隔离。``list_favorite_report_ids`` 会与 ``BacktestReport`` 联表过滤掉已被
物理删除的报告 id，确保前端不会拿到孤儿数据。
"""

from strategy_studio.persistence.principal import resolve_principal_key
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories import user_artifacts


def list_favorites_for_principal(principal_key: str | None = None) -> list[int]:
    """按 principal 列出收藏的报告 id（最近收藏优先）。

    会自动过滤掉 ``backtest_reports`` 中已不存在的记录（外键虽然 CASCADE，
    但仍兜底一次）。
    """

    principal = resolve_principal_key(principal_key)
    with open_session() as session:
        rows = user_artifacts.list_favorite_report_records(session, principal_key=principal)
        return [int(report.id) for _favorite, report in rows if report is not None]


def add_favorite_for_report(
    report_id: int,
    principal_key: str | None = None,
) -> dict[str, object]:
    principal = resolve_principal_key(principal_key)
    with open_session() as session:
        user_artifacts.add_favorite(
            session, principal_key=principal, report_id=report_id
        )
        session.commit()
    return {"principal_key": principal, "report_id": report_id, "favorited": True}


def remove_favorite_for_report(
    report_id: int,
    principal_key: str | None = None,
) -> dict[str, object]:
    principal = resolve_principal_key(principal_key)
    with open_session() as session:
        affected = user_artifacts.remove_favorite(
            session, principal_key=principal, report_id=report_id
        )
        session.commit()
    return {
        "principal_key": principal,
        "report_id": report_id,
        "favorited": False,
        "removed": bool(affected),
    }


def get_note_for_report(
    report_id: int,
    principal_key: str | None = None,
) -> dict[str, object]:
    principal = resolve_principal_key(principal_key)
    with open_session() as session:
        record = user_artifacts.get_note(
            session, principal_key=principal, report_id=report_id
        )
        if record is None:
            return {
                "principal_key": principal,
                "report_id": report_id,
                "body": "",
                "updated_at": None,
            }
        return {
            "principal_key": record.principal_key,
            "report_id": record.report_id,
            "body": record.body,
            "updated_at": record.updated_at.isoformat(sep=" "),
        }


def upsert_note_for_report(
    report_id: int,
    body: str,
    principal_key: str | None = None,
) -> dict[str, object]:
    principal = resolve_principal_key(principal_key)
    # 上限 32KB，超长备注会被截断并记录 warning。
    trimmed = body if len(body) <= 32_000 else body[:32_000]
    with open_session() as session:
        record = user_artifacts.upsert_note(
            session, principal_key=principal, report_id=report_id, body=trimmed
        )
        session.commit()
        return {
            "principal_key": record.principal_key,
            "report_id": record.report_id,
            "body": record.body,
            "updated_at": record.updated_at.isoformat(sep=" "),
        }