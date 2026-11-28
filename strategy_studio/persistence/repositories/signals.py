from __future__ import annotations

"""行情信号仓储。"""

from datetime import datetime

import pandas as pd
from sqlalchemy import delete, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import (
    MarketDataSeries,
    MarketDataSignalEvent,
    MarketDataSignalPoint,
    MarketDataSignalSegment,
    SignalCalculationRun,
    utc_now,
)
from strategy_studio.persistence.repositories.sequence_guard import rewind_exhausted_integer_sequence
from strategy_studio.domains.indicators.catalog import parameter_hash

_POSTGRES_MAX_BIND_PARAMS = 65535
_BIND_PARAMETER_SAFETY_MARGIN = 500
_UPSERT_BATCH_SIZE = 5000


def _jsonable_number(value: object) -> float | None:
    if pd.isna(value):
        return None
    return float(value)


def _safe_batch_size_for_rows(rows: list[dict[str, object]], batch_size: int = _UPSERT_BATCH_SIZE) -> int:
    if not rows:
        return batch_size
    row_width = max(1, len(rows[0]))
    param_limited_size = max(1, (_POSTGRES_MAX_BIND_PARAMS - _BIND_PARAMETER_SAFETY_MARGIN) // row_width)
    return max(1, min(batch_size, param_limited_size))


def _iter_batches(rows: list[dict[str, object]], batch_size: int | None = None):
    effective_batch_size = _safe_batch_size_for_rows(rows, batch_size or _UPSERT_BATCH_SIZE)
    for start_index in range(0, len(rows), effective_batch_size):
        yield rows[start_index : start_index + effective_batch_size]


def _delete_stale_signal_points(
    session: Session,
    *,
    series_id: int,
    signal_key: str,
    parameter_hash_value: str,
    retained_bar_times: list[datetime],
    start: datetime | None = None,
) -> int:
    """清理本次稀疏结果之外的旧 point 行。"""

    statement = (
        delete(MarketDataSignalPoint)
        .where(MarketDataSignalPoint.series_id == series_id)
        .where(MarketDataSignalPoint.signal_key == signal_key)
        .where(MarketDataSignalPoint.parameter_hash == parameter_hash_value)
    )
    if start is not None:
        statement = statement.where(MarketDataSignalPoint.bar_time >= start)
    if retained_bar_times:
        statement = statement.where(MarketDataSignalPoint.bar_time.not_in(retained_bar_times))
    result = session.execute(statement)
    return max(0, int(result.rowcount or 0))


def create_signal_calculation_run(
    session: Session,
    *,
    series: MarketDataSeries,
    signal_keys: list[str],
    parameter_scope: dict[str, object] | None = None,
) -> SignalCalculationRun:
    rewind_exhausted_integer_sequence(
        session,
        table_name="signal_calculation_runs",
        sequence_name="signal_calculation_runs_id_seq",
    )
    run = SignalCalculationRun(
        series_id=series.id,
        status="running",
        signal_keys_json=list(signal_keys),
        parameter_scope_json=dict(parameter_scope or {}),
        points_upserted=0,
        events_upserted=0,
        segments_upserted=0,
        error_message="",
        started_at=utc_now(),
    )
    session.add(run)
    session.flush()
    return run


def mark_signal_run_succeeded(
    run: SignalCalculationRun,
    *,
    points_upserted: int,
    events_upserted: int,
    segments_upserted: int = 0,
    first_bar_time: datetime | None,
    last_bar_time: datetime | None,
) -> None:
    """显式 core UPDATE 替代 ORM 属性赋值，避开 session.commit() 的批量 autoflush。

    ``Session.object_session`` 在 run 尚未绑到 session（例如 SimpleNamespace 测试替身）
    时会抛 ``UnmappedInstanceError``；这里统一吞掉，按"无 session 可写"语义直接返回，
    避免单元测试 / 跨线程传递时被无关异常打断。生产链路里 run 一定来自
    ``create_signal_calculation_run``，session 一定存在。
    """

    run_id = int(run.id)
    try:
        session = Session.object_session(run)
    except Exception:  # noqa: BLE001 - detached/mocked run 也算"无 session"
        return
    if session is None:
        return
    session.execute(
        text(
            """
            UPDATE signal_calculation_runs
            SET status = 'succeeded',
                points_upserted = :points_upserted,
                events_upserted = :events_upserted,
                segments_upserted = :segments_upserted,
                first_bar_time = :first_bar_time,
                last_bar_time = :last_bar_time,
                completed_at = :completed_at,
                error_message = ''
            WHERE id = :id
            """
        ),
        {
            "id": run_id,
            "points_upserted": int(points_upserted),
            "events_upserted": int(events_upserted),
            "segments_upserted": int(segments_upserted),
            "first_bar_time": first_bar_time,
            "last_bar_time": last_bar_time,
            "completed_at": utc_now(),
        },
    )


def mark_signal_run_failed(run: SignalCalculationRun, error_message: str) -> None:
    run_id = int(run.id)
    try:
        session = Session.object_session(run)
    except Exception:  # noqa: BLE001 - detached/mocked run 也算"无 session"
        return
    if session is None:
        return
    session.execute(
        text(
            """
            UPDATE signal_calculation_runs
            SET status = 'failed', error_message = :error_message, completed_at = :completed_at
            WHERE id = :id
            """
        ),
        {
            "id": run_id,
            "error_message": str(error_message or ""),
            "completed_at": utc_now(),
        },
    )


def purge_default_signal_history(
    session: Session,
    *,
    series_id: int,
    active_parameter_hashes: dict[str, str],
) -> dict[str, int]:
    """删除同一 series 下旧默认参数 hash 的信号结果与历史 run。"""

    normalized_hashes = {
        str(signal_key or "").strip().lower(): str(stable_hash or "").strip()
        for signal_key, stable_hash in dict(active_parameter_hashes or {}).items()
        if str(signal_key or "").strip() and str(stable_hash or "").strip()
    }
    deleted_points = 0
    deleted_events = 0
    deleted_segments = 0
    if normalized_hashes:
        for signal_key, stable_hash in normalized_hashes.items():
            point_result = session.execute(
                delete(MarketDataSignalPoint)
                .where(MarketDataSignalPoint.series_id == series_id)
                .where(MarketDataSignalPoint.signal_key == signal_key)
                .where(MarketDataSignalPoint.parameter_hash != stable_hash)
            )
            event_result = session.execute(
                delete(MarketDataSignalEvent)
                .where(MarketDataSignalEvent.series_id == series_id)
                .where(MarketDataSignalEvent.signal_key == signal_key)
                .where(MarketDataSignalEvent.parameter_hash != stable_hash)
            )
            segment_result = session.execute(
                delete(MarketDataSignalSegment)
                .where(MarketDataSignalSegment.series_id == series_id)
                .where(MarketDataSignalSegment.signal_key == signal_key)
                .where(MarketDataSignalSegment.parameter_hash != stable_hash)
            )
            deleted_points += max(0, int(point_result.rowcount or 0))
            deleted_events += max(0, int(event_result.rowcount or 0))
            deleted_segments += max(0, int(segment_result.rowcount or 0))

    run_result = session.execute(
        delete(SignalCalculationRun)
        .where(SignalCalculationRun.series_id == series_id)
    )
    deleted_runs = max(0, int(run_result.rowcount or 0))
    return {
        "deleted_points": deleted_points,
        "deleted_events": deleted_events,
        "deleted_segments": deleted_segments,
        "deleted_runs": deleted_runs,
    }


def upsert_signal_payload(
    session: Session,
    *,
    series: MarketDataSeries,
    signal_key: str,
    parameters: dict[str, object],
    payload: dict[str, object],
    start: datetime | None = None,
) -> tuple[int, int, int]:
    """把单个信号的线、状态和事件写入派生事实表。"""

    stable_parameter_hash = parameter_hash(parameters)
    now = utc_now()
    line_values_by_time: dict[str, dict[str, float | None]] = {}
    for line in payload.get("series") or []:
        if not isinstance(line, dict):
            continue
        field = str(line.get("field") or "").strip()
        if not field:
            continue
        for point in line.get("points") or []:
            if not isinstance(point, dict):
                continue
            bar_time = str(point.get("bar_time") or "").strip()
            if not bar_time:
                continue
            line_values_by_time.setdefault(bar_time, {})[field] = _jsonable_number(point.get("value"))

    latest_state = payload.get("latest_state") if isinstance(payload.get("latest_state"), dict) else {}
    state_by_time: dict[str, tuple[str, str]] = {}
    latest_bar_time = str(latest_state.get("bar_time") or "").strip()
    if latest_bar_time:
        state_by_time[latest_bar_time] = (
            str(latest_state.get("state") or "neutral"),
            str(latest_state.get("label") or ""),
        )

    point_rows: list[dict[str, object]] = []
    sorted_times = sorted(line_values_by_time.keys())
    prev_state: str | None = None
    last_bar_time_raw = sorted_times[-1] if sorted_times else None
    for raw_bar_time in sorted_times:
        bar_time = pd.Timestamp(raw_bar_time).to_pydatetime()
        if start is not None and bar_time < start:
            continue
        values = line_values_by_time.get(raw_bar_time, {})
        state, label = state_by_time.get(raw_bar_time, ("neutral", ""))
        is_latest = raw_bar_time == last_bar_time_raw
        if not is_latest and state == "neutral":
            continue
        if not is_latest and state == prev_state:
            continue
        prev_state = state
        point_rows.append(
            {
                "series_id": series.id,
                "signal_key": signal_key,
                "parameter_hash": stable_parameter_hash,
                "bar_time": bar_time,
                "state": state,
                "label": label,
                "calculated_at": now,
            }
        )

    event_rows: list[dict[str, object]] = []
    raw_event_bar_times: list[str] = []
    event_filtered: list[dict[str, object]] = []
    for event in payload.get("events") or []:
        if not isinstance(event, dict):
            continue
        raw_bar_time = str(event.get("bar_time") or "").strip()
        if not raw_bar_time:
            continue
        event_filtered.append(event)
        raw_event_bar_times.append(raw_bar_time)
    if event_filtered:
        # ``format='mixed'`` 同时支持 ISO8601 和 ``YYYY-MM-DD HH:MM:SS`` 两种时间串，
        # 在保持批处理性能的同时容忍同一 series 内历史分段时间戳格式不一致。
        parsed_event_bar_times = (
            pd.to_datetime(raw_event_bar_times, format="mixed").to_pydatetime()
        )
        for event, bar_time in zip(event_filtered, parsed_event_bar_times, strict=False):
            if start is not None and bar_time < start:
                continue
            event_rows.append(
                {
                    "series_id": series.id,
                    "signal_key": signal_key,
                    "parameter_hash": stable_parameter_hash,
                    "bar_time": bar_time,
                    "event_type": str(event.get("event_type") or ""),
                    "label": str(event.get("label") or ""),
                    "price": _jsonable_number(event.get("price")),
                    "calculated_at": now,
                }
            )

    segment_rows: list[dict[str, object]] = []
    raw_segment_start_times: list[str] = []
    raw_segment_end_times: list[str] = []
    raw_segment_max_times: list[str] = []
    raw_segment_max_drawdown_times: list[str] = []
    valid_segments: list[dict[str, object]] = []
    for segment in payload.get("segments") or []:
        if not isinstance(segment, dict):
            continue
        raw_start_time = str(segment.get("start_time") or "").strip()
        if not raw_start_time:
            continue
        valid_segments.append(segment)
        raw_segment_start_times.append(raw_start_time)
        raw_segment_end_times.append(str(segment.get("end_time") or "").strip())
        raw_segment_max_times.append(str(segment.get("max_time") or "").strip())
        raw_segment_max_drawdown_times.append(str(segment.get("max_drawdown_time") or "").strip())
    if valid_segments:
        parsed_start = pd.to_datetime(raw_segment_start_times, format="mixed").to_pydatetime()
        end_present = [bool(t) for t in raw_segment_end_times]
        if any(end_present):
            parsed_end = pd.to_datetime(
                [t if t else raw_segment_start_times[i] for i, t in enumerate(raw_segment_end_times)],
                format="mixed",
            ).to_pydatetime()
        else:
            parsed_end = [None] * len(valid_segments)
        max_idx = [i for i, t in enumerate(raw_segment_max_times) if t]
        max_dt = (
            pd.to_datetime([raw_segment_max_times[i] for i in max_idx], format="mixed").to_pydatetime()
            if max_idx
            else []
        )
        mdd_idx = [i for i, t in enumerate(raw_segment_max_drawdown_times) if t]
        mdd_dt = (
            pd.to_datetime([raw_segment_max_drawdown_times[i] for i in mdd_idx], format="mixed").to_pydatetime()
            if mdd_idx
            else []
        )
        max_lookup = dict(zip(max_idx, max_dt, strict=False))
        mdd_lookup = dict(zip(mdd_idx, mdd_dt, strict=False))
        for i, segment in enumerate(valid_segments):
            start_time = parsed_start[i]
            end_time = parsed_end[i] if end_present[i] else None
            if start is not None and start_time < start and end_time is not None and end_time < start:
                continue
            segment_rows.append(
                {
                    "series_id": series.id,
                    "signal_key": signal_key,
                    "parameter_hash": stable_parameter_hash,
                    "start_time": start_time,
                    "end_time": end_time,
                    "signal": int(segment.get("signal") or 0),
                    "start_price": _jsonable_number(segment.get("start_price")),
                    "end_price": _jsonable_number(segment.get("end_price")),
                    "since_ret": _jsonable_number(segment.get("since_ret")),
                    "max_gain": _jsonable_number(segment.get("max_gain")),
                    "max_time": max_lookup.get(i),
                    "max_drawdown": _jsonable_number(segment.get("max_drawdown")),
                    "max_drawdown_time": mdd_lookup.get(i),
                    "signal_status": int(segment.get("signal_status") or 0),
                    "calculated_at": now,
                }
            )

    # signal points 是稀疏状态点：保留本次结果，清掉旧全量逐 bar 行或过期状态点。
    # 由下面 points_upserted 分支一次性 DELETE 同 series+signal+hash 行后 INSERT 新点，
    # 不再依赖大 NOT IN 列表，参见 _delete_stale_signal_points 的替代实现。

    point_delete = (
        delete(MarketDataSignalPoint)
        .where(MarketDataSignalPoint.series_id == int(series.id))
        .where(MarketDataSignalPoint.signal_key == signal_key)
        .where(MarketDataSignalPoint.parameter_hash == stable_parameter_hash)
    )
    # 状态点仅存 latest_state；增量后缀也包含最新一根。必须替换旧最新点，
    # 否则追加 K 线时旧点位于 start 之前，会逐日积累并偏离全量结果。
    session.execute(point_delete)

    event_delete = (
        delete(MarketDataSignalEvent)
        .where(MarketDataSignalEvent.series_id == int(series.id))
        .where(MarketDataSignalEvent.signal_key == signal_key)
        .where(MarketDataSignalEvent.parameter_hash == stable_parameter_hash)
    )
    if start is not None:
        event_delete = event_delete.where(MarketDataSignalEvent.bar_time >= start)
    session.execute(event_delete)

    segment_delete = (
        delete(MarketDataSignalSegment)
        .where(MarketDataSignalSegment.series_id == int(series.id))
        .where(MarketDataSignalSegment.signal_key == signal_key)
        .where(MarketDataSignalSegment.parameter_hash == stable_parameter_hash)
    )
    if start is not None:
        segment_delete = segment_delete.where(
            or_(
                MarketDataSignalSegment.start_time >= start,
                MarketDataSignalSegment.end_time.is_(None),
                MarketDataSignalSegment.end_time >= start,
            )
        )
    # 保留仍存在的闭环段 ID，让后续 upsert 更新原行；DELETE 再 INSERT 会
    # 级联清空 Signals 读模型，即使输入未变也无法安全复用读模型。
    if segment_rows:
        segment_delete = segment_delete.where(
            MarketDataSignalSegment.start_time.not_in([row["start_time"] for row in segment_rows])
        )
    session.execute(segment_delete)

    points_upserted = 0
    if point_rows:
        rewind_exhausted_integer_sequence(
            session,
            table_name="market_data_signal_points",
            sequence_name="market_data_signal_points_id_seq",
        )
        for batch in _iter_batches(point_rows):
            # PostgreSQL 单条语句最多接受 65535 个参数；长历史序列必须分块写入。
            session.execute(insert(MarketDataSignalPoint).values(batch))
            points_upserted += len(batch)

    events_upserted = 0
    if event_rows:
        rewind_exhausted_integer_sequence(
            session,
            table_name="market_data_signal_events",
            sequence_name="market_data_signal_events_id_seq",
        )
        for batch in _iter_batches(event_rows):
            statement = insert(MarketDataSignalEvent).values(batch)
            result = session.execute(
                statement.on_conflict_do_update(
                    constraint="uq_market_data_signal_events_scope_time",
                    set_={
                        "label": statement.excluded.label,
                        "price": statement.excluded.price,
                        "calculated_at": statement.excluded.calculated_at,
                    },
                    where=or_(
                        MarketDataSignalEvent.label.is_distinct_from(statement.excluded.label),
                        MarketDataSignalEvent.price.is_distinct_from(statement.excluded.price),
                    ),
                )
            )
            affected_rows = int(result.rowcount if result.rowcount is not None else -1)
            events_upserted += affected_rows if affected_rows >= 0 else len(batch)

    segments_upserted = 0
    if segment_rows:
        rewind_exhausted_integer_sequence(
            session,
            table_name="market_data_signal_segments",
            sequence_name="market_data_signal_segments_id_seq",
        )
        for batch in _iter_batches(segment_rows):
            statement = insert(MarketDataSignalSegment).values(batch)
            result = session.execute(
                statement.on_conflict_do_update(
                    constraint="uq_market_data_signal_segments_scope_start",
                    set_={
                        "end_time": statement.excluded.end_time,
                        "signal": statement.excluded.signal,
                        "start_price": statement.excluded.start_price,
                        "end_price": statement.excluded.end_price,
                        "since_ret": statement.excluded.since_ret,
                        "max_gain": statement.excluded.max_gain,
                        "max_time": statement.excluded.max_time,
                        "max_drawdown": statement.excluded.max_drawdown,
                        "max_drawdown_time": statement.excluded.max_drawdown_time,
                        "signal_status": statement.excluded.signal_status,
                        "calculated_at": statement.excluded.calculated_at,
                    },
                    where=or_(
                        MarketDataSignalSegment.end_time.is_distinct_from(statement.excluded.end_time),
                        MarketDataSignalSegment.signal.is_distinct_from(statement.excluded.signal),
                        MarketDataSignalSegment.start_price.is_distinct_from(statement.excluded.start_price),
                        MarketDataSignalSegment.end_price.is_distinct_from(statement.excluded.end_price),
                        MarketDataSignalSegment.since_ret.is_distinct_from(statement.excluded.since_ret),
                        MarketDataSignalSegment.max_gain.is_distinct_from(statement.excluded.max_gain),
                        MarketDataSignalSegment.max_time.is_distinct_from(statement.excluded.max_time),
                        MarketDataSignalSegment.max_drawdown.is_distinct_from(statement.excluded.max_drawdown),
                        MarketDataSignalSegment.max_drawdown_time.is_distinct_from(statement.excluded.max_drawdown_time),
                        MarketDataSignalSegment.signal_status.is_distinct_from(statement.excluded.signal_status),
                    ),
                )
            )
            affected_rows = int(result.rowcount if result.rowcount is not None else -1)
            segments_upserted += affected_rows if affected_rows >= 0 else len(batch)

    return points_upserted, events_upserted, segments_upserted


def list_signal_points(
    session: Session,
    *,
    series_id: int,
    signal_key: str,
    parameter_hash_value: str,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 2000,
) -> list[MarketDataSignalPoint]:
    statement = (
        select(MarketDataSignalPoint)
        .where(MarketDataSignalPoint.series_id == series_id)
        .where(MarketDataSignalPoint.signal_key == signal_key)
        .where(MarketDataSignalPoint.parameter_hash == parameter_hash_value)
        .order_by(MarketDataSignalPoint.bar_time.desc())
        .limit(limit)
    )
    if start is not None:
        statement = statement.where(MarketDataSignalPoint.bar_time >= start)
    if end is not None:
        statement = statement.where(MarketDataSignalPoint.bar_time <= end)
    return list(reversed(session.scalars(statement).all()))


def list_signal_events(
    session: Session,
    *,
    series_id: int,
    signal_key: str,
    parameter_hash_value: str,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 2000,
) -> list[MarketDataSignalEvent]:
    statement = (
        select(MarketDataSignalEvent)
        .where(MarketDataSignalEvent.series_id == series_id)
        .where(MarketDataSignalEvent.signal_key == signal_key)
        .where(MarketDataSignalEvent.parameter_hash == parameter_hash_value)
        .order_by(MarketDataSignalEvent.bar_time.desc())
        .limit(limit)
    )
    if start is not None:
        statement = statement.where(MarketDataSignalEvent.bar_time >= start)
    if end is not None:
        statement = statement.where(MarketDataSignalEvent.bar_time <= end)
    return list(reversed(session.scalars(statement).all()))


def list_signal_segments(
    session: Session,
    *,
    series_id: int,
    signal_key: str,
    parameter_hash_value: str,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 2000,
) -> list[MarketDataSignalSegment]:
    statement = (
        select(MarketDataSignalSegment)
        .where(MarketDataSignalSegment.series_id == series_id)
        .where(MarketDataSignalSegment.signal_key == signal_key)
        .where(MarketDataSignalSegment.parameter_hash == parameter_hash_value)
        .order_by(MarketDataSignalSegment.start_time.desc())
        .limit(limit)
    )
    if start is not None:
        statement = statement.where(
            or_(
                MarketDataSignalSegment.start_time >= start,
                MarketDataSignalSegment.end_time.is_(None),
                MarketDataSignalSegment.end_time >= start,
            )
        )
    if end is not None:
        statement = statement.where(MarketDataSignalSegment.start_time <= end)
    return list(reversed(session.scalars(statement).all()))
