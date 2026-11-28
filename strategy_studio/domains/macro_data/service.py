from __future__ import annotations

"""宏观数据服务。"""

from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from loguru import logger

from strategy_studio.core.cache import TTLCache
from strategy_studio.persistence.session import open_session
from strategy_studio.domains.macro_data.adapters import download_macro_series
from strategy_studio.domains.macro_data.catalog import (
    get_macro_series_definition,
    list_macro_series_definitions,
    macro_series_code,
    normalize_macro_series_key,
)
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.persistence.repositories.macro_data import (
    create_macro_ingestion_run,
    ensure_macro_series,
    list_macro_points,
    list_macro_points_batch,
    list_macro_series,
    mark_macro_run_failed,
    mark_macro_run_succeeded,
    upsert_macro_points,
)
from strategy_studio.domains.dashboard.page_summary import summarize_macro_series
from strategy_studio.domains.watermarks.service import (
    MACRO_SERIES_PROCESS_KEY,
    list_already_processed_entities,
    mark_entity_processed,
    processing_success_dates,
)

MACRO_SYNC_CATEGORY_SERIES_KEYS: dict[str, tuple[str, ...]] = {
    "fx": ("usd_cny", "hkd_cny"),
    "yield": ("us_treasury_1y", "us_treasury_10y", "cn_treasury_1y", "cn_treasury_10y"),
}


# 子任务 3：宏观目录 / chart summary 都是首屏 + 工作台必读路径，每秒会被壳层
# 与多个 tab 反复拉取。缓存 10s 吸收高频轮询；写操作（macro 同步完成后）通过
# ``invalidate_macro_chart_summary_cache`` 主动失效。
_macro_chart_summary_cache = TTLCache(default_ttl_seconds=10.0)

_macro_series_catalog_cache = TTLCache(default_ttl_seconds=10.0)
_macro_points_batch_cache = TTLCache(default_ttl_seconds=30.0)

def _parse_optional_datetime(value: str | None) -> datetime | None:
    normalized = str(value or "").strip()
    if not normalized:
        return None
    parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        return parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def seed_macro_series_catalog() -> list[dict[str, object]]:
    """落库并返回宏观序列目录；不走缓存，避免错过新序列。"""

    invalidate_macro_chart_summary_cache()
    with open_session() as session:
        rows = [ensure_macro_series(session, definition) for definition in list_macro_series_definitions()]
        session.commit()
        return [{"id": row.id, "series_key": row.series_key, "series_code": macro_series_code(row.series_key), "series_name": row.series_name} for row in rows]


def fetch_macro_series_catalog() -> list[dict[str, object]]:
    cached = _macro_series_catalog_cache.get("macro_series_catalog")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        for definition in list_macro_series_definitions():
            ensure_macro_series(session, definition)
        session.commit()
        rows = list_macro_series(session)
    _macro_series_catalog_cache.set("macro_series_catalog", rows)
    return rows


def fetch_macro_chart_summary() -> dict[str, object]:
    """汇总宏观序列元信息，用于首页 / 工作台 / 数据页顶栏。

    子任务 3：缓存 10 秒避免每个请求都 ``ensure_macro_series`` 触发可能的写入
    与 ``list_macro_series`` 全量查询；同步完成后通过
    ``invalidate_macro_chart_summary_cache`` 主动失效。
    """

    cached = _macro_chart_summary_cache.get("macro_chart_summary")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        for definition in list_macro_series_definitions():
            ensure_macro_series(session, definition)
        session.commit()
        catalog = list_macro_series(session)
        summary = summarize_macro_series(catalog)
        payload = {
            **summary,
            "series": catalog,
        }
    _macro_chart_summary_cache.set("macro_chart_summary", payload)
    return payload


def invalidate_macro_chart_summary_cache() -> None:
    """写路径完成后调用：清除宏观目录与 chart summary 缓存。"""

    _macro_chart_summary_cache.invalidate()
    _macro_series_catalog_cache.invalidate()


def sync_macro_series(series_key: str, *, proxy: str | None = None) -> dict[str, object]:
    definition = get_macro_series_definition(series_key)
    started_at = perf_counter()
    logger.info(
        "macro_sync 系列开始: series_key={} source={} lookback={}",
        series_key,
        definition.source_key,
        definition.lookback_period,
    )
    proxy_resolution = resolve_yahoo_proxy(proxy) if definition.source_key == "yahoo" else None
    with open_session() as session:
        series = ensure_macro_series(session, definition)
        business_date, process_success_date = processing_success_dates()
        run = create_macro_ingestion_run(session, series)
        run.summary_json = {
            "series_code": macro_series_code(series.series_key),
            "manual_trigger": False,
            "schedule_id": "",
            "requested_via": "manual",
            "proxy_source": proxy_resolution.source if proxy_resolution else "",
            "lookback_period": "10y",
            "batch_request_id": "",
            "processing_business_date": business_date.isoformat(),
            "process_success_date": process_success_date.isoformat(),
        }
        session.flush()
        try:
            already_processed = list_already_processed_entities(
                session,
                domain="macro_data",
                process_key=MACRO_SERIES_PROCESS_KEY,
                entity_keys=[series.series_key],
            )
            if series.series_key in already_processed:
                run.status = "skipped"
                run.completed_at = datetime.now(UTC)
                run.summary_json = {
                    **dict(run.summary_json or {}),
                    "skip_reason": "process_success_date",
                    "series_skipped_by_process_date": 1,
                    "quality_status": "skipped",
                }
                session.commit()
                logger.info(
                    "macro_sync 系列跳过: series_key={} reason=process_success_date",
                    series.series_key,
                )
                return {
                    "run_id": run.id,
                    "series_key": series.series_key,
                    "series_code": macro_series_code(series.series_key),
                    "source_key": series.source_key,
                    "status": run.status,
                    "rows_inserted": 0,
                    "rows_updated": 0,
                    "points_count": 0,
                    "quality_status": "skipped",
                    "series_skipped_by_process_date": 1,
                    "processing_business_date": business_date.isoformat(),
                    "process_success_date": process_success_date.isoformat(),
                }
            frame = download_macro_series(definition, proxy=proxy_resolution.proxy if proxy_resolution else None)
            rows_inserted, rows_updated = upsert_macro_points(session, series, frame)
            mark_macro_run_succeeded(
                run,
                rows_inserted=rows_inserted,
                rows_updated=rows_updated,
                points_count=len(frame),
            )
            mark_entity_processed(
                session,
                domain="macro_data",
                process_key=MACRO_SERIES_PROCESS_KEY,
                entity_key=series.series_key,
                entity_label=getattr(series, "series_name", series.series_key),
                source_key=series.source_key,
                summary_json={
                    "series_code": macro_series_code(series.series_key),
                    "business_date": business_date.isoformat(),
                    "process_success_date": process_success_date.isoformat(),
                    "run_id": run.id,
                    "rows_inserted": rows_inserted,
                    "rows_updated": rows_updated,
                },
            )
            session.commit()
            logger.info(
                "macro_sync 系列完成: series_key={} status={} rows_inserted={} rows_updated={} elapsed={:.1f}s",
                series.series_key,
                run.status,
                rows_inserted,
                rows_updated,
                perf_counter() - started_at,
            )
            return {
                "run_id": run.id,
                "series_key": series.series_key,
                "series_code": macro_series_code(series.series_key),
                "source_key": series.source_key,
                "status": run.status,
                "rows_inserted": rows_inserted,
                "rows_updated": rows_updated,
                "points_count": len(frame),
                "quality_status": "empty" if len(frame) <= 0 else "ok",
                "series_skipped_by_process_date": 0,
                "processing_business_date": business_date.isoformat(),
                "process_success_date": process_success_date.isoformat(),
            }
        except Exception as exc:
            mark_macro_run_failed(run, str(exc))
            session.commit()
            logger.warning(
                "macro_sync 系列失败: series_key={} error={} elapsed={:.1f}s",
                series.series_key,
                exc,
                perf_counter() - started_at,
            )
            raise


def fetch_macro_points(
    series_key: str,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, object]:
    normalized_key = normalize_macro_series_key(series_key)
    start_time = _parse_optional_datetime(start)
    end_time = _parse_optional_datetime(end)
    with open_session() as session:
        points = list_macro_points(session, series_key=normalized_key, limit=limit, start=start_time, end=end_time)
        return {
            "series_key": normalized_key,
            "series_code": macro_series_code(normalized_key),
            "points": points,
        }


def fetch_macro_points_batch(
    series_keys: list[str],
    *,
    limit: int = 2000,
    start: str | None = None,
    end: str | None = None,
) -> dict[str, object]:
    cache_key = (
        f"points:{','.join(sorted(set(series_keys)))}"
        f":{limit}:{start or ''}:{end or ''}"
    )
    cached = _macro_points_batch_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]

    start_time = _parse_optional_datetime(start)
    end_time = _parse_optional_datetime(end)
    with open_session() as session:
        rows = list_macro_points_batch(
            session,
            series_keys=series_keys,
            limit=limit,
            start=start_time,
            end=end_time,
        )
        result = {
            "series_count": len(rows),
            "series": rows,
        }
        _macro_points_batch_cache.set(cache_key, result)
        return result


def sync_macro_series_batch(
    series_keys: list[str] | None = None,
    *,
    proxy: str | None = None,
    requested_via: str = "manual",
    schedule_id: str | None = None,
    manual_trigger: bool = False,
) -> dict[str, object]:
    """批量同步宏观序列；单条失败不阻断后续序列，便于定时任务长期运行。"""

    definitions = list_macro_series_definitions() if not series_keys else [get_macro_series_definition(key) for key in series_keys]
    results: list[dict[str, object]] = []
    failed_count = 0
    skipped_count = 0
    batch_request_id = uuid4().hex
    for definition in definitions:
        try:
            with open_session() as session:
                series = ensure_macro_series(session, definition)
                run = create_macro_ingestion_run(session, series)
                proxy_resolution = resolve_yahoo_proxy(proxy) if definition.source_key == "yahoo" else None
                business_date, process_success_date = processing_success_dates()
                run.summary_json = {
                    "series_code": macro_series_code(series.series_key),
                    "manual_trigger": manual_trigger,
                    "schedule_id": schedule_id or "",
                    "requested_via": requested_via,
                    "proxy_source": proxy_resolution.source if proxy_resolution else "",
                    "lookback_period": "10y",
                    "batch_request_id": batch_request_id,
                    "processing_business_date": business_date.isoformat(),
                    "process_success_date": process_success_date.isoformat(),
                }
                session.flush()
                try:
                    already_processed = list_already_processed_entities(
                        session,
                        domain="macro_data",
                        process_key=MACRO_SERIES_PROCESS_KEY,
                        entity_keys=[series.series_key],
                    )
                    if series.series_key in already_processed:
                        run.status = "skipped"
                        run.completed_at = datetime.now(UTC)
                        run.summary_json = {
                            **dict(run.summary_json or {}),
                            "skip_reason": "process_success_date",
                            "series_skipped_by_process_date": 1,
                            "quality_status": "skipped",
                        }
                        session.commit()
                        item = {
                            "run_id": run.id,
                            "series_key": series.series_key,
                            "series_code": macro_series_code(series.series_key),
                            "source_key": series.source_key,
                            "status": run.status,
                            "rows_inserted": 0,
                            "rows_updated": 0,
                            "points_count": 0,
                            "quality_status": "skipped",
                            "series_skipped_by_process_date": 1,
                            "processing_business_date": business_date.isoformat(),
                            "process_success_date": process_success_date.isoformat(),
                        }
                        skipped_count += 1
                    else:
                        frame = download_macro_series(definition, proxy=proxy_resolution.proxy if proxy_resolution else None)
                        rows_inserted, rows_updated = upsert_macro_points(session, series, frame)
                        mark_macro_run_succeeded(
                            run,
                            rows_inserted=rows_inserted,
                            rows_updated=rows_updated,
                            points_count=len(frame),
                        )
                        mark_entity_processed(
                            session,
                            domain="macro_data",
                            process_key=MACRO_SERIES_PROCESS_KEY,
                            entity_key=series.series_key,
                            entity_label=getattr(series, "series_name", series.series_key),
                            source_key=series.source_key,
                            summary_json={
                                "series_code": macro_series_code(series.series_key),
                                "business_date": business_date.isoformat(),
                                "process_success_date": process_success_date.isoformat(),
                                "run_id": run.id,
                                "batch_request_id": batch_request_id,
                                "rows_inserted": rows_inserted,
                                "rows_updated": rows_updated,
                            },
                        )
                        session.commit()
                        item = {
                            "run_id": run.id,
                            "series_key": series.series_key,
                            "series_code": macro_series_code(series.series_key),
                            "source_key": series.source_key,
                            "status": run.status,
                            "rows_inserted": rows_inserted,
                            "rows_updated": rows_updated,
                            "points_count": len(frame),
                            "quality_status": "empty" if len(frame) <= 0 else "ok",
                            "series_skipped_by_process_date": 0,
                            "processing_business_date": business_date.isoformat(),
                            "process_success_date": process_success_date.isoformat(),
                        }
                except Exception as exc:
                    mark_macro_run_failed(run, str(exc))
                    session.commit()
                    raise
            item["requested_via"] = requested_via
            item["manual_trigger"] = manual_trigger
            item["schedule_id"] = schedule_id or ""
            item["batch_request_id"] = batch_request_id
            results.append(item)
        except Exception as exc:
            failed_count += 1
            results.append(
                {
                    "series_key": definition.series_key,
                    "series_code": macro_series_code(definition.series_key),
                    "source_key": definition.source_key,
                    "status": "failed",
                    "requested_via": requested_via,
                    "manual_trigger": manual_trigger,
                    "schedule_id": schedule_id or "",
                    "batch_request_id": batch_request_id,
                    "error_message": str(exc),
                    "rows_inserted": 0,
                    "rows_updated": 0,
                    "points_count": 0,
                    "quality_status": "failed",
                }
            )
    return {
        "status": "succeeded" if failed_count == 0 else "partially_failed",
        "series_count": len(results),
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "series_skipped_by_process_date": skipped_count,
        "results": results,
    }


def sync_macro_category(category: str, *, proxy: str | None = None) -> dict[str, object]:
    """按业务分类批量同步宏观序列，给前端的一键动作使用。"""

    normalized_category = str(category or "").strip().lower()
    if normalized_category not in MACRO_SYNC_CATEGORY_SERIES_KEYS:
        raise ValueError(f"不支持的宏观同步分类：{category}")
    series_keys = list(MACRO_SYNC_CATEGORY_SERIES_KEYS[normalized_category])
    result = sync_macro_series_batch(
        series_keys=series_keys,
        proxy=proxy,
        requested_via="api",
        manual_trigger=True,
    )
    # 批量同步完成（含 skipped / failed 状态变更）后，主动失效 chart summary 缓存。
    invalidate_macro_chart_summary_cache()
    return {
        "category": normalized_category,
        "series_keys": series_keys,
        **result,
    }


def check_macro_series_quality() -> dict[str, object]:
    """返回宏观序列的轻量质量摘要，供 CLI、维护页和调度后验收复用。"""

    catalog = fetch_macro_series_catalog()
    summary = summarize_macro_series(catalog)
    return {
        "status": summary["status"],
        "series_count": summary["series_count"],
        "missing_count": summary["missing_count"],
        "stale_count": summary["stale_count"],
        "series": catalog,
    }
