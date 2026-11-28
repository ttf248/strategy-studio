from __future__ import annotations

"""页面顶部摘要聚合助手。"""

from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta


def _normalized_text(value: object) -> str:
    return str(value or "").strip()


def _normalized_upper(value: object) -> str:
    return _normalized_text(value).upper()


def _normalized_lower(value: object) -> str:
    return _normalized_text(value).lower()


# 历史上有 `yahoo_pipeline` 这个伪 provider 同时承载 Yahoo pipeline workflow
# 的语义。从 v_next 起它不再是独立 provider，所有展示层都把 yahoo_pipeline 折叠到
# 真实渠道 yahoo。这里集中维护归一映射，未来若再有退役 provider 追加即可。
_PROVIDER_KEY_NORMALIZATION: dict[str, str] = {
    "yahoo_pipeline": "yahoo",
}

_PRICE_INTERVAL_STALE_AFTER_DAYS: dict[str, int] = {
    "1d": 7,
    "15m": 2,
    "1m": 1,
}
_DEFAULT_INTRADAY_STALE_AFTER_DAYS = 2


def _normalize_provider_key(value: object) -> str:
    """把历史/伪 provider_key 归一为真实渠道，区分大小写。"""

    normalized = _normalized_lower(value)
    return _PROVIDER_KEY_NORMALIZATION.get(normalized, normalized) or "yahoo"


def _safe_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _bucketize(counter: Counter[str]) -> list[dict[str, object]]:
    return [
        {"key": key, "count": count}
        for key, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
        if key
    ]


def _first_non_empty(value: object, *fallbacks: object) -> str:
    candidates = (value, *fallbacks)
    for candidate in candidates:
        normalized = _normalized_text(candidate)
        if normalized:
            return normalized
    return ""


def _data_profile_bucketize(counter: Counter[tuple[str, str, str]]) -> list[dict[str, object]]:
    return [
        {
            "provider_key": provider_key,
            "adjustment_kind": adjustment_kind,
            "source_kind": source_kind,
            "count": count,
        }
        for (provider_key, adjustment_kind, source_kind), count in sorted(
            counter.items(),
            key=lambda item: (-item[1], item[0][0], item[0][1], item[0][2]),
        )
        if provider_key or adjustment_kind or source_kind
    ]


def _interval_sort_key(interval: object) -> tuple[int, int, str]:
    normalized = _normalized_lower(interval)
    if normalized.endswith("m") and normalized[:-1].isdigit():
        return (0, int(normalized[:-1]), normalized)
    if normalized.endswith("h") and normalized[:-1].isdigit():
        return (1, int(normalized[:-1]), normalized)
    if normalized.endswith("d") and normalized[:-1].isdigit():
        return (2, int(normalized[:-1]), normalized)
    return (9, 0, normalized)


def _interval_bucketize(counter: Counter[str]) -> list[dict[str, object]]:
    return [
        {"key": key, "count": count}
        for key, count in sorted(counter.items(), key=lambda item: _interval_sort_key(item[0]))
        if key
    ]


def _is_minute_interval(interval: object) -> bool:
    normalized = _normalized_lower(interval)
    return normalized.endswith("m") and normalized[:-1].isdigit()


def _interval_stale_after_days(interval: object) -> int:
    normalized = _normalized_lower(interval)
    if normalized in _PRICE_INTERVAL_STALE_AFTER_DAYS:
        return _PRICE_INTERVAL_STALE_AFTER_DAYS[normalized]
    if _is_minute_interval(normalized):
        return _DEFAULT_INTRADAY_STALE_AFTER_DAYS
    return _PRICE_INTERVAL_STALE_AFTER_DAYS["1d"]


def _parse_optional_datetime(value: object) -> datetime | None:
    normalized = _normalized_text(value)
    if not normalized:
        return None
    try:
        parsed = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _format_date_only(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(UTC).date().isoformat()


def _health_label(status: object) -> str:
    normalized = _normalized_lower(status)
    if normalized == "ok":
        return "健康"
    if normalized == "attention":
        return "待关注"
    return "无数据"


def infer_market_code(exchange: object, symbol: object) -> str:
    normalized_exchange = _normalized_upper(exchange)
    if normalized_exchange in {"US", "HK", "SH", "SZ", "BJ", "CN"}:
        return normalized_exchange
    # Yahoo 日股后缀为 ".T"，统一归入 "JP" 市场代码，
    # 与 sync.py 的 _normalize_sync_market 保持一致。
    if normalized_exchange == "T":
        return "JP"
    normalized_symbol = _normalized_upper(symbol)
    if "." not in normalized_symbol:
        return "US" if normalized_symbol else ""
    suffix = normalized_symbol.rsplit(".", maxsplit=1)[-1]
    if suffix in {"HK", "SH", "SZ", "BJ", "US"}:
        return suffix
    if suffix == "T":
        return "JP"
    return suffix or "US"


def summarize_backtest_jobs(jobs: Iterable[dict[str, object]]) -> dict[str, object]:
    """对回测任务列表聚合首屏摘要。

    支持两种入参形态：

    - 旧的"已序列化字典"形态（``request_payload`` 嵌套），由
      ``serialize_backtest_job`` 给出，保留了向后兼容；
    - 新的"轻量投影"形态（``stream_backtest_jobs_for_summary`` 给出），字段直接
      平铺到顶层，避开 ``request_payload`` 解析。

    两种形态的字段名差异由 ``_extract_job_summary_field`` 统一吸收，避免调用方
    重复实现字段映射。
    """

    normalized_jobs = list(jobs)
    status_counter: Counter[str] = Counter()
    type_counter: Counter[str] = Counter()
    market_counter: Counter[str] = Counter()
    interval_counter: Counter[str] = Counter()
    strategy_counter: Counter[str] = Counter()
    data_profile_counter: Counter[tuple[str, str, str]] = Counter()
    latest_submitted_at = ""
    latest_completed_at = ""
    latest_failed_at = ""

    for job in normalized_jobs:
        status = _extract_job_summary_field(job, "status")
        job_type = _extract_job_summary_field(job, "job_type")
        symbol = _extract_job_summary_field(job, "symbol")
        interval = _extract_job_summary_field(job, "interval")
        strategy_kind = _extract_job_summary_field(job, "strategy_kind")
        provider_key = _normalize_provider_key(_extract_job_summary_field(job, "provider_key"))
        adjustment_kind = _extract_job_summary_field(job, "adjustment_kind")
        market_code = infer_market_code("", symbol)
        submitted_at = _format_iso_timestamp(job.get("submitted_at"))
        completed_at = _format_iso_timestamp(job.get("completed_at"))

        if status:
            status_counter[status] += 1
        if job_type:
            type_counter[job_type] += 1
        if market_code:
            market_counter[market_code] += 1
        if interval:
            interval_counter[interval] += 1
        if strategy_kind:
            strategy_counter[strategy_kind] += 1
        if provider_key or adjustment_kind:
            data_profile_counter[(provider_key, adjustment_kind, "backtest_request")] += 1
        if submitted_at and submitted_at > latest_submitted_at:
            latest_submitted_at = submitted_at
        if completed_at and completed_at > latest_completed_at:
            latest_completed_at = completed_at
        if status == "failed" and completed_at and completed_at > latest_failed_at:
            latest_failed_at = completed_at

    active_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"queued", "running", "cancel_requested"}
    )
    completed_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"succeeded", "completed"}
    )
    failed_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"failed", "partially_failed"}
    )
    return {
        "total_count": len(normalized_jobs),
        "active_count": active_count,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "status_counts": _bucketize(status_counter),
        "type_counts": _bucketize(type_counter),
        "market_counts": _bucketize(market_counter),
        "interval_counts": _bucketize(interval_counter),
        "strategy_counts": _bucketize(strategy_counter),
        "data_profile_counts": _data_profile_bucketize(data_profile_counter),
        "latest_submitted_at": latest_submitted_at,
        "latest_completed_at": latest_completed_at,
        "latest_failed_at": latest_failed_at,
    }


def _extract_job_summary_field(job: dict[str, object], field: str) -> str:
    """兼容新旧形态：旧形态字段在 ``request_payload`` 里，新形态直接平铺。"""

    if field in job and not job.get("request_payload"):
        return _normalized_lower(job.get(field))
    request_payload = dict(job.get("request_payload") or {})
    payload_key = {
        "provider_key": "market_data_provider",
        "adjustment_kind": "market_data_adjustment_kind",
    }.get(field, field)
    return _normalized_lower(request_payload.get(payload_key))


def _format_iso_timestamp(value: object) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat(sep=" ")
        except TypeError:
            return value.isoformat()
    return _normalized_text(value)


def _extract_report_validation_net_return(report: dict[str, object]) -> float:
    summary_metrics = dict(report.get("summary_metrics") or {})
    validation = dict(summary_metrics.get("validation") or {})
    candidate = validation.get("NetReturnPct", validation.get("ReturnPct"))
    if candidate is None and "validation_net_return_pct" in report:
        candidate = report.get("validation_net_return_pct")
    try:
        return float(candidate or 0.0)
    except (TypeError, ValueError):
        return 0.0


def summarize_reports(reports: Iterable[dict[str, object]]) -> dict[str, object]:
    normalized_reports = list(reports)
    market_counter: Counter[str] = Counter()
    asset_type_counter: Counter[str] = Counter()
    interval_counter: Counter[str] = Counter()
    strategy_counter: Counter[str] = Counter()
    data_profile_counter: Counter[tuple[str, str, str]] = Counter()
    latest_created_at = ""
    positive_count = 0

    for report in normalized_reports:
        market_code = infer_market_code(report.get("exchange"), report.get("symbol"))
        asset_type = _normalized_lower(report.get("asset_type"))
        interval = _normalized_text(report.get("interval"))
        strategy_kind = _normalized_lower(report.get("strategy_kind"))
        provider_key = _normalize_provider_key(report.get("market_data_provider"))
        adjustment_kind = _normalized_lower(report.get("market_data_adjustment_kind"))
        source_kind = _normalized_lower(report.get("data_source_kind"))
        created_at = _format_iso_timestamp(report.get("created_at"))

        if market_code:
            market_counter[market_code] += 1
        if asset_type:
            asset_type_counter[asset_type] += 1
        if interval:
            interval_counter[interval] += 1
        if strategy_kind:
            strategy_counter[strategy_kind] += 1
        if provider_key or adjustment_kind or source_kind:
            data_profile_counter[(provider_key, adjustment_kind, source_kind)] += 1
        if created_at and created_at > latest_created_at:
            latest_created_at = created_at
        if _extract_report_validation_net_return(report) > 0:
            positive_count += 1

    return {
        "total_count": len(normalized_reports),
        "positive_count": positive_count,
        "market_counts": _bucketize(market_counter),
        "asset_type_counts": _bucketize(asset_type_counter),
        "interval_counts": _bucketize(interval_counter),
        "strategy_counts": _bucketize(strategy_counter),
        "data_profile_counts": _data_profile_bucketize(data_profile_counter),
        "latest_created_at": latest_created_at,
    }


def summarize_ingestion_jobs(jobs: Iterable[dict[str, object]]) -> dict[str, object]:
    normalized_jobs = list(jobs)
    status_counter: Counter[str] = Counter()
    type_counter: Counter[str] = Counter()
    market_counter: Counter[str] = Counter()
    data_profile_counter: Counter[tuple[str, str, str]] = Counter()
    latest_requested_at = ""
    latest_completed_at = ""

    for job in normalized_jobs:
        status = _normalized_lower(job.get("status"))
        job_type = _normalized_lower(job.get("job_type"))
        target_symbol = _normalized_text(job.get("target_symbol"))
        target_symbol_set = _normalized_text(job.get("target_symbol_set"))
        # 导入任务会写入 raw provider_key 字符串（含历史 yahoo_pipeline）。
        # 先按 job.workflow_type / job_type 推断真实模式再归一 provider，
        # 确保顶层 data_profile 桶只按真实渠道统计。
        workflow_type = _normalized_lower(job.get("workflow_type"))
        if not workflow_type and job_type:
            workflow_type = "pipeline" if job_type.startswith("yahoo_pipeline") else "single"
        provider_key = _normalize_provider_key(job.get("provider_key"))
        if provider_key == "yahoo" and workflow_type == "pipeline":
            # 旧数据无 workflow_type 字段时，job_type 前缀已经是分桶依据；
            # 不再额外折叠——所有 yahoo_pipeline 渠道桶已经收敛到 yahoo 桶内。
            pass
        requested_at = _normalized_text(job.get("requested_at"))
        completed_at = _normalized_text(job.get("completed_at"))

        if status:
            status_counter[status] += 1
        if job_type:
            type_counter[job_type] += 1
        if target_symbol:
            market_code = infer_market_code("", target_symbol)
            if market_code:
                market_counter[market_code] += 1
        elif target_symbol_set:
            market_counter["global"] += 1
        if provider_key:
            data_profile_counter[(provider_key, "raw", "market_data_ingestion")] += 1
        if requested_at and requested_at > latest_requested_at:
            latest_requested_at = requested_at
        if completed_at and completed_at > latest_completed_at:
            latest_completed_at = completed_at

    active_count = sum(
        count
        for status, count in status_counter.items()
        if status in {"queued", "running", "cancel_requested"}
    )
    return {
        "total_count": len(normalized_jobs),
        "active_count": active_count,
        "status_counts": _bucketize(status_counter),
        "type_counts": _bucketize(type_counter),
        "market_counts": _bucketize(market_counter),
        "data_profile_counts": _data_profile_bucketize(data_profile_counter),
        "latest_requested_at": latest_requested_at,
        "latest_completed_at": latest_completed_at,
    }


def summarize_macro_series(
    series_rows: Iterable[dict[str, object]],
    *,
    now: datetime | None = None,
    stale_after_days: int = 7,
) -> dict[str, object]:
    normalized_rows = list(series_rows)
    category_counter: Counter[str] = Counter()
    source_counter: Counter[str] = Counter()
    latest_data_date = ""
    latest_ingested_at = ""
    missing_count = 0
    stale_count = 0
    point_count = 0
    reference_time = now or datetime.now(UTC)
    stale_before = reference_time - timedelta(days=max(1, stale_after_days))

    for row in normalized_rows:
        category = _normalized_lower(row.get("category"))
        source_key = _normalized_lower(row.get("source_key"))
        points = _safe_int(row.get("point_count"))
        last_data_date = _normalized_text(row.get("last_data_date"))
        last_ingested = _normalized_text(row.get("last_ingested_at"))
        point_count += points
        if category:
            category_counter[category] += 1
        if source_key:
            source_counter[source_key] += 1
        if last_data_date and last_data_date > latest_data_date:
            latest_data_date = last_data_date
        if last_ingested and last_ingested > latest_ingested_at:
            latest_ingested_at = last_ingested
        if points <= 0:
            missing_count += 1
            continue
        if not last_data_date:
            stale_count += 1
            continue
        try:
            parsed_date = datetime.fromisoformat(last_data_date.replace("Z", "+00:00"))
        except ValueError:
            stale_count += 1
            continue
        if parsed_date.tzinfo is None:
            parsed_date = parsed_date.replace(tzinfo=UTC)
        if parsed_date < stale_before:
            stale_count += 1

    return {
        "series_count": len(normalized_rows),
        "point_count": point_count,
        "fx_series_count": _safe_int(category_counter.get("fx")),
        "yield_series_count": _safe_int(category_counter.get("yield")),
        "latest_data_date": latest_data_date,
        "latest_ingested_at": latest_ingested_at,
        "missing_count": missing_count,
        "stale_count": stale_count,
        "status": "ok" if missing_count == 0 and stale_count == 0 else "attention",
        "category_counts": _bucketize(category_counter),
        "source_counts": _bucketize(source_counter),
    }


def _summarize_price_scope(
    coverage_rows: Iterable[dict[str, object]],
    *,
    now: datetime | None = None,
) -> dict[str, object]:
    normalized_rows = list(coverage_rows)
    unique_symbols: set[str] = set()
    minute_bar_counter: Counter[str] = Counter()
    daily_bar_count = 0
    oldest_bar_time: datetime | None = None
    latest_bar_time: datetime | None = None
    reference_time = now or datetime.now(UTC)
    interval_rows: dict[str, dict[str, object]] = {}

    for row in normalized_rows:
        symbol = _normalized_text(row.get("symbol"))
        interval = _normalized_lower(row.get("interval"))
        bar_count = _safe_int(row.get("bar_count"))
        start_time = _parse_optional_datetime(row.get("start_time"))
        end_time = _parse_optional_datetime(row.get("end_time"))
        if not symbol or not interval or bar_count <= 0:
            continue

        unique_symbols.add(symbol)
        if interval == "1d":
            daily_bar_count += bar_count
        elif _is_minute_interval(interval):
            minute_bar_counter[interval] += bar_count

        if start_time is not None and (oldest_bar_time is None or start_time < oldest_bar_time):
            oldest_bar_time = start_time
        if end_time is not None and (latest_bar_time is None or end_time > latest_bar_time):
            latest_bar_time = end_time

        interval_state = interval_rows.setdefault(
            interval,
            {
                "interval": interval,
                "bar_count": 0,
                "symbols": set(),
                "oldest_bar_time": None,
                "latest_bar_time": None,
                "freshness_floor_time": None,
            },
        )
        interval_state["bar_count"] = _safe_int(interval_state.get("bar_count")) + bar_count
        cast_symbols = interval_state["symbols"]
        if isinstance(cast_symbols, set):
            cast_symbols.add(symbol)
        current_oldest = interval_state.get("oldest_bar_time")
        if start_time is not None and (current_oldest is None or start_time < current_oldest):
            interval_state["oldest_bar_time"] = start_time
        current_latest = interval_state.get("latest_bar_time")
        if end_time is not None and (current_latest is None or end_time > current_latest):
            interval_state["latest_bar_time"] = end_time
        current_floor = interval_state.get("freshness_floor_time")
        if end_time is not None and (current_floor is None or end_time < current_floor):
            interval_state["freshness_floor_time"] = end_time

    interval_health: list[dict[str, object]] = []
    stale_interval_count = 0
    freshness_floor_time: datetime | None = None
    for interval, state in sorted(interval_rows.items(), key=lambda item: _interval_sort_key(item[0])):
        stale_after_days = _interval_stale_after_days(interval)
        freshness_floor = state.get("freshness_floor_time")
        latest_interval_bar = state.get("latest_bar_time")
        interval_stale_before = reference_time - timedelta(days=max(1, stale_after_days))
        is_stale = bool(
            freshness_floor is not None and freshness_floor < interval_stale_before
        )
        if is_stale:
            stale_interval_count += 1
        if freshness_floor is not None and (freshness_floor_time is None or freshness_floor < freshness_floor_time):
            freshness_floor_time = freshness_floor
        interval_health.append(
            {
                "interval": interval,
                "symbol_count": len(state.get("symbols") or []),
                "bar_count": _safe_int(state.get("bar_count")),
                "oldest_bar_date": _format_date_only(state.get("oldest_bar_time")),
                "latest_bar_date": _format_date_only(latest_interval_bar),
                "freshness_floor_date": _format_date_only(freshness_floor),
                "stale_after_days": stale_after_days,
                "is_stale": is_stale,
                "health": "attention" if is_stale else "ok",
                "health_label": _health_label("attention" if is_stale else "ok"),
            }
        )

    if not interval_health:
        health = "empty"
    elif stale_interval_count > 0:
        health = "attention"
    else:
        health = "ok"

    return {
        "total_symbols": len(unique_symbols),
        "daily_bar_count": daily_bar_count,
        "minute_bar_counts": _interval_bucketize(minute_bar_counter),
        "oldest_bar_date": _format_date_only(oldest_bar_time),
        "latest_bar_date": _format_date_only(latest_bar_time),
        "freshness_floor_date": _format_date_only(freshness_floor_time),
        "stale_interval_count": stale_interval_count,
        "health": health,
        "health_label": _health_label(health),
        "interval_health": interval_health,
    }


def summarize_market_data_management_overview(
    *,
    coverages: Iterable[dict[str, object]],
    market_universe_counts: Iterable[dict[str, object]] | None = None,
    macro_summary: dict[str, object] | None = None,
    now: datetime | None = None,
) -> dict[str, object]:
    normalized_coverages = list(coverages)
    reference_time = now or datetime.now(UTC)
    grouped_coverages: dict[str, list[dict[str, object]]] = {}
    daily_symbols_by_market: dict[str, set[str]] = {}
    daily_symbols_all: set[str] = set()
    for coverage in normalized_coverages:
        market_code = infer_market_code(coverage.get("exchange"), coverage.get("symbol"))
        grouped_coverages.setdefault(market_code or "UNKNOWN", []).append(coverage)
        symbol = _normalized_text(coverage.get("symbol"))
        interval = _normalized_lower(coverage.get("interval"))
        if symbol and interval == "1d":
            normalized_market = market_code or "UNKNOWN"
            daily_symbols_by_market.setdefault(normalized_market, set()).add(symbol)
            daily_symbols_all.add(symbol)

    market_universe_count_map: dict[str, int] = {}
    for row in list(market_universe_counts or []):
        market_code = _normalized_text(row.get("market_code"))
        if not market_code:
            continue
        market_universe_count_map[market_code] = _safe_int(row.get("symbol_count"))

    market_breakdown = []
    market_codes = set(grouped_coverages) | set(market_universe_count_map)
    for market_code in market_codes:
        rows = grouped_coverages.get(market_code, [])
        summary = _summarize_price_scope(rows, now=reference_time)
        market_universe_symbol_count = market_universe_count_map.get(market_code, 0)
        daily_kline_symbol_count = len(daily_symbols_by_market.get(market_code, set()))
        market_breakdown.append(
            {
                "market": market_code,
                **summary,
                "market_universe_symbol_count": market_universe_symbol_count,
                "with_kline_symbol_count": daily_kline_symbol_count,
                "without_kline_symbol_count": max(
                    market_universe_symbol_count - daily_kline_symbol_count,
                    0,
                ),
            }
        )
    market_breakdown.sort(
        key=lambda item: (
            -max(
                _safe_int(item.get("market_universe_symbol_count")),
                _safe_int(item.get("total_symbols")),
            ),
            _normalized_text(item.get("market")),
        )
    )

    price_summary = _summarize_price_scope(normalized_coverages, now=reference_time)
    total_market_universe_symbols = sum(market_universe_count_map.values())
    total_with_kline_symbols = len(daily_symbols_all)

    macro_payload = {
        "series_count": _safe_int((macro_summary or {}).get("series_count")),
        "point_count": _safe_int((macro_summary or {}).get("point_count")),
        "fx_series_count": _safe_int((macro_summary or {}).get("fx_series_count")),
        "yield_series_count": _safe_int((macro_summary or {}).get("yield_series_count")),
        "latest_data_date": _first_non_empty((macro_summary or {}).get("latest_data_date")),
        "latest_ingested_at": _first_non_empty((macro_summary or {}).get("latest_ingested_at")),
        "missing_count": _safe_int((macro_summary or {}).get("missing_count")),
        "stale_count": _safe_int((macro_summary or {}).get("stale_count")),
        "status": _first_non_empty((macro_summary or {}).get("status"), "attention"),
        "health_label": _health_label(_first_non_empty((macro_summary or {}).get("status"), "attention")),
        "category_counts": list((macro_summary or {}).get("category_counts") or []),
        "source_counts": list((macro_summary or {}).get("source_counts") or []),
    }
    return {
        "price_summary": {
            **price_summary,
            "market_universe_symbol_count": total_market_universe_symbols,
            "with_kline_symbol_count": total_with_kline_symbols,
            "without_kline_symbol_count": max(
                total_market_universe_symbols - total_with_kline_symbols,
                0,
            ),
            "market_breakdown": market_breakdown,
        },
        "macro_summary": macro_payload,
        "freshness_policy": {
            "interval_stale_thresholds": [
                {"interval": interval, "stale_after_days": stale_after_days}
                for interval, stale_after_days in sorted(
                    _PRICE_INTERVAL_STALE_AFTER_DAYS.items(),
                    key=lambda item: _interval_sort_key(item[0]),
                )
            ],
            "default_intraday_stale_after_days": _DEFAULT_INTRADAY_STALE_AFTER_DAYS,
        },
    }


def summarize_market_data_header(
    *,
    overview: dict[str, object],
    provider_summaries: Iterable[dict[str, object]],
    ingestion_jobs: Iterable[dict[str, object]],
    coverages: Iterable[dict[str, object]],
    macro_summary: dict[str, object] | None = None,
) -> dict[str, object]:
    provider_rows = list(provider_summaries)
    coverage_rows = list(coverages)
    ingestion_summary = summarize_ingestion_jobs(ingestion_jobs)

    market_counter: Counter[str] = Counter()
    provider_counter: Counter[str] = Counter()
    data_profile_counter: Counter[tuple[str, str, str]] = Counter()

    unique_symbols: set[str] = set()
    for coverage in coverage_rows:
        symbol = _normalized_text(coverage.get("symbol"))
        if symbol:
            unique_symbols.add(symbol)
        market_code = infer_market_code(coverage.get("exchange"), symbol)
        if market_code:
            market_counter[market_code] += 1

    for provider in provider_rows:
        provider_key = _normalize_provider_key(provider.get("provider_key"))
        if provider_key:
            provider_counter[provider_key] += _safe_int(provider.get("series_count")) or 1
        adjustment_kinds = provider.get("adjustment_kinds")
        normalized_adjustments = []
        if isinstance(adjustment_kinds, list):
            normalized_adjustments = [_normalized_lower(item) for item in adjustment_kinds if _normalized_text(item)]
        if not normalized_adjustments:
            normalized_adjustments = ["raw"]
        for adjustment_kind in normalized_adjustments:
            data_profile_counter[(provider_key, adjustment_kind, "market_data_series")] += _safe_int(provider.get("series_count")) or 1

    return {
        "total_symbols": len(unique_symbols) or _safe_int(overview.get("instrument_count")),
        "active_job_count": _safe_int(ingestion_summary.get("active_count")),
        "market_counts": _bucketize(market_counter),
        "provider_counts": _bucketize(provider_counter),
        "job_status_counts": list(ingestion_summary.get("status_counts") or []),
        "job_type_counts": list(ingestion_summary.get("type_counts") or []),
        "data_profile_counts": _data_profile_bucketize(data_profile_counter),
        "latest_completed_at": _normalized_text(ingestion_summary.get("latest_completed_at")),
        "macro_summary": {
            "series_count": _safe_int((macro_summary or {}).get("series_count")),
            "point_count": _safe_int((macro_summary or {}).get("point_count")),
            "fx_series_count": _safe_int((macro_summary or {}).get("fx_series_count")),
            "yield_series_count": _safe_int((macro_summary or {}).get("yield_series_count")),
            "latest_data_date": _first_non_empty((macro_summary or {}).get("latest_data_date")),
            "latest_ingested_at": _first_non_empty((macro_summary or {}).get("latest_ingested_at")),
            "missing_count": _safe_int((macro_summary or {}).get("missing_count")),
            "stale_count": _safe_int((macro_summary or {}).get("stale_count")),
            "status": _first_non_empty((macro_summary or {}).get("status"), "attention"),
            "category_counts": list((macro_summary or {}).get("category_counts") or []),
            "source_counts": list((macro_summary or {}).get("source_counts") or []),
        },
    }


def build_dashboard_header_summary(
    *,
    market_data_summary: dict[str, object],
    backtest_summary: dict[str, object],
    report_summary: dict[str, object],
) -> dict[str, object]:
    return {
        "data": market_data_summary,
        "backtests": backtest_summary,
        "reports": report_summary,
        "generated_at": datetime.now().isoformat(sep=" "),
    }
