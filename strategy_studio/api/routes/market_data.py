"""行情、同步与 K 线路由。"""

from __future__ import annotations

from strategy_studio.api.deps import require_worker_queue

from datetime import date
import threading
from fastapi import APIRouter, HTTPException, Query
from pydantic import TypeAdapter
from starlette.responses import JSONResponse, Response
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api._response_cache import serialize_cached_response_bytes
from strategy_studio.api.deps import principal_key_or_default
from strategy_studio.api.schemas import (
    MarketDataBulkDeleteModel,
    MarketDataInstrumentBulkDeleteModel,
    MarketUniverseRefreshRequestModel,
    SyncRequestModel,
)
from strategy_studio.core.cache import TTLCache
from strategy_studio.application.use_cases import market_data as market_data_use_cases
from strategy_studio.application.use_cases.period_comparison import get_period_comparison
from strategy_studio.domains.market_data.service import (
    delete_market_data_symbols,
    delete_symbol_market_data,
    fetch_ingestion_job_detail,
    fetch_market_data_chart_summary,
    fetch_market_data_overview,
    fetch_market_tickers,
    fetch_price_bars,
    fetch_provider_series,
    fetch_symbol_diagnostics,
    fetch_sync_runs,
    fetch_yahoo_symbol_lookup,
)


router = APIRouter(tags=["market-data"])
_BARS_RESPONSE_ADAPTER = TypeAdapter(list[dict[str, object]])
_BARS_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=10.0, max_entries=2)
_BARS_RESPONSE_BYTES_LOCK = threading.Lock()
_INSTRUMENTS_RESPONSE_ADAPTER = TypeAdapter(list[dict[str, object]])
_COVERAGES_RESPONSE_ADAPTER = TypeAdapter(list[dict[str, object]])
_PAGE_SUMMARY_RESPONSE_ADAPTER = TypeAdapter(dict[str, object])
_INSTRUMENTS_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_INSTRUMENTS_RESPONSE_BYTES_LOCK = threading.Lock()
_COVERAGES_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_COVERAGES_RESPONSE_BYTES_LOCK = threading.Lock()
_PAGE_SUMMARY_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_PAGE_SUMMARY_RESPONSE_BYTES_LOCK = threading.Lock()


def _serialize_bars_response(
    payload: list[dict[str, object]],
    *,
    symbol: str,
    interval: str,
    start: str | None,
    end: str | None,
    limit: int,
) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_BARS_RESPONSE_BYTES_CACHE,
        lock=_BARS_RESPONSE_BYTES_LOCK,
        adapter=_BARS_RESPONSE_ADAPTER,
        cache_key=repr((symbol, interval, start, end, limit)),
    )


def _serialize_coverages_response(payload: list[dict[str, object]]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_COVERAGES_RESPONSE_BYTES_CACHE,
        lock=_COVERAGES_RESPONSE_BYTES_LOCK,
        adapter=_COVERAGES_RESPONSE_ADAPTER,
        cache_key="market_data_coverages",
    )


def _serialize_instruments_response(payload: list[dict[str, object]]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_INSTRUMENTS_RESPONSE_BYTES_CACHE,
        lock=_INSTRUMENTS_RESPONSE_BYTES_LOCK,
        adapter=_INSTRUMENTS_RESPONSE_ADAPTER,
        cache_key="market_data_instruments",
    )


def _serialize_page_summary_response(payload: dict[str, object]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_PAGE_SUMMARY_RESPONSE_BYTES_CACHE,
        lock=_PAGE_SUMMARY_RESPONSE_BYTES_LOCK,
        adapter=_PAGE_SUMMARY_RESPONSE_ADAPTER,
        cache_key="market_data_page_summary",
    )


@router.get("/api/market-data/period-comparison")
def get_visible_period_comparison(
    start_date: date, end_date: date, symbol: str = Query(min_length=1),
    benchmark_symbol: str = Query(default="510300.SS", min_length=1),
) -> dict[str, object]:
    try:
        return get_period_comparison(symbol=symbol, benchmark_symbol=benchmark_symbol, start_date=start_date, end_date=end_date)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.get("/api/market-data/instruments", response_model=list[dict[str, object]])
def get_instruments() -> Response:
    payload = market_data_use_cases.list_instruments()
    return Response(
        content=_serialize_instruments_response(payload),
        media_type="application/json",
    )


@router.delete("/api/market-data/instruments/{symbol}")
def delete_instrument_market_data(symbol: str) -> dict[str, object]:
    result = delete_symbol_market_data(symbol)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="标的不存在。")
    return result


@router.post("/api/market-data/instruments/bulk-delete")
def post_bulk_delete_instrument_market_data(request: MarketDataInstrumentBulkDeleteModel) -> dict[str, object]:
    return delete_market_data_symbols(request.symbols, delete_all=request.delete_all)


@router.get("/api/market-data/coverages", response_model=list[dict[str, object]])
def get_coverages() -> Response:
    # Coverage rows are JSON-safe; Pydantic Core writes the large array without
    # building the intermediate string produced by JSONResponse's stdlib encoder.
    payload = market_data_use_cases.list_coverages()
    return Response(
        content=_serialize_coverages_response(payload),
        media_type="application/json",
    )


@router.get("/api/market-data/market-tickers")
def get_market_tickers(
    market: str = "US",
    interval: str = "1d",
    lookback: int = 20,
    page: int = 1,
    page_size: int = 10,
) -> dict[str, object]:
    return fetch_market_tickers(
        market=market,
        interval=interval,
        lookback=lookback,
        page=page,
        page_size=page_size,
    )


@router.get("/api/market-data/stats", response_model=dict[str, object])
def get_market_stats() -> JSONResponse:
    # The stats response contains thousands of already JSON-safe dictionaries.
    # Encoding it here avoids FastAPI's recursive jsonable_encoder pass before
    # JSONResponse serializes the same values a second time.
    return JSONResponse(content=market_data_use_cases.get_market_data_stats())


@router.get("/api/market-data/overview")
def get_market_overview() -> dict[str, object]:
    return fetch_market_data_overview()


@router.get("/api/market-data/page-summary", response_model=dict[str, object])
def get_market_page_summary() -> Response:
    # The cached page summary is JSON-safe; Pydantic Core writes its large nested
    # payload without allocating an intermediate JSON string.
    payload = market_data_use_cases.get_market_data_page_summary()
    return Response(
        content=_serialize_page_summary_response(payload),
        media_type="application/json",
    )


@router.post("/api/market-data/coverage-rebuild/enqueue", dependencies=[require_worker_queue("market_data")])
def post_coverage_rebuild_enqueue() -> dict[str, object]:
    """投递覆盖摘要全量重建任务到队列，Worker 后台执行。"""
    try:
        return market_data_use_cases.enqueue_coverage_rebuild()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/api/market-data/provider-series")
def get_provider_series(provider: str | None = None, symbol: str | None = None, limit: int = 100) -> list[dict[str, object]]:
    return fetch_provider_series(provider_key=provider, symbol=symbol, limit=limit)


@router.get("/api/market-data/symbol-diagnostics")
def get_symbol_diagnostics(symbol: str, limit: int = 20) -> dict[str, object]:
    return fetch_symbol_diagnostics(symbol=symbol, limit=limit)


@router.get("/api/market-data/symbol-lookup")
def get_symbol_lookup(q: str, limit: int = 8) -> list[dict[str, object]]:
    """根据用户输入返回 Yahoo Finance 搜索候选清单，供前端自动补全使用。

    - 支持中文/英文名/部分 ticker；
    - 不写库，仅做透传；
    - Yahoo 限流/网络异常会抛出 RuntimeError，由 FastAPI 转 502。
    """
    try:
        return fetch_yahoo_symbol_lookup(query=q, limit=limit)
    except RuntimeError as exc:
        raise_http_from_exception(exc)


@router.get("/api/market-data/chart-summary")
def get_market_data_chart_summary_endpoint(symbol: str) -> dict[str, object]:
    payload = fetch_market_data_chart_summary(symbol)
    if payload is None:
        raise HTTPException(status_code=404, detail="标的不存在或暂无 K 线数据。")
    return payload


@router.get("/api/market-data/kline-context")
def get_kline_context(symbol: str = "") -> dict[str, object]:
    return {"chart_summary": fetch_market_data_chart_summary(symbol) if symbol else None}


@router.get("/api/market-data/instruments/search")
def search_local_instruments(q: str = Query(default="", max_length=128), limit: int = Query(default=8, ge=1, le=50)) -> list[dict[str, object]]:
    return market_data_use_cases.search_instruments(query=q, limit=limit)


@router.get("/api/market-data/ingestion-jobs/{job_id}")
def get_ingestion_job(job_id: int) -> dict[str, object]:
    payload = fetch_ingestion_job_detail(job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    return payload


@router.get("/api/market-data/bars", response_model=list[dict[str, object]])
def get_bars(symbol: str, interval: str, start: str | None = None, end: str | None = None, limit: int = Query(default=2000, ge=1, le=12000)) -> Response:
    try:
        payload = fetch_price_bars(symbol=symbol, interval=interval, start=start, end=end, limit=limit)
    except ValueError as exc:
        raise_http_from_exception(exc)
    # Pydantic writes the large primitive payload in one pass and retains its
    # NaN/Infinity-to-null behavior; the explicit response model keeps OpenAPI intact.
    return Response(
        content=_serialize_bars_response(
            payload,
            symbol=symbol,
            interval=interval,
            start=start,
            end=end,
            limit=limit,
        ),
        media_type="application/json",
    )


@router.get("/api/market-data/sync-runs")
def get_sync_runs(limit: int = 50) -> list[dict[str, object]]:
    return fetch_sync_runs(limit=limit)


@router.get("/api/market-data/sync-options")
def get_market_data_sync_options() -> dict[str, object]:
    return market_data_use_cases.fetch_market_data_sync_options()


@router.get("/api/market-data/market-universe")
def get_market_data_market_universe(
    market: str,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, object]:
    """读取已落库的市场合约代码表（用于前端按市场查看与同步）。"""

    normalized = market.strip().upper()
    if normalized not in {"US", "HK", "CN", "JP"}:
        raise HTTPException(status_code=400, detail="market 必须为 US / HK / CN / JP")
    try:
        entries = market_data_use_cases.list_market_universe_entries(
            normalized, limit=max(1, min(int(limit), 200)), offset=max(0, int(offset))
        )
        total_count = market_data_use_cases.count_market_universe_entries(normalized)
        freshness = market_data_use_cases.get_market_universe_freshness(normalized)
    except ValueError as exc:
        raise_http_from_exception(exc)
    return {
        "market": normalized,
        "total_count": total_count,
        "freshness": freshness,
        "entries": entries,
    }


@router.get("/api/market-data/market-universe/freshness")
def get_market_data_market_universe_freshness(market: str = "all") -> dict[str, object]:
    """轻量轮询：返回 freshness + count，不拉网络。``market=all`` 返回四个市场。"""

    normalized = market.strip().lower() or "all"
    if normalized == "all":
        return {"items": market_data_use_cases.list_all_market_freshness()}
    if normalized not in {"us", "hk", "cn", "jp"}:
        raise HTTPException(status_code=400, detail="market 必须为 all / US / HK / CN / JP")
    try:
        return market_data_use_cases.get_market_universe_freshness(normalized.upper())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/market-universe/refresh")
def post_market_data_market_universe_refresh(
    request: MarketUniverseRefreshRequestModel,
) -> dict[str, object]:
    """同步阻塞执行一次市场合约代码拉取（前端低频操作入口，约 1-2 分钟）。"""

    try:
        kwargs: dict[str, object] = {"market": request.market, "force": request.force}
        if request.max_symbols:
            kwargs["max_symbols"] = request.max_symbols
        return market_data_use_cases.run_market_universe_refresh(**kwargs)
    except ValueError as exc:
        raise_http_from_exception(exc)
    except RuntimeError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/market-universe/refresh/enqueue", dependencies=[require_worker_queue("market_data")])
def post_market_data_market_universe_refresh_enqueue(
    request: MarketUniverseRefreshRequestModel,
) -> dict[str, object]:
    """把市场合约代码拉取加入后台任务队列。"""

    try:
        return market_data_use_cases.enqueue_market_universe_refresh(
            market=request.market,
            force=request.force,
            max_symbols=request.max_symbols,
            requested_by=principal_key_or_default(),
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/sync", dependencies=[require_worker_queue("market_data")])
def post_sync(request: SyncRequestModel) -> dict[str, object]:
    try:
        return market_data_use_cases.enqueue_market_data_sync(
            symbol=request.symbol,
            symbol_set=request.symbol_set,
            market=request.market,
            interval=request.interval,
            proxy=request.proxy,
            period=request.period,
            provider=request.provider,
            mode=request.mode,
            vipdoc_path=request.vipdoc_path,
            force=request.force,
            limit=request.limit,
            batch_rounds=request.batch_rounds,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/ingestion-jobs/{job_id}/retry", dependencies=[require_worker_queue("market_data")])
def post_market_data_retry(job_id: int) -> dict[str, object]:
    result = market_data_use_cases.retry_market_data_ingestion_job(job_id=job_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    return result


@router.post("/api/market-data/ingestion-jobs/{job_id}/cancel")
def post_market_data_cancel(job_id: int) -> dict[str, object]:
    result = market_data_use_cases.cancel_market_data_ingestion_job(job_id=job_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    return result


@router.post("/api/market-data/ingestion-jobs/bulk-delete")
def post_market_data_bulk_delete(request: MarketDataBulkDeleteModel) -> dict[str, object]:
    return market_data_use_cases.delete_market_data_ingestion_jobs(
        job_ids=request.job_ids,
        force=request.force,
        delete_all=request.delete_all,
    )


@router.delete("/api/market-data/ingestion-jobs/{job_id}")
def delete_market_data_job(job_id: int, force: bool = False) -> dict[str, object]:
    result = market_data_use_cases.delete_market_data_ingestion_job_record(
        job_id=job_id, force=force
    )
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    if result["status"] == "active":
        raise HTTPException(status_code=409, detail="执行中或排队中的导入任务不能直接删除，请先取消。")
    return result


__all__ = ["router"]


def get_routers() -> tuple[APIRouter, ...]:
    return router,
