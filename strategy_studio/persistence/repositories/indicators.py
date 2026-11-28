from __future__ import annotations

"""技术指标仓储。"""

import csv
import time
from datetime import datetime
from io import StringIO as _StringIO

import pandas as pd
from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import IndicatorCalculationRun, MarketDataBar, MarketDataIndicator, MarketDataSeries, utc_now
from strategy_studio.persistence.repositories.sequence_guard import rewind_exhausted_integer_sequence
from strategy_studio.persistence.repositories.job_leases import guard_task_lease

_POSTGRES_MAX_BIND_PARAMS = 65535
_BIND_PARAMETER_SAFETY_MARGIN = 500
# 默认 batch size。`_safe_batch_size_for_rows` 会按行宽重新计算到 (MAX_BIND - SAFETY) / row_width，
# 单 series 10 列时上限约 6500 行。这里把默认值从 5000 提到 6500，让 2560-bar 这种常见 size
# 整 series 一次性写完，避免被切成多段。
_UPSERT_BATCH_SIZE = 6500

INDICATOR_DEFAULT_FIELD_COLUMNS: dict[str, dict[str, str]] = {
    "wma": {"wma": "wma20"},
    "macd": {"dif": "macd_dif", "dea": "macd_dea", "hist": "macd_hist"},
    "adx": {"adx": "adx14", "plus_di": "plus_di14", "minus_di": "minus_di14"},
    "rsi": {"rsi": "rsi14"},
    "stochastic": {"k": "stochastic_k", "d": "stochastic_d", "j": "stochastic_j"},
    "cci": {"cci": "cci20"},
    "roc": {"roc": "roc12"},
    "williams_r": {"williams_r": "williams_r14"},
    "bollinger": {
        "middle": "boll_middle20_2",
        "upper": "boll_upper20_2",
        "lower": "boll_lower20_2",
        "bandwidth": "boll_bandwidth20_2",
    },
    "atr": {"atr": "atr14"},
    "natr": {"natr": "natr14"},
    "donchian": {"upper": "donchian_upper20", "lower": "donchian_lower20", "middle": "donchian_middle20"},
    "keltner": {"middle": "keltner_middle20_10_2", "upper": "keltner_upper20_10_2", "lower": "keltner_lower20_10_2"},
    "obv": {"obv": "obv"},
    "mfi": {"mfi": "mfi14"},
    "vwap": {"vwap": "vwap"},
    "volume_ma": {"volume_ma": "volume_ma20"},
    "volume_spike": {"volume_ratio": "volume_ratio20"},
    "rolling_return": {"return_pct": "rolling_return20"},
    "rolling_volatility": {"volatility_pct": "rolling_volatility20"},
    "rolling_max_drawdown": {"max_drawdown_pct": "rolling_max_drawdown60"},
}

INDICATOR_VARIANT_FIELD_COLUMNS: dict[str, dict[int, dict[str, str]]] = {
    "sma": {
        6: {"sma": "sma6"},
        13: {"sma": "sma13"},
        20: {"sma": "sma20"},
    },
    "ema": {
        20: {"ema": "ema20"},
        100: {"ema": "ema100"},
    },
}

INDICATOR_STORAGE_COLUMN_NAMES: tuple[str, ...] = tuple(
    column.name
    for column in MarketDataIndicator.__table__.columns
    if column.name not in {"id", "series_id", "bar_time", "calculated_at"}
)


def resolve_indicator_field_columns(
    indicator_key: str,
    parameters: dict[str, object] | None = None,
) -> dict[str, str]:
    normalized_key = indicator_key.strip().lower()
    normalized_parameters = dict(parameters or {})
    if normalized_key == "sma":
        window = int(normalized_parameters.get("window", 20))
        try:
            return INDICATOR_VARIANT_FIELD_COLUMNS["sma"][window]
        except KeyError as exc:
            raise ValueError(f"指标宽表暂不支持 SMA{window} 列。") from exc
    if normalized_key == "ema":
        span = int(normalized_parameters.get("span", 20))
        try:
            return INDICATOR_VARIANT_FIELD_COLUMNS["ema"][span]
        except KeyError as exc:
            raise ValueError(f"指标宽表暂不支持 EMA{span} 列。") from exc
    field_columns = INDICATOR_DEFAULT_FIELD_COLUMNS.get(normalized_key)
    if field_columns is None:
        raise ValueError(f"不支持的指标列映射：{indicator_key}")
    return field_columns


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


def _collect_indicator_rows(
    *,
    series: MarketDataSeries,
    indicator_payloads: list[dict[str, object]],
    start: datetime | None = None,
) -> tuple[list[dict[str, object]], set[str]]:
    rows_by_time: dict[datetime, dict[str, object]] = {}
    updated_column_names: set[str] = set()
    now = utc_now()
    for payload in indicator_payloads:
        values = payload.get("values")
        if not isinstance(values, pd.DataFrame) or values.empty:
            continue
        field_columns = resolve_indicator_field_columns(
            str(payload.get("indicator_key") or ""),
            dict(payload.get("parameters") or {}),
        )
        normalized_values = values.copy()
        normalized_values.index = pd.to_datetime(normalized_values.index).tz_localize(None)
        columns = list(normalized_values.columns)
        for item in normalized_values.itertuples(index=True, name="IndicatorRow"):
            bar_time = item.Index
            current_time = bar_time.to_pydatetime() if hasattr(bar_time, "to_pydatetime") else bar_time
            if start is not None and current_time < start:
                continue
            value_payload = {
                field_columns[column]: _jsonable_number(value)
                for column, value in zip(columns, item[1:], strict=False)
                if column in field_columns
            }
            # warmup 阶段全为空值的行没有展示和回测意义，跳过可显著减少派生表体量。
            if not value_payload or all(value is None for value in value_payload.values()):
                continue
            row = rows_by_time.setdefault(
                current_time,
                {
                    "series_id": series.id,
                    "bar_time": current_time,
                    "calculated_at": now,
                },
            )
            row.update(value_payload)
            updated_column_names.update(value_payload.keys())
    rows = [rows_by_time[bar_time] for bar_time in sorted(rows_by_time)]
    return rows, updated_column_names


def create_indicator_calculation_run(
    session: Session,
    *,
    series: MarketDataSeries,
    indicator_keys: list[str],
    parameter_scope: dict[str, object] | None = None,
) -> IndicatorCalculationRun:
    rewind_exhausted_integer_sequence(
        session,
        table_name="indicator_calculation_runs",
        sequence_name="indicator_calculation_runs_id_seq",
    )
    run = IndicatorCalculationRun(
        series_id=series.id,
        status="running",
        indicator_keys_json=list(indicator_keys),
        parameter_scope_json=dict(parameter_scope or {}),
        rows_upserted=0,
        error_message="",
        started_at=utc_now(),
    )
    session.add(run)
    session.flush()
    return run


def mark_indicator_run_succeeded(
    run: IndicatorCalculationRun,
    *,
    rows_upserted: int,
    first_bar_time: datetime | None,
    last_bar_time: datetime | None,
) -> None:
    # 用显式 core UPDATE 替代 ORM 属性赋值：避免 run 进入 session.dirty 集合，
    # 让 session.commit() 不再需要批量 autoflush N 个 run 行的 UPDATE，
    # 同时省掉 _get_orm_crud_kv_pairs / _emit_update_statements 反射开销。
    # detached run（SimpleNamespace 测试替身等）直接按"无 session 可写"语义返回。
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
            UPDATE indicator_calculation_runs
            SET status = 'succeeded',
                rows_upserted = :rows_upserted,
                first_bar_time = :first_bar_time,
                last_bar_time = :last_bar_time,
                completed_at = :completed_at,
                error_message = ''
            WHERE id = :id
            """
        ),
        {
            "id": run_id,
            "rows_upserted": int(rows_upserted),
            "first_bar_time": first_bar_time,
            "last_bar_time": last_bar_time,
            "completed_at": utc_now(),
        },
    )


def mark_indicator_run_failed(run: IndicatorCalculationRun, error_message: str) -> None:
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
            UPDATE indicator_calculation_runs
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


def load_market_data_frame_for_indicators(
    session: Session,
    series: MarketDataSeries,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
) -> pd.DataFrame:
    """读取单个行情序列，返回指标计算需要的 OHLCV。"""

    statement = (
        select(
            MarketDataBar.bar_time,
            MarketDataBar.open,
            MarketDataBar.high,
            MarketDataBar.low,
            MarketDataBar.close,
            MarketDataBar.adj_close,
            MarketDataBar.volume,
        )
        .where(MarketDataBar.series_id == series.id)
        .order_by(MarketDataBar.bar_time)
    )
    if start is not None:
        statement = statement.where(MarketDataBar.bar_time >= start)
    if end is not None:
        statement = statement.where(MarketDataBar.bar_time <= end)
    rows = session.execute(statement).all()
    return pd.DataFrame(
        [
            {
                "Date": row.bar_time,
                "Open": row.open,
                "High": row.high,
                "Low": row.low,
                "Close": row.close,
                "AdjClose": row.adj_close if row.adj_close is not None else row.close,
                "Volume": row.volume,
            }
            for row in rows
        ]
    )


def load_market_data_frame_with_indicators(
    session: Session,
    series: MarketDataSeries,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int | None = None,
    indicator_fields: list[str] | None = None,
) -> pd.DataFrame:
    """读取单个行情序列及已落库指标列，供信号层直接复用。"""

    column_names = [name for name in INDICATOR_STORAGE_COLUMN_NAMES if indicator_fields is None or name in indicator_fields]
    indicator_columns = [getattr(MarketDataIndicator, column_name) for column_name in column_names]
    statement = (
        select(
            MarketDataBar.bar_time,
            MarketDataBar.open,
            MarketDataBar.high,
            MarketDataBar.low,
            MarketDataBar.close,
            MarketDataBar.adj_close,
            MarketDataBar.volume,
            *indicator_columns,
        )
        .select_from(MarketDataBar)
        .outerjoin(
            MarketDataIndicator,
            and_(
                MarketDataIndicator.series_id == MarketDataBar.series_id,
                MarketDataIndicator.bar_time == MarketDataBar.bar_time,
            ),
        )
        .where(MarketDataBar.series_id == series.id)
        .order_by(MarketDataBar.bar_time.desc() if limit is not None else MarketDataBar.bar_time)
    )
    if start is not None:
        statement = statement.where(MarketDataBar.bar_time >= start)
    if end is not None:
        statement = statement.where(MarketDataBar.bar_time <= end)
    if limit is not None:
        statement = statement.limit(limit)
    rows = session.execute(statement).all()
    if limit is not None:
        rows.reverse()
    return pd.DataFrame(
        [
            {
                "Date": row.bar_time,
                "Open": row.open,
                "High": row.high,
                "Low": row.low,
                "Close": row.close,
                "AdjClose": row.adj_close if row.adj_close is not None else row.close,
                "Volume": row.volume,
                **{column_name: getattr(row, column_name) for column_name in column_names},
            }
            for row in rows
        ]
    )


def upsert_indicator_frame(
    session: Session,
    *,
    series: MarketDataSeries,
    indicator_key: str,
    parameters: dict[str, object],
    values: pd.DataFrame,
    formula_version: str = "v1",
    start: datetime | None = None,
) -> int:
    """把一个默认指标的一组时间序列写入指标宽表。"""

    if values.empty:
        return 0
    rows, updated_column_names = _collect_indicator_rows(
        series=series,
        indicator_payloads=[
            {
                "indicator_key": indicator_key,
                "parameters": dict(parameters),
                "values": values,
                "formula_version": formula_version,
            }
        ],
        start=start,
    )
    if not rows or not updated_column_names:
        return 0

    return _upsert_indicator_rows(
        session,
        rows=rows,
        updated_column_names=updated_column_names,
    )


def upsert_indicator_payloads(
    session: Session,
    *,
    series: MarketDataSeries,
    indicator_payloads: list[dict[str, object]],
    start: datetime | None = None,
) -> int:
    """把同一 series 的多个指标变体合并成一次宽表 upsert。"""

    rows, updated_column_names = _collect_indicator_rows(
        series=series,
        indicator_payloads=indicator_payloads,
        start=start,
    )
    if not rows or not updated_column_names:
        return 0
    return _upsert_indicator_rows(
        session,
        rows=rows,
        updated_column_names=updated_column_names,
    )


def _upsert_indicator_rows(
    session: Session,
    *,
    rows: list[dict[str, object]],
    updated_column_names: set[str],
) -> int:
    if not rows or not updated_column_names:
        return 0

    guard_task_lease(session)

    rewind_exhausted_integer_sequence(
        session,
        table_name="market_data_indicators",
        sequence_name="market_data_indicators_id_seq",
    )
    # 试图走 COPY 路径：临时表 + COPY 灌数据 + INSERT ... ON CONFLICT。
    # 如果 session 不暴露原生 psycopg 连接（例如测试用的 FakeSession），则回退
    # 到 SQLAlchemy core INSERT VALUES 路径。
    raw_conn = None
    try:
        raw_conn = session.connection().connection
    except Exception:  # noqa: BLE001 - 测试 fake session 没有 .connection
        raw_conn = None
    if raw_conn is not None:
        return _upsert_indicator_rows_via_copy(
            raw_conn,
            rows=rows,
            updated_column_names=updated_column_names,
        )
    return _upsert_indicator_rows_via_insert(
        session,
        rows=rows,
        updated_column_names=updated_column_names,
    )


def _upsert_indicator_rows_via_insert(
    session: Session,
    *,
    rows: list[dict[str, object]],
    updated_column_names: set[str],
) -> int:
    rows_upserted = 0
    for batch in _iter_batches(rows):
        statement = insert(MarketDataIndicator).values(batch)
        updated_columns = {
            column_name: getattr(statement.excluded, column_name)
            for column_name in updated_column_names
            if column_name in batch[0]
        }
        updated_columns["calculated_at"] = statement.excluded.calculated_at
        # 全量校验重算会再次产出同一组数值。若无实际差异，不更新行也不推进
        # calculated_at，避免 PostgreSQL 生成大量无意义的行版本、WAL 与索引写入。
        # 新行仍照常插入；已有行只有任一指标列变化时才覆盖并更新时间戳。
        changed_conditions = [
            getattr(MarketDataIndicator, column_name).is_distinct_from(
                getattr(statement.excluded, column_name)
            )
            for column_name in updated_columns
            if column_name != "calculated_at"
        ]
        result = session.execute(
            statement.on_conflict_do_update(
                constraint="uq_market_data_indicators_series_time",
                set_=updated_columns,
                where=or_(*changed_conditions),
            )
        )
        affected_rows = int(result.rowcount if result.rowcount is not None else -1)
        rows_upserted += affected_rows if affected_rows >= 0 else len(batch)
    return rows_upserted


def _upsert_indicator_rows_via_copy(
    conn,
    *,
    rows: list[dict[str, object]],
    updated_column_names: set[str],
) -> int:
    """走 PG COPY 灌到 TEMP 表再 INSERT ON CONFLICT，避免大批 INSERT VALUES 的 bind 编译。"""

    bind_columns = sorted(updated_column_names | {"series_id", "bar_time", "calculated_at"})
    rows_upserted = 0
    csv_buffer = _StringIO()
    csv_writer = csv.writer(csv_buffer, lineterminator="\n")
    for batch in _iter_batches(rows):
        csv_buffer.seek(0)
        csv_buffer.truncate(0)
        for row in batch:
            csv_writer.writerow([_copy_value(row.get(column)) for column in bind_columns])
        csv_buffer.seek(0)
        temp_table = f"market_data_indicators_tmp_{int(time.time_ns())}"
        try:
            column_ddl = ", ".join(f"{col} {_copy_column_type(col)}" for col in bind_columns)
            with conn.cursor() as cur:
                cur.execute(f"CREATE TEMP TABLE {temp_table} ({column_ddl}) ON COMMIT DROP")
                with cur.copy(
                    f"COPY {temp_table} ({', '.join(bind_columns)}) FROM STDIN WITH (FORMAT csv)"
                ) as copy:
                    copy.write(csv_buffer.getvalue())
                set_clauses = ", ".join(
                    f"{col} = EXCLUDED.{col}"
                    for col in bind_columns
                    if col not in {"series_id", "bar_time"}
                )
                changed_predicate = " OR ".join(
                    f"market_data_indicators.{col} IS DISTINCT FROM EXCLUDED.{col}"
                    for col in bind_columns
                    if col not in {"series_id", "bar_time", "calculated_at"}
                )
                cur.execute(
                    f"INSERT INTO market_data_indicators ({', '.join(bind_columns)}) "
                    f"SELECT {', '.join(bind_columns)} FROM {temp_table} "
                    f"ON CONFLICT ON CONSTRAINT uq_market_data_indicators_series_time "
                    f"DO UPDATE SET {set_clauses} "
                    f"WHERE {changed_predicate}"
                )
                rows_upserted += max(0, int(cur.rowcount or 0))
        finally:
            try:
                with conn.cursor() as cur:
                    cur.execute(f"DROP TABLE IF EXISTS {temp_table}")
            except Exception:  # noqa: BLE001 - 清理路径不抛
                pass
    return rows_upserted


_COPY_COLUMN_TYPES: dict[str, str] = {
    "series_id": "INTEGER",
    "bar_time": "TIMESTAMP",
    "calculated_at": "TIMESTAMP",
    "sma6": "DOUBLE PRECISION",
    "sma13": "DOUBLE PRECISION",
    "sma20": "DOUBLE PRECISION",
    "ema20": "DOUBLE PRECISION",
    "ema100": "DOUBLE PRECISION",
    "wma20": "DOUBLE PRECISION",
    "macd_dif": "DOUBLE PRECISION",
    "macd_dea": "DOUBLE PRECISION",
    "macd_hist": "DOUBLE PRECISION",
    "adx14": "DOUBLE PRECISION",
    "plus_di14": "DOUBLE PRECISION",
    "minus_di14": "DOUBLE PRECISION",
    "rsi14": "DOUBLE PRECISION",
    "stochastic_k": "DOUBLE PRECISION",
    "stochastic_d": "DOUBLE PRECISION",
    "stochastic_j": "DOUBLE PRECISION",
    "cci20": "DOUBLE PRECISION",
    "roc12": "DOUBLE PRECISION",
    "williams_r14": "DOUBLE PRECISION",
    "boll_middle20_2": "DOUBLE PRECISION",
    "boll_upper20_2": "DOUBLE PRECISION",
    "boll_lower20_2": "DOUBLE PRECISION",
    "boll_bandwidth20_2": "DOUBLE PRECISION",
    "atr14": "DOUBLE PRECISION",
    "natr14": "DOUBLE PRECISION",
    "donchian_upper20": "DOUBLE PRECISION",
    "donchian_lower20": "DOUBLE PRECISION",
    "donchian_middle20": "DOUBLE PRECISION",
    "keltner_middle20_10_2": "DOUBLE PRECISION",
    "keltner_upper20_10_2": "DOUBLE PRECISION",
    "keltner_lower20_10_2": "DOUBLE PRECISION",
    "obv": "DOUBLE PRECISION",
    "mfi14": "DOUBLE PRECISION",
    "vwap": "DOUBLE PRECISION",
    "volume_ma20": "DOUBLE PRECISION",
    "volume_ratio20": "DOUBLE PRECISION",
    "rolling_return20": "DOUBLE PRECISION",
    "rolling_volatility20": "DOUBLE PRECISION",
    "rolling_max_drawdown60": "DOUBLE PRECISION",
}


def _copy_column_type(column_name: str) -> str:
    return _COPY_COLUMN_TYPES.get(column_name, "DOUBLE PRECISION")


def _copy_value(value: object) -> str:
    if value is None:
        # PG COPY CSV 模式下 NULL 用空字符串表示（不带引号）；TEXT 模式才用 \N。
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S.%f")
    return str(value)


def list_indicator_points(
    session: Session,
    *,
    series_id: int,
    indicator_key: str,
    parameters: dict[str, object] | None = None,
    parameter_hash_value: str,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = 2000,
) -> list[dict[str, object]]:
    field_columns = resolve_indicator_field_columns(indicator_key, parameters)
    value_conditions = [
        getattr(MarketDataIndicator, column_name).is_not(None)
        for column_name in field_columns.values()
    ]
    statement = (
        select(MarketDataIndicator)
        .where(MarketDataIndicator.series_id == series_id)
        .where(or_(*value_conditions))
        .order_by(MarketDataIndicator.bar_time.desc())
        .limit(limit)
    )
    if start is not None:
        statement = statement.where(MarketDataIndicator.bar_time >= start)
    if end is not None:
        statement = statement.where(MarketDataIndicator.bar_time <= end)
    rows = reversed(session.scalars(statement).all())
    return [
        {
            "series_id": row.series_id,
            "indicator_key": indicator_key,
            "parameter_hash": parameter_hash_value,
            "parameters": {},
            "bar_time": row.bar_time.isoformat(sep=" "),
            "values": {
                field: _jsonable_number(getattr(row, column_name))
                for field, column_name in field_columns.items()
            },
        }
        for row in rows
    ]


def summarize_indicator_coverage(
    session: Session,
    *,
    series_id: int,
    indicator_key: str,
    parameters: dict[str, object] | None = None,
    parameter_hash_value: str,
) -> dict[str, object]:
    """统计单个指标在某条 K 线序列上的覆盖情况。"""

    field_columns = resolve_indicator_field_columns(indicator_key, parameters)
    value_conditions = [
        getattr(MarketDataIndicator, column_name).is_not(None)
        for column_name in field_columns.values()
    ]
    row = session.execute(
        select(
            func.count(MarketDataIndicator.id).label("point_count"),
            func.min(MarketDataIndicator.bar_time).label("first_bar_time"),
            func.max(MarketDataIndicator.bar_time).label("last_bar_time"),
            func.max(MarketDataIndicator.calculated_at).label("last_calculated_at"),
        )
        .where(MarketDataIndicator.series_id == series_id)
        .where(or_(*value_conditions))
    ).one()
    return {
        "indicator_key": indicator_key,
        "parameter_hash": parameter_hash_value,
        "point_count": int(row.point_count or 0),
        "first_bar_time": row.first_bar_time.isoformat(sep=" ") if row.first_bar_time else "",
        "last_bar_time": row.last_bar_time.isoformat(sep=" ") if row.last_bar_time else "",
        "last_calculated_at": row.last_calculated_at.isoformat(sep=" ") if row.last_calculated_at else "",
    }
