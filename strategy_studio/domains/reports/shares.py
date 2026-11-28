from __future__ import annotations

"""报告分享链接服务。

约定：
- 默认 TTL 7 天；调用方可通过 ``ReportShareRequestModel.ttl_seconds``
  覆盖；<=0 视为未设置，回落默认。
- token 由 ``secrets.token_urlsafe(24)`` 生成，长度 32 字符左右，URL
  友好（仅 ``A-Z a-z 0-9 - _``）。
- 公开 ``GET /api/share/<token>`` 不需要 auth；这与单租户本机部署的
  默认模型一致，doc 中已显式标注风险与未来迁移路径。
"""

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from strategy_studio.persistence.principal import resolve_principal_key
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories import user_artifacts
from strategy_studio.domains.backtests.service import fetch_report_detail


DEFAULT_SHARE_TTL_SECONDS = 7 * 24 * 3600


def _normalize_ttl(ttl_seconds: int | None) -> int:
    """把 TTL 校正到 [60, 30 天] 区间；非法值回落 7 天。"""

    if not ttl_seconds or ttl_seconds <= 0:
        return DEFAULT_SHARE_TTL_SECONDS
    if ttl_seconds < 60:
        return 60
    if ttl_seconds > 30 * 24 * 3600:
        return 30 * 24 * 3600
    return int(ttl_seconds)


def create_share_for_report(
    report_id: int,
    principal_key: str | None = None,
    ttl_seconds: int | None = None,
) -> dict[str, object]:
    """创建分享链接并返回序列化字典。

    :raises ValueError: 报告不存在。
    """

    principal = resolve_principal_key(principal_key)
    ttl = _normalize_ttl(ttl_seconds)
    token = secrets.token_urlsafe(24)
    expires_at = datetime.now(UTC) + timedelta(seconds=ttl)

    with open_session() as session:
        # 校验报告存在；不存在时 raise 由调用层转换为 404。
        payload = fetch_report_detail(report_id)
        if payload is None:
            raise ValueError("报告不存在。")
        record = user_artifacts.create_share_record(
            session,
            report_id=report_id,
            principal_key=principal,
            share_token=token,
            expires_at=expires_at,
        )
        session.commit()
        return _serialize_share(record)


def revoke_share_by_token(token: str, principal_key: str | None = None) -> bool:
    """撤销指定 token；已撤销或 token 不存在都返回 False。"""

    principal = resolve_principal_key(principal_key)
    with open_session() as session:
        record = user_artifacts.get_share_by_token(session, token)
        if record is None:
            return False
        if record.principal_key != principal:
            return False
        if record.revoked_at is not None:
            return False
        user_artifacts.revoke_share(session, record)
        session.commit()
        return True


def fetch_shared_report(token: str) -> dict[str, object] | None:
    """根据 token 返回只读报告详情；过期或撤销返回 None。"""

    with open_session() as session:
        record = user_artifacts.get_share_by_token(session, token)
        if record is None:
            return None
        if record.revoked_at is not None:
            return None
        if record.expires_at <= datetime.now(UTC):
            return None
        # token 校验通过后，从主库读最新报告，避免 share 与 report 漂移。
        return fetch_report_detail(record.report_id)


def _serialize_share(record) -> dict[str, object]:
    def _iso(value):
        return value.isoformat(sep=" ") if value else None

    return {
        "token": record.share_token,
        "url": f"/api/share/{record.share_token}",
        "expires_at": _iso(record.expires_at),
        "revoked_at": _iso(record.revoked_at),
        "report_id": record.report_id,
        "principal_key": record.principal_key,
        "created_at": _iso(record.created_at),
    }