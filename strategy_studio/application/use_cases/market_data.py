"""行情数据用例：instruments / coverages / page-summary / stats / 导入任务 / 同步入队。

只搬"页面首屏直接消费的纯读"端点；同步/导入/合约池等写路径仍走
``strategy_studio.domains.market_data`` 直暴露。
"""

from __future__ import annotations

from strategy_studio.domains.market_data.derivatives import (
    validate_incremental_derivative_capabilities as _domain_validate_incremental_derivative_capabilities,
)
from strategy_studio.domains.market_data.service import (
    fetch_instrument_coverages,
    fetch_instruments,
    fetch_instrument_search,
    fetch_market_data_page_summary,
    fetch_market_data_stats,
)
from strategy_studio.domains.market_data.job_lifecycle import cancel_market_data_ingestion_job as _domain_cancel_ingestion
from strategy_studio.domains.market_data.job_lifecycle import delete_market_data_ingestion_job_record as _domain_delete_ingestion_record
from strategy_studio.domains.market_data.job_lifecycle import delete_market_data_ingestion_jobs as _domain_delete_ingestion_jobs
from strategy_studio.domains.market_data.sync import (
    enqueue_coverage_rebuild as _domain_enqueue_coverage_rebuild,
)
from strategy_studio.domains.market_data.sync import (
    enqueue_market_data_sync as _domain_enqueue_market_data_sync,
)
from strategy_studio.domains.market_data.sync import (
    enqueue_market_universe_refresh as _domain_enqueue_market_universe_refresh,
)
from strategy_studio.domains.market_data.sync import (
    fetch_market_data_sync_options as _domain_fetch_sync_options,
)
from strategy_studio.domains.market_data.job_lifecycle import retry_market_data_ingestion_job as _domain_retry_ingestion
from strategy_studio.domains.market_data.sync import (
    sync_market_data as _domain_sync_market_data,
)
from strategy_studio.domains.market_data.universe_service import (
    count_market_universe_entries as _domain_count_universe,
)
from strategy_studio.domains.market_data.universe_service import (
    get_market_universe_freshness as _domain_get_freshness,
)
from strategy_studio.domains.market_data.universe_service import (
    list_all_market_freshness as _domain_list_all_freshness,
)
from strategy_studio.domains.market_data.universe_service import (
    list_market_universe_entries as _domain_list_entries,
)
from strategy_studio.domains.market_data.universe_service import (
    refresh_all_market_universes as _domain_refresh_all_universes,
)
from strategy_studio.domains.market_data.universe_service import (
    refresh_market_universe as _domain_refresh_market_universe,
)
from strategy_studio.persistence.repositories.market_data import (
    rebuild_market_data_coverage_summaries,
)
from strategy_studio.persistence.session import managed_session


__all__ = [
    "list_instruments",
    "search_instruments",
    "list_coverages",
    "get_market_data_page_summary",
    "get_market_data_stats",
    "rebuild_market_data_coverage",
    "sync_market_data",
    "refresh_market_universe",
    "refresh_all_market_universes",
    "cancel_market_data_ingestion_job",
    "retry_market_data_ingestion_job",
    "delete_market_data_ingestion_job_record",
    "delete_market_data_ingestion_jobs",
    "enqueue_coverage_rebuild",
    "enqueue_market_data_sync",
    "enqueue_market_universe_refresh",
    "fetch_market_data_sync_options",
    "list_market_universe_entries",
    "count_market_universe_entries",
    "get_market_universe_freshness",
    "list_all_market_freshness",
    "run_market_universe_refresh",
    "validate_incremental_derivative_capabilities",
]


def search_instruments(*, query: str = "", limit: int = 8) -> list[dict[str, object]]:
    return fetch_instrument_search(query=query, limit=limit)


def list_instruments() -> list[dict[str, object]]:
    return fetch_instruments()


def list_coverages() -> list[dict[str, object]]:
    return fetch_instrument_coverages()


def get_market_data_page_summary() -> dict[str, object]:
    return fetch_market_data_page_summary()


def get_market_data_stats() -> dict[str, object]:
    return fetch_market_data_stats()


def validate_incremental_derivative_capabilities(runtime_config) -> None:
    """校验全市场派生任务是否具备精确增量计算能力。"""

    _domain_validate_incremental_derivative_capabilities(runtime_config)


def rebuild_market_data_coverage() -> dict[str, int]:
    """重建 market_data 系列覆盖摘要：开 session → 调仓储 → 返回条数 dict。"""

    with managed_session() as session:
        return rebuild_market_data_coverage_summaries(session)


def sync_market_data(
    *,
    symbol: str | None,
    interval: str,
    proxy: str | None,
    period: str | None = None,
    provider: str = "yahoo",
    mode: str = "single",
    vipdoc_path: str | None = None,
    force: bool = False,
    limit: int | None = None,
    batch_rounds: int = 1,
    symbol_set: str | None = None,
) -> dict[str, object]:
    """CLI ``sync-now`` 共用入口：薄包装 ``domains.market_data.sync.sync_market_data``。

    只声明 CLI 边缘会显式传入的子集；其余领域参数（``requested_via``、
    ``runtime_config`` 等）保留给 API/任务调用方通过更专业的入口对接。
    """

    return _domain_sync_market_data(
        symbol=symbol,
        interval=interval,
        proxy=proxy,
        period=period,
        provider=provider,
        mode=mode,
        vipdoc_path=vipdoc_path,
        force=force,
        limit=limit,
        batch_rounds=batch_rounds,
        symbol_set=symbol_set,
    )


def refresh_market_universe(
    market: str,
    *,
    proxy: str | None = None,
    max_symbols: int = 0,
    force: bool = False,
) -> dict[str, object]:
    """CLI ``market-universe-refresh --market <market>`` 共用入口。

    薄包装 ``domains.market_data.universe_service.refresh_market_universe``；
    不暴露 ``ttl_days`` / ``create_job_record`` 等 CLI 不直接控制的内部参数。
    """

    return _domain_refresh_market_universe(
        market,
        proxy=proxy,
        max_symbols=max_symbols,
        force=force,
    )


def refresh_all_market_universes(
    *,
    proxy: str | None = None,
    max_symbols: int = 0,
    force: bool = False,
) -> list[dict[str, object]]:
    """CLI ``market-universe-refresh --market all`` 共用入口。"""

    return _domain_refresh_all_universes(
        proxy=proxy,
        max_symbols=max_symbols,
        force=force,
    )


# --- ingestion jobs / 入队操作 --------------------------------------


def cancel_market_data_ingestion_job(*, job_id: int) -> dict[str, object]:
    """取消一条导入任务。"""

    return _domain_cancel_ingestion(job_id)


def retry_market_data_ingestion_job(*, job_id: int) -> dict[str, object]:
    """重试一条导入任务。"""

    return _domain_retry_ingestion(job_id)


def delete_market_data_ingestion_job_record(
    *, job_id: int, force: bool = False
) -> dict[str, object]:
    """物理删除一条导入任务；``force=True`` 可删除运行中的任务。"""

    return _domain_delete_ingestion_record(job_id, force=force)


def delete_market_data_ingestion_jobs(
    *,
    job_ids: list[int],
    force: bool = False,
    delete_all: bool = False,
) -> dict[str, object]:
    """批量删除导入任务。"""

    return _domain_delete_ingestion_jobs(job_ids, force=force, delete_all=delete_all)


def enqueue_coverage_rebuild() -> dict[str, object]:
    """入队覆盖摘要全量重建任务。"""

    return _domain_enqueue_coverage_rebuild()


def enqueue_market_data_sync(
    *,
    symbol: str | None,
    symbol_set: str | None,
    market: str | None,
    interval: str,
    proxy: str | None,
    period: str | None,
    provider: str = "yahoo",
    mode: str = "single",
    vipdoc_path: str | None = None,
    force: bool = False,
    limit: int | None = None,
    batch_rounds: int | None = None,
    requested_via: str = "api",
    requested_by: str = "system",
    runtime_config: dict[str, object] | None = None,
    include_historical_pool_members: bool = False,
) -> dict[str, object]:
    """入队单标的或标的池行情同步；显式 keyword-only 透传到 domain。"""

    return _domain_enqueue_market_data_sync(
        symbol=symbol,
        symbol_set=symbol_set,
        market=market,
        interval=interval,
        proxy=proxy,
        period=period,
        provider=provider,
        mode=mode,
        vipdoc_path=vipdoc_path,
        force=force,
        limit=limit,
        batch_rounds=batch_rounds,
        requested_via=requested_via,
        requested_by=requested_by,
        runtime_config=runtime_config,
        include_historical_pool_members=include_historical_pool_members,
    )


def enqueue_market_universe_refresh(
    *,
    market: str,
    force: bool = False,
    max_symbols: int | None = None,
    requested_by: str | None = None,
) -> dict[str, object]:
    """入队市场合约代码拉取任务。"""

    return _domain_enqueue_market_universe_refresh(
        market=market,
        force=force,
        max_symbols=max_symbols,
        requested_by=requested_by,
    )


def fetch_market_data_sync_options() -> dict[str, object]:
    """返回同步选项元数据（周期 / provider / provider series）。"""

    return _domain_fetch_sync_options()


# --- market universe 读路径 -------------------------------------------


def list_market_universe_entries(
    market_code: str,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, object]]:
    """读取指定市场合约代码列表（分页）。"""

    return _domain_list_entries(market_code, limit=limit, offset=offset)


def count_market_universe_entries(market_code: str) -> int:
    """读取指定市场合约代码总数。"""

    return _domain_count_universe(market_code)


def get_market_universe_freshness(market_code: str) -> dict[str, object]:
    """读取指定市场 freshness（落库时间 / 是否过期）。"""

    return _domain_get_freshness(market_code)


def list_all_market_freshness() -> list[dict[str, object]]:
    """一次返回全部支持市场的 freshness。"""

    return _domain_list_all_freshness()


def run_market_universe_refresh(
    market: str,
    *,
    proxy: str | None = None,
    max_symbols: int = 0,
    force: bool = False,
) -> dict[str, object]:
    """同步阻塞执行一次市场合约代码拉取。"""

    return _domain_refresh_market_universe(
        market,
        proxy=proxy,
        max_symbols=max_symbols,
        force=force,
    )
