"""数据库诊断用例。"""

from __future__ import annotations

from strategy_studio.domains.platform_ops import fetch_database_diagnostics


__all__ = ["check_database", "bootstrap_database"]


def check_database() -> dict[str, object]:
    return fetch_database_diagnostics()


def bootstrap_database() -> str:
    """创建数据库 + 跑迁移 + 注入种子数据。

    薄包装 ``persistence.bootstrap.initialize_database``，让 CLI
    ``init-db`` 与未来 API 入口复用同一份契约；保留调用时机惰性以
    避免 ``check-database`` / ``health`` 命令被 ``persistence.bootstrap``
    副作用污染。
    """

    from strategy_studio.persistence import bootstrap as _bootstrap
    return _bootstrap.initialize_database()
