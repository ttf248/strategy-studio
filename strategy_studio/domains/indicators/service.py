from __future__ import annotations

"""技术指标服务层。"""

from datetime import datetime
from typing import Callable

import pandas as pd
from sqlalchemy.orm import Session

from strategy_studio.core.cache import TTLCache
from strategy_studio.persistence.models import MarketDataSeries
from strategy_studio.persistence.session import open_session
from strategy_studio.domains.indicators.calculator import calculate_indicator_frame
from strategy_studio.domains.indicators.catalog import (
    DEFAULT_INDICATOR_KEYS,
    get_indicator_definition,
    list_indicator_definitions,
    list_persisted_indicator_parameters,
    normalize_indicator_parameters,
    parameter_hash,
)
from strategy_studio.core.dataframes import normalize_ohlcv_frame_for_calculation
from strategy_studio.persistence.repositories.indicators import (
    create_indicator_calculation_run,
    list_indicator_points,
    load_market_data_frame_for_indicators,
    mark_indicator_run_failed,
    mark_indicator_run_succeeded,
    summarize_indicator_coverage,
    upsert_indicator_payloads,
)
from strategy_studio.persistence.repositories.market_data import get_active_market_data_series_for_symbol


# 子任务 3：指标目录是"启动后基本不变"的注册表数据；缓存 60s 既吸收高频
# 轮询（K 线页 + 模板编辑器每次都拉），又允许热更新新指标时手动失效。
_indicator_catalog_cache = TTLCache(default_ttl_seconds=60.0)

def fetch_indicator_catalog() -> list[dict[str, object]]:
    cached = _indicator_catalog_cache.get("indicator_catalog")
    if cached is not None:
        return cached  # type: ignore[return-value]
    payload = [definition.to_dict() for definition in list_indicator_definitions()]
    _indicator_catalog_cache.set("indicator_catalog", payload)
    return payload


def invalidate_indicator_catalog_cache() -> None:
    """动态注册新指标后调用：清空指标目录缓存。"""

    _indicator_catalog_cache.invalidate()


def _public_parameters(parameters: dict[str, object]) -> dict[str, object]:
    """隐藏派生表内部元数据，保持 API 参数契约稳定。"""

    return {key: value for key, value in dict(parameters or {}).items() if not str(key).startswith("_")}


def _ensure_default_indicator_parameters(indicator_key: str, parameters: dict[str, object]) -> None:
    definition = get_indicator_definition(indicator_key)
    allowed_parameters = list_persisted_indicator_parameters(definition.key)
    if parameters not in allowed_parameters:
        raise ValueError(f"{definition.display_name} 派生表仅保存默认参数结果，请使用默认参数读取。")


def _inject_indicator_columns(
    target_frame: pd.DataFrame | None,
    values: pd.DataFrame,
    indicator_key: str,
    parameters: dict[str, object],
) -> None:
    """将指标计算结果注入原始 OHLCV 帧，供后续信号计算器复用。

    ``target_frame`` 为 None 时跳过注入（无调用方帧）。
    注入使用位置对齐，因为 target_frame 与 values 源于同一数据。
    """

    if target_frame is None or values is None or values.empty:
        return
    if len(values) != len(target_frame):
        return
    if indicator_key == "ema":
        span = int(parameters.get("span", 20))
        if "ema" in values.columns:
            target_frame[f"ema{span}"] = values["ema"].values
    elif indicator_key == "sma":
        window = int(parameters.get("window", 20))
        if "sma" in values.columns:
            target_frame[f"sma{window}"] = values["sma"].values
    elif indicator_key in {"macd", "rsi", "bollinger", "donchian", "volume_spike", "adx", "atr"}:
        for col in values.columns:
            if col not in target_frame.columns:
                target_frame[col] = values[col].values


def recalculate_default_indicators_for_series(
    session: Session,
    *,
    series: MarketDataSeries,
    indicator_keys: tuple[str, ...] = DEFAULT_INDICATOR_KEYS,
    affected_start: datetime | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    market_data_frame: pd.DataFrame | None = None,
    expected_source_revision: int | None = None,
) -> dict[str, object]:
    """为单个 K 线序列重算默认指标。

    该函数在行情同步事务内调用；指标是派生数据，单个指标失败会让本次 run 标失败，
    但不会修改 K 线事实表结构。调用方可选择捕获异常后继续提交行情。
    """

    normalized_keys = [get_indicator_definition(key).key for key in indicator_keys]
    from strategy_studio.domains.market_data.source_guard import DerivativeSourceConflict, lock_derivative_sources
    from strategy_studio.persistence.repositories.job_leases import LeaseLostError

    source_revision = max(1, int(series.content_revision or 1))
    if market_data_frame is not None:
        if expected_source_revision is None:
            raise ValueError("内存行情必须同时提供 expected_source_revision。")
        if expected_source_revision != source_revision:
            raise DerivativeSourceConflict(f"内存行情来源版本已变化：series_id={series.id}")
    run = None
    frame = normalize_ohlcv_frame_for_calculation(
        market_data_frame if market_data_frame is not None else load_market_data_frame_for_indicators(session, series)
    )
    from strategy_studio.domains.indicators.calculator import _prepare_price_frame

    _price_frame = _prepare_price_frame(frame)
    rows_upserted = 0
    try:
        total_indicators = len(normalized_keys)
        indicator_payloads: list[dict[str, object]] = []
        for index, indicator_key in enumerate(normalized_keys, start=1):
            definition = get_indicator_definition(indicator_key)
            if on_progress is not None:
                on_progress(
                    {
                        "kind": "indicator",
                        "key": indicator_key,
                        "display_name": definition.display_name,
                        "index": index,
                        "total": total_indicators,
                    }
                )
            for parameters in list_persisted_indicator_parameters(indicator_key):
                values = calculate_indicator_frame(frame, indicator_key, parameters, _prepared_frame=_price_frame)
                _inject_indicator_columns(market_data_frame, values, indicator_key, parameters)
                indicator_payloads.append(
                    {
                        "indicator_key": indicator_key,
                        "parameters": dict(parameters),
                        "formula_version": definition.formula_version,
                        "values": values,
                    }
                )
        lock_derivative_sources(session, {int(series.id): source_revision})
        run = create_indicator_calculation_run(
            session,
            series=series,
            indicator_keys=normalized_keys,
            parameter_scope={"scope": "default", "mode": "incremental" if affected_start else "full"},
        )
        rows_upserted += upsert_indicator_payloads(
            session,
            series=series,
            indicator_payloads=indicator_payloads,
            start=affected_start,
        )
        first_bar_time = None if frame.empty else frame["Date"].min().to_pydatetime()
        last_bar_time = None if frame.empty else frame["Date"].max().to_pydatetime()
        mark_indicator_run_succeeded(
            run,
            rows_upserted=rows_upserted,
            first_bar_time=first_bar_time,
            last_bar_time=last_bar_time,
        )
        return {
            "run_id": run.id,
            "status": run.status,
            "series_id": series.id,
            "indicator_count": len(normalized_keys),
            "rows_upserted": rows_upserted,
        }
    except LeaseLostError:
        raise
    except Exception as exc:
        if run is not None:
            mark_indicator_run_failed(run, str(exc))
        raise


def _resolve_single_series(
    session: Session,
    *,
    symbol: str,
    interval: str,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> MarketDataSeries:
    series = get_active_market_data_series_for_symbol(
        session,
        symbol=symbol,
        interval=interval,
        provider_key=provider_key,
        adjustment_kind=adjustment_kind,
    )
    if series is None:
        raise ValueError(f"无法唯一定位指标计算序列：symbol={symbol} interval={interval} provider={provider_key} adjustment={adjustment_kind}")
    return series


def recalculate_indicators_for_symbol(
    *,
    symbol: str,
    interval: str,
    indicator_keys: list[str] | None = None,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> dict[str, object]:
    from strategy_studio.domains.market_data.source_guard import DerivativeSourceConflict

    for attempt in range(2):
        try:
            with open_session() as session:
                series = _resolve_single_series(
                    session,
                    symbol=symbol.strip().upper(),
                    interval=interval,
                    provider_key=provider_key,
                    adjustment_kind=adjustment_kind,
                )
                result = recalculate_default_indicators_for_series(
                    session,
                    series=series,
                    indicator_keys=tuple(indicator_keys or DEFAULT_INDICATOR_KEYS),
                )
                session.commit()
                return result
        except DerivativeSourceConflict:
            if attempt:
                raise



def fetch_indicator_points(
    *,
    symbol: str,
    interval: str,
    indicator_key: str,
    parameters: dict[str, object] | None = None,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    normalized_parameters = normalize_indicator_parameters(indicator_key, parameters)
    _ensure_default_indicator_parameters(indicator_key, normalized_parameters)
    stable_hash = parameter_hash(normalized_parameters)
    with open_session() as session:
        series = _resolve_single_series(
            session,
            symbol=symbol.strip().upper(),
            interval=interval,
            provider_key=provider_key,
            adjustment_kind=adjustment_kind,
        )
        points = list_indicator_points(
            session,
            series_id=series.id,
            indicator_key=get_indicator_definition(indicator_key).key,
            parameters=normalized_parameters,
            parameter_hash_value=stable_hash,
            start=pd_timestamp(start),
            end=pd_timestamp(end),
            limit=limit,
        )
        return {
            "symbol": symbol.strip().upper(),
            "interval": interval,
            "series_id": series.id,
            "indicator_key": get_indicator_definition(indicator_key).key,
            "parameter_hash": stable_hash,
            "parameters": _public_parameters(normalized_parameters),
            "points": [
                {
                    **point,
                    "parameters": _public_parameters(dict(point.get("parameters") or {})),
                }
                for point in points
            ],
        }


def fetch_indicator_batch(
    *,
    symbol: str,
    interval: str,
    indicator_requests: list[dict[str, object]],
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    """批量读取同一合约周期下的一组指标，减少 K 线图多指标场景的 HTTP 往返。"""

    normalized_symbol = symbol.strip().upper()
    if not indicator_requests:
        raise ValueError("批量指标查询至少需要一个 indicator。")
    series_payloads: list[dict[str, object]] = []
    for request in indicator_requests:
        indicator_key = str(request.get("indicator_key") or "").strip().lower()
        if not indicator_key:
            raise ValueError("indicator_key 不能为空。")
        parameters = request.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            raise ValueError(f"{indicator_key} 的 parameters 必须是对象。")
        series_payloads.append(
            fetch_indicator_points(
                symbol=normalized_symbol,
                interval=interval,
                indicator_key=indicator_key,
                parameters=parameters,
                provider_key=provider_key,
                adjustment_kind=adjustment_kind,
                start=start,
                end=end,
                limit=limit,
            )
        )
    return {
        "symbol": normalized_symbol,
        "interval": interval,
        "provider": provider_key,
        "adjustment_kind": adjustment_kind,
        "series": series_payloads,
    }


def backfill_indicators_for_symbol(
    *,
    symbol: str,
    interval: str,
    indicator_keys: list[str] | None = None,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> dict[str, object]:
    """命令行回填入口：定位单条行情序列后全量重算指定指标。"""

    return recalculate_indicators_for_symbol(
        symbol=symbol,
        interval=interval,
        indicator_keys=indicator_keys,
        provider_key=provider_key,
        adjustment_kind=adjustment_kind,
    )


def check_indicators_for_symbol(
    *,
    symbol: str,
    interval: str,
    indicator_keys: list[str] | None = None,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> dict[str, object]:
    """检查指标覆盖是否跟上 K 线序列尾部，用于回填和同步后验收。"""

    normalized_symbol = symbol.strip().upper()
    normalized_keys = [get_indicator_definition(key).key for key in (indicator_keys or DEFAULT_INDICATOR_KEYS)]
    with open_session() as session:
        series = _resolve_single_series(
            session,
            symbol=normalized_symbol,
            interval=interval,
            provider_key=provider_key,
            adjustment_kind=adjustment_kind,
        )
        frame = load_market_data_frame_for_indicators(session, series)
        bar_count = int(len(frame))
        first_bar_time = "" if frame.empty else frame["Date"].min().isoformat(sep=" ")
        last_bar_time = "" if frame.empty else frame["Date"].max().isoformat(sep=" ")
        indicators: list[dict[str, object]] = []
        stale_count = 0
        missing_count = 0
        for key in normalized_keys:
            definition = get_indicator_definition(key)
            parameters = normalize_indicator_parameters(key)
            coverage = summarize_indicator_coverage(
                session,
                series_id=series.id,
                indicator_key=definition.key,
                parameters=parameters,
                parameter_hash_value=parameter_hash(parameters),
            )
            coverage["parameters"] = parameters
            coverage["formula_version"] = definition.formula_version
            coverage["is_missing"] = int(coverage["point_count"] or 0) <= 0
            coverage["is_stale"] = bool(last_bar_time and coverage["last_bar_time"] and coverage["last_bar_time"] < last_bar_time)
            if bool(coverage["is_missing"]):
                missing_count += 1
            elif bool(coverage["is_stale"]):
                stale_count += 1
            indicators.append(coverage)
        status = "ok" if missing_count == 0 and stale_count == 0 else "attention"
        return {
            "symbol": normalized_symbol,
            "interval": interval,
            "series_id": series.id,
            "provider": provider_key,
            "adjustment_kind": adjustment_kind,
            "bar_count": bar_count,
            "first_bar_time": first_bar_time,
            "last_bar_time": last_bar_time,
            "status": status,
            "missing_count": missing_count,
            "stale_count": stale_count,
            "indicators": indicators,
        }


def pd_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    from pandas import Timestamp

    return Timestamp(value).to_pydatetime()
