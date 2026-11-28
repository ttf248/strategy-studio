from __future__ import annotations

"""数据库引擎与会话工厂。"""

from contextlib import contextmanager
from functools import lru_cache
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from strategy_studio.persistence.settings import load_platform_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    settings = load_platform_settings()
    pool_options = _engine_pool_options(settings.database.url, settings.database)
    return create_engine(
        settings.database.url,
        future=True,
        pool_pre_ping=True,
        **pool_options,
    )


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)


class _ManagedSession:
    """包装 Session，使其在 with 块中自动 commit/rollback/close。

    直接使用 open_session() 的代码不受影响（Session 本身可作上下文管理器，
    只调用 close()）。新代码应使用 managed_session() 或 session_scope()。
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def __enter__(self) -> Session:
        return self._session

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        try:
            if exc_type is not None:
                self._session.rollback()
            else:
                self._session.commit()
        finally:
            self._session.close()

    def __getattr__(self, name: str):
        return getattr(self._session, name)


def open_session() -> Session:
    """返回一个数据库 Session。

    注意：当用作 ``with open_session() as session:`` 时，Session 的默认
    上下文管理器只调用 close()，不自动 commit/rollback。新代码请改用
    ``managed_session()`` 获取自动事务管理。
    """
    return get_session_factory()()


@contextmanager
def managed_session() -> Iterator[Session]:
    """推荐用法：自动 commit/rollback/close 的会话上下文。

    正常退出时 commit，异常时 rollback，始终 close。
    """
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """提供统一事务边界：正常提交，异常回滚，最后关闭连接。"""
    session = open_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def read_only_session() -> Iterator[Session]:
    """只读会话：退出时不 commit，异常时 rollback，始终 close。"""
    session = open_session()
    try:
        yield session
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _engine_pool_options(database_url: str, db_settings: object | None = None) -> dict[str, int]:
    """PostgreSQL 使用显式 QueuePool 参数；SQLite 等轻量驱动保持默认池。"""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        return {}
    if db_settings is None:
        db_settings = load_platform_settings().database
    return {
        "pool_size": db_settings.pool_size,
        "max_overflow": db_settings.max_overflow,
        "pool_timeout": db_settings.pool_timeout,
        "pool_recycle": db_settings.pool_recycle,
    }


def reset_cached_engine() -> None:
    """清空 engine / session factory 缓存，供子进程重建。

    worker 的子进程从父进程 ``spawn`` 出来时，``get_engine`` 的
    ``lru_cache`` 仍然是空的，但 ``_engine_pool_options`` 内的
    ``DatabaseSettings`` 字段如果依赖运行时单例（比如环境变量），
    子进程读到的 settings 才是真实的；调用此函数强制下次 ``get_engine``
    重新创建 engine，避免父进程已关掉的连接被复用。
    """

    get_engine.cache_clear()
    get_session_factory.cache_clear()


__all__ = [
    "get_engine",
    "get_session_factory",
    "managed_session",
    "open_session",
    "read_only_session",
    "reset_cached_engine",
    "session_scope",
]
