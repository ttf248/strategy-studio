from __future__ import annotations

"""数据库与平台运行配置。"""

from dataclasses import dataclass

from strategy_studio.core.runtime_config import get_runtime_config

DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres@localhost:5432/strategy_studio"
DEFAULT_ADMIN_DATABASE = "postgres"
DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8000
DEFAULT_FRONTEND_HOST = "127.0.0.1"
DEFAULT_FRONTEND_PORT = 3000
DEFAULT_CORS_ALLOWED_ORIGINS = ("http://127.0.0.1:3000", "http://localhost:3000")
DEFAULT_SYNC_INTERVALS = ("1d", "15m", "1m")
DEFAULT_WORKER_MAX_MARKET_DATA_JOBS = 2
DEFAULT_WORKER_MAX_BACKTEST_JOBS = 8
DEFAULT_DATABASE_POOL_SIZE = 10
DEFAULT_DATABASE_MAX_OVERFLOW = 15
DEFAULT_DATABASE_POOL_TIMEOUT = 30
DEFAULT_DATABASE_POOL_RECYCLE = 1800


@dataclass(frozen=True)
class DatabaseSettings:
    """数据库连接配置。"""

    url: str = DEFAULT_DATABASE_URL
    admin_database: str = DEFAULT_ADMIN_DATABASE
    pool_size: int = DEFAULT_DATABASE_POOL_SIZE
    max_overflow: int = DEFAULT_DATABASE_MAX_OVERFLOW
    pool_timeout: int = DEFAULT_DATABASE_POOL_TIMEOUT
    pool_recycle: int = DEFAULT_DATABASE_POOL_RECYCLE


@dataclass(frozen=True)
class PlatformSettings:
    """平台默认运行配置。"""

    database: DatabaseSettings
    api_host: str = DEFAULT_API_HOST
    api_port: int = DEFAULT_API_PORT
    frontend_host: str = DEFAULT_FRONTEND_HOST
    frontend_port: int = DEFAULT_FRONTEND_PORT
    cors_allowed_origins: tuple[str, ...] = DEFAULT_CORS_ALLOWED_ORIGINS
    sync_intervals: tuple[str, ...] = DEFAULT_SYNC_INTERVALS
    # worker 进程池默认值：保留 max_backtest_jobs / max_market_data_jobs
    # 是为了让 _resolve_max_processes 在 CLI 没有显式传值时仍能收敛到合理
    # 子进程数；其余旧 workflow_* / artifact_cache 字段已彻底下线。
    worker_max_market_data_jobs: int = DEFAULT_WORKER_MAX_MARKET_DATA_JOBS
    worker_max_backtest_jobs: int = DEFAULT_WORKER_MAX_BACKTEST_JOBS


def load_platform_settings() -> PlatformSettings:
    """从已激活的 YAML 运行配置加载平台配置。"""
    runtime_config = get_runtime_config()
    return PlatformSettings(
        database=DatabaseSettings(
            url=runtime_config.database.url,
            admin_database=runtime_config.database.admin_database,
            pool_size=runtime_config.database.pool_size,
            max_overflow=runtime_config.database.max_overflow,
            pool_timeout=runtime_config.database.pool_timeout,
            pool_recycle=runtime_config.database.pool_recycle,
        ),
        api_host=runtime_config.api.host,
        api_port=runtime_config.api.port,
        frontend_host=runtime_config.frontend.host,
        frontend_port=runtime_config.frontend.port,
        cors_allowed_origins=runtime_config.api.cors_allowed_origins,
        worker_max_market_data_jobs=runtime_config.worker.max_market_data_jobs,
        worker_max_backtest_jobs=runtime_config.worker.max_backtest_jobs,
    )


def is_database_url_explicitly_configured() -> bool:
    """判断数据库连接串是否偏离内置默认值，供诊断页给出部署提示。"""
    return get_runtime_config().database.url != DEFAULT_DATABASE_URL


def resolve_main_database_url() -> str:
    """返回当前生效的主库 URL。"""
    return get_runtime_config().database.url
