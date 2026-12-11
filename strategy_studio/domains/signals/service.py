"""行情信号计算与读取服务。

信号用于研究页可视化和人工判断，不作为交易指令。默认信号在 K 线落库后
由派生计算链路写入数据库，前端读取时只返回已落库的点位和事件。
"""

from __future__ import annotations


from strategy_studio.domains.signals.calculation import (
    _field_label_for_definition,
    _field_names_for_definition,
    _jsonable_number,
    _series_points,
    _state_payload,
    _trim_frame,
    _uses_default_signal_parameters,
    calculate_signal_payload,
    get_signal_definition,
    normalize_signal_parameters,
)


from datetime import datetime
from typing import Callable

import pandas as pd
from sqlalchemy import inspect, values
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import MarketDataSeries
from strategy_studio.persistence.session import open_session
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.core.dataframes import normalize_ohlcv_frame_for_calculation
from strategy_studio.persistence.repositories.indicators import load_market_data_frame_with_indicators
from strategy_studio.persistence.repositories.market_data import get_active_market_data_series_for_symbol
from strategy_studio.persistence.repositories.signals import (
    create_signal_calculation_run,
    list_signal_events,
    list_signal_points,
    list_signal_segments,
    mark_signal_run_failed,
    mark_signal_run_succeeded,
    purge_default_signal_history,
    upsert_signal_payload,
)
from strategy_studio.persistence.repositories.signal_read_models import rebuild_signal_read_models_for_series
from strategy_studio.domains.signals.definitions import DEFAULT_SIGNAL_KEYS, SignalDefinition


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
        raise ValueError(f"无法唯一定位信号计算序列：symbol={symbol} interval={interval} provider={provider_key} adjustment={adjustment_kind}")
    return series


def recalculate_default_signals_for_series(
    session: Session,
    *,
    series: MarketDataSeries,
    signal_keys: tuple[str, ...] = DEFAULT_SIGNAL_KEYS,
    signal_parameters_by_key: dict[str, dict[str, object]] | None = None,
    include_short_segments: bool = False,
    affected_start: datetime | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    market_data_frame: pd.DataFrame | None = None,
) -> dict[str, object]:
    """为单个 K 线序列计算并落库默认信号。"""

    normalized_keys = [get_signal_definition(key).key for key in signal_keys]
    normalized_parameters_by_key = {
        signal_key: normalize_signal_parameters(
            signal_key,
            (signal_parameters_by_key or {}).get(signal_key),
        )
        for signal_key in normalized_keys
    }
    active_parameter_hashes = {
        signal_key: parameter_hash(parameters)
        for signal_key, parameters in normalized_parameters_by_key.items()
    }
    deleted_history = purge_default_signal_history(
        session,
        series_id=int(series.id),
        active_parameter_hashes=active_parameter_hashes,
    )
    run = create_signal_calculation_run(
        session,
        series=series,
        signal_keys=normalized_keys,
        parameter_scope={
            "scope": "default",
            "mode": "incremental" if affected_start else "full",
            "include_short_segments": include_short_segments,
            "signal_parameters_by_key": normalized_parameters_by_key,
        },
    )
    frame = normalize_ohlcv_frame_for_calculation(
        market_data_frame if market_data_frame is not None else load_market_data_frame_with_indicators(session, series)
    )
    points_upserted = 0
    events_upserted = 0
    segments_upserted = 0
    try:
        total_signals = len(normalized_keys)
        for index, signal_key in enumerate(normalized_keys, start=1):
            definition = get_signal_definition(signal_key)
            if on_progress is not None:
                on_progress(
                    {
                        "kind": "signal",
                        "key": signal_key,
                        "display_name": definition.display_name,
                        "index": index,
                        "total": total_signals,
                    }
                )
            if series.interval not in definition.supported_intervals:
                continue
            parameters = dict(normalized_parameters_by_key[signal_key])
            payload = calculate_signal_payload(
                signal_key,
                frame,
                parameters=parameters,
                limit=max(int(len(frame)), 1),
                start=affected_start.isoformat(sep=" ") if affected_start else None,
                include_short_segments=include_short_segments,
            )
            point_count, event_count, segment_count = upsert_signal_payload(
                session,
                series=series,
                signal_key=signal_key,
                parameters=parameters,
                payload=payload,
                start=affected_start,
            )
            points_upserted += point_count
            events_upserted += event_count
            segments_upserted += segment_count
        first_bar_time = None if frame.empty else frame["Date"].min().to_pydatetime()
        last_bar_time = None if frame.empty else frame["Date"].max().to_pydatetime()
        mark_signal_run_succeeded(
            run,
            points_upserted=points_upserted,
            events_upserted=events_upserted,
            segments_upserted=segments_upserted,
            first_bar_time=first_bar_time,
            last_bar_time=last_bar_time,
        )
        if inspect(session.get_bind()).has_table("signal_segment_read_models"):
            rebuild_signal_read_models_for_series(
                session,
                series_id=int(series.id),
                source_run_id=int(run.id) if run.id is not None else None,
            )
        return {
            "run_id": run.id,
            "status": run.status,
            "series_id": series.id,
            "signal_count": len(normalized_keys),
            "points_upserted": points_upserted,
            "events_upserted": events_upserted,
            "segments_upserted": segments_upserted,
            "deleted_points": int(deleted_history["deleted_points"]),
            "deleted_events": int(deleted_history["deleted_events"]),
            "deleted_segments": int(deleted_history["deleted_segments"]),
            "deleted_runs": int(deleted_history["deleted_runs"]),
        }
    except Exception as exc:
        mark_signal_run_failed(run, str(exc))
        raise


def fetch_signal_batch(
    *,
    symbol: str,
    interval: str,
    signal_requests: list[dict[str, object]],
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    normalized_symbol = symbol.strip().upper()
    if not signal_requests:
        raise ValueError("批量信号查询至少需要一个 signal。")
    prepared_requests: list[tuple[SignalDefinition, dict[str, object] | None]] = []
    for request in signal_requests:
        signal_key = str(request.get("signal_key") or "").strip().lower()
        if not signal_key:
            raise ValueError("signal_key 不能为空。")
        definition = get_signal_definition(signal_key)
        if interval not in definition.supported_intervals:
            supported = " / ".join(definition.supported_intervals)
            raise ValueError(f"{definition.display_name} 当前只支持 {supported} 周期。")
        parameters = request.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            raise ValueError(f"{signal_key} 的 parameters 必须是对象。")
        prepared_requests.append((definition, parameters))

    with open_session() as session:
        series = _resolve_single_series(
            session,
            symbol=normalized_symbol,
            interval=interval,
            provider_key=provider_key,
            adjustment_kind=adjustment_kind,
        )
        full_frame: pd.DataFrame | None = None
        visible_frame: pd.DataFrame | None = None
        default_fields = sorted({field for definition, parameters in prepared_requests
            for field in _field_names_for_definition(definition, normalize_signal_parameters(definition.key, parameters))})

        def load_full_frame() -> pd.DataFrame:
            nonlocal full_frame
            if full_frame is None:
                full_frame = normalize_ohlcv_frame_for_calculation(load_market_data_frame_with_indicators(session, series))
            return full_frame

        def load_visible_frame() -> pd.DataFrame:
            nonlocal visible_frame
            if full_frame is not None:
                return full_frame
            if visible_frame is None:
                visible_frame = normalize_ohlcv_frame_for_calculation(load_market_data_frame_with_indicators(
                    session, series, start=pd.Timestamp(start).to_pydatetime() if start else None,
                    end=pd.Timestamp(end).to_pydatetime() if end else None, limit=limit, indicator_fields=default_fields,
                ))
            return visible_frame
        signal_payloads: list[dict[str, object]] = []
        for definition, parameters in prepared_requests:
            normalized_parameters = normalize_signal_parameters(definition.key, parameters)
            payload = _load_persisted_signal_payload(
                session,
                series_id=int(series.id),
                definition=definition,
                parameters=normalized_parameters,
                frame_loader=load_visible_frame,
                start=start,
                end=end,
                limit=limit,
            )
            if payload is None:
                payload = calculate_signal_payload(
                    definition.key,
                    load_full_frame(),
                    parameters=normalized_parameters,
                    limit=limit,
                    start=start,
                    end=end,
                )
            signal_payloads.append(payload)

    return {
        "symbol": normalized_symbol,
        "interval": interval,
        "provider": provider_key,
        "adjustment_kind": adjustment_kind,
        "series": signal_payloads,
    }


def _build_signal_payload_from_rows(
    definition: SignalDefinition,
    parameters: dict[str, object],
    frame: pd.DataFrame,
    point_rows: list[object],
    event_rows: list[object],
    segment_rows: list[object] | None = None,
    *,
    limit: int,
    start: str | None,
    end: str | None,
) -> dict[str, object]:
    field_names = _field_names_for_definition(definition, parameters)
    visible = _trim_frame(frame, limit=limit, start=start, end=end)
    latest_row = point_rows[-1]
    latest_values = {field: None for field in field_names}
    if not visible.empty:
        visible_latest = visible.dropna(subset=["Date"]).tail(1)
        if not visible_latest.empty:
            latest_values = {
                field: _jsonable_number(visible_latest.iloc[0][field]) if field in visible_latest.columns else None
                for field in field_names
            }
    latest_state = _state_payload(
        str(getattr(latest_row, "state", "neutral") or "neutral"),  # type: ignore[arg-type]
        latest_row.bar_time.isoformat(sep=" "),
        latest_values,
    )
    if getattr(latest_row, "label", ""):
        latest_state["label"] = latest_row.label

    return {
        "signal_key": definition.key,
        "display_name": definition.display_name,
        "parameters": parameters,
        "latest_state": latest_state,
        "series": [
            {
                "name": _field_label_for_definition(definition, field, parameters),
                "field": field,
                "points": _series_points(visible, field) if field in visible.columns else [],
            }
            for field in field_names
        ],
        "events": [
            {
                "bar_time": row.bar_time.isoformat(sep=" "),
                "event_type": row.event_type,
                "label": row.label,
                "price": _jsonable_number(row.price),
                "values": {},
            }
            for row in event_rows
        ],
        "segments": [_serialize_signal_segment(row) for row in (segment_rows or [])],
        "warnings": [],
    }


def _load_persisted_signal_payload(
    session: Session,
    *,
    series_id: int,
    definition: SignalDefinition,
    parameters: dict[str, object],
    frame_loader: Callable[[], pd.DataFrame],
    start: str | None,
    end: str | None,
    limit: int,
) -> dict[str, object] | None:
    if not _uses_default_signal_parameters(definition.key, parameters):
        return None
    start_dt = pd.Timestamp(start).to_pydatetime() if start else None
    end_dt = pd.Timestamp(end).to_pydatetime() if end else None
    stable_hash = parameter_hash(parameters)
    point_rows = list_signal_points(
        session,
        series_id=series_id,
        signal_key=definition.key,
        parameter_hash_value=stable_hash,
        start=start_dt,
        end=end_dt,
        limit=1,
    )
    if not point_rows:
        return None
    event_rows = list_signal_events(
        session,
        series_id=series_id,
        signal_key=definition.key,
        parameter_hash_value=stable_hash,
        start=start_dt,
        end=end_dt,
        limit=limit,
    )
    segment_rows = list_signal_segments(
        session,
        series_id=series_id,
        signal_key=definition.key,
        parameter_hash_value=stable_hash,
        start=start_dt,
        end=end_dt,
        limit=limit,
    )
    return _build_signal_payload_from_rows(
        definition,
        parameters,
        frame_loader(),
        point_rows,
        event_rows,
        segment_rows,
        limit=limit,
        start=start,
        end=end,
    )


def _serialize_signal_segment(row: object) -> dict[str, object]:
    return {
        "id": int(getattr(row, "id", 0) or 0),
        "start_time": row.start_time.isoformat(sep=" "),
        "end_time": row.end_time.isoformat(sep=" ") if row.end_time else None,
        "signal": int(row.signal),
        "start_price": _jsonable_number(row.start_price),
        "end_price": _jsonable_number(row.end_price),
        "since_ret": _jsonable_number(row.since_ret),
        "max_gain": _jsonable_number(row.max_gain),
        "max_time": row.max_time.isoformat(sep=" ") if row.max_time else None,
        "max_drawdown": _jsonable_number(row.max_drawdown),
        "max_drawdown_time": row.max_drawdown_time.isoformat(sep=" ") if row.max_drawdown_time else None,
        "signal_status": int(row.signal_status),
        "values": {},
    }
