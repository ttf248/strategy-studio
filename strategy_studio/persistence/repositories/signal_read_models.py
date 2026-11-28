from __future__ import annotations

"""可重建的 Signals 页面读模型。"""

import io
import json
from bisect import bisect_left, bisect_right
from datetime import UTC, date, datetime

from sqlalchemy import bindparam, delete, desc, func, insert, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.sql.expression import literal_column
from sqlalchemy.orm import Session

from strategy_studio.core.research_prices import RESEARCH_PRINCIPAL
from strategy_studio.persistence.repositories.job_leases import guard_task_lease
from strategy_studio.persistence.models import (
    Instrument,
    MarketDataBar,
    MarketDataSeries,
    MarketDataSignalSegment,
    SignalReadModelVersion,
    SignalSegmentDailyPnl,
    SignalSegmentPoolMembership,
    SignalSegmentReadModel,
    SymbolPool,
    SymbolPoolMember,
)


# daily_pnl 批量插入的 chunk size；过小导致 RTT 多，过大易超 psycopg packet。
_DAILY_PNL_INSERT_CHUNK = 500


def _market_code(series: object) -> str:
    # ``series`` 既可以是 ``MarketDataSeries`` ORM 实例，也可以是 ``session.execute(...).first()``
    # 返回的 ``Row`` / ``namedtuple``，只要提供 ``.market`` / ``.exchange`` 即可。
    value = str(getattr(series, "market", None) or getattr(series, "exchange", None) or "").strip().upper()
    if value in {"SH", "SZ", "BJ", "XSHG", "XSHE"}:
        return "CN"
    if value in {"T", "TSE", "JPX"}:
        return "JP"
    return value


def _copy_daily_pnl_rows(session: Session, rows: list[dict[str, object]]) -> None:
    """用 psycopg COPY 协议批量写 daily_pnl。

    比 ``INSERT ... VALUES (...), (...)`` 走 ``executemany`` 还要再快一档：
    1. 跳过 SQL 解析与计划；
    2. 整段文本一次性送给 server；
    3. 不需要返回行数。

    当前 daily_pnl 行是窄行（11 列 + 一个 JSONB），COPY 文本协议按
    \t 分隔字段，\\N 表示 NULL，``sample_json`` 列空字典走 ``{}`` 字面量。
    """

    if not rows:
        return
    guard_task_lease(session)
    raw_connection = session.connection().connection.driver_connection
    columns = (
        "segment_id,trade_date,currency,pnl_delta,return_delta,"
        "entry_count,exit_count,buy_count,sell_count,sample_json,data_version"
    )
    copy_sql = f"COPY signal_segment_daily_pnl ({columns}) FROM STDIN"
    # 预拼成 COPY 文本协议（\t 分隔，\n 行尾）。``copy.write`` 整段
    # 一次性送入 server，比 ``copy.write_row`` 逐行序列化再回传节省
    # psycopg 自身的协议编码开销；55K 行单 series 可压到 ~0.5s。
    # 分块（_COPY_CHUNK_ROWS=2000）写入，避免单次大字符串拼接。
    _COPY_CHUNK_ROWS = 2000
    pieces: list[str] = []
    pieces_append = pieces.append

    def _flush() -> int:
        if not pieces:
            return 0
        copy.write("".join(pieces))
        pieces.clear()
        return 1

    with raw_connection.cursor() as cursor:
        with cursor.copy(copy_sql) as copy:
            for index, row in enumerate(rows):
                sample = row.get("sample_json") or {}
                if isinstance(sample, dict):
                    sample_text = json.dumps(sample, ensure_ascii=False, separators=(",", ":"))
                else:
                    sample_text = "{}"
                pieces_append(
                    f"{int(row['segment_id'])}\t"
                    f"{row['trade_date'].isoformat()}\t"
                    f"{str(row.get('currency') or '')}\t"
                    f"{float(row.get('pnl_delta') or 0.0)}\t"
                    f"{float(row.get('return_delta') or 0.0)}\t"
                    f"{int(row.get('entry_count') or 0)}\t"
                    f"{int(row.get('exit_count') or 0)}\t"
                    f"{int(row.get('buy_count') or 0)}\t"
                    f"{int(row.get('sell_count') or 0)}\t"
                    f"{sample_text}\t"
                    f"{int(row.get('data_version') or 0)}\n"
                )
                if (index + 1) % _COPY_CHUNK_ROWS == 0:
                    _flush()
            _flush()


def _build_daily_pnl_rows(
    *,
    segment: MarketDataSignalSegment,
    bar_dates: list[date],
    bar_times: list[datetime],
    bar_closes: list[float],
    currency: str,
    data_version: int,
    last_bar_time: datetime | None = None,
) -> list[dict[str, object]]:
    """在 Python 端把一段 segment 的 K 线展开为 daily_pnl 行（dict 列表，便于 COPY）。

    与历史实现保持等价：
    - 段内无 K 线时用段起点 + start_price 落 1 行占位。
    - 保留 entry/exit 计数、buy/sell 计数。
    - ``sample_json`` 留空（快路径 ``aggregate_daily_pnl_for_segments`` 不消费；
      旧实现为 entry/exit 行写少量 dict，前端未消费；如需恢复逐笔 Tooltip 样本
      可在聚合查询中接入 ``sample_json``，不影响收益口径）。

    性能关键点：调用方已把 bars 预排序，并按 ``bar_dates`` 建立 ``bisect`` 索引；
    本函数在 ``O(log N + M)`` 时间拿到该段对应的 K 线切片，省去 ``O(N)`` 扫
    整个 series + 重复 ``bar_time.date()`` 调用。

    ``last_bar_time`` 必须传入：原实现对 ``segment.end_time is None``（开仓
    状态）会用 series 的 ``last_bar_time`` 作为盯市末日；漏传会让开仓段
    完全不写 daily_pnl 行，覆盖检查会判定段缺失 → 整次 equity 请求回退 K
    线路径，行为与改动前不一致。
    """

    start_price = float(segment.start_price or 0.0)
    end_mark = segment.end_time or last_bar_time
    if start_price <= 0 or end_mark is None:
        return []
    start_d = segment.start_time.date()
    end_d = end_mark.date()
    left = bisect_left(bar_dates, start_d)
    right = bisect_right(bar_dates, end_d)
    if left >= right:
        # 段内没有 K 线：按原逻辑用段起点 + start_price 落 1 行占位。
        slice_times: list[datetime] = [segment.start_time]
        slice_closes: list[float] = [start_price]
    else:
        slice_times = bar_times[left:right]
        slice_closes = bar_closes[left:right]

    signal = int(segment.signal)
    is_long = signal == 1
    is_closed = int(segment.signal_status) == 0
    previous_return = 0.0
    previous_pnl = 0.0
    rows: list[dict[str, object]] = []
    last_index = len(slice_times) - 1
    end_price = segment.end_price
    for index in range(last_index + 1):
        bar_time = slice_times[index]
        close = slice_closes[index]
        is_last = index == last_index
        mark_price = float(end_price) if is_last and end_price is not None else close
        raw_return = mark_price / start_price - 1.0
        current_return = raw_return if is_long else -raw_return
        current_pnl = (mark_price / start_price - 1) * RESEARCH_PRINCIPAL if is_long else 0.0
        is_entry = index == 0
        is_exit = is_last and end_mark is not None and is_closed
        rows.append({
            "segment_id": segment.id,
            "trade_date": bar_time.date(),
            "currency": currency,
            "pnl_delta": current_pnl - previous_pnl,
            "return_delta": current_return - previous_return,
            "entry_count": 1 if is_entry else 0,
            "exit_count": 1 if is_exit else 0,
            "buy_count": (1 if is_long else 0) if is_entry else ((1 if not is_long else 0) if is_exit else 0),
            "sell_count": (1 if not is_long else 0) if is_entry else ((1 if is_long else 0) if is_exit else 0),
            "sample_json": {},
            "data_version": data_version,
        })
        previous_return = current_return
        previous_pnl = current_pnl
    return rows


def rebuild_signal_read_models_for_series(
    session: Session,
    *,
    series_id: int,
    source_run_id: int | None = None,
) -> int:
    """重建单序列读模型；调用方事务提交前不会暴露半成品版本。"""

    # 直接 SELECT 必需的列：``session.get`` 在 ``MarketDataSeries`` 这种
    # 16 列（含 JSONB）+ 默认值映射的表上需要 ~130ms 才完成 ORM 实例化，
    # 重建一次需要 2 次 ``session.get``（series + instrument）→ ~270ms。
    # 改用纯 SQL ``SELECT ... WHERE id = ?`` 后降到 <5ms；当前函数只读
    # series.interval / series.instrument_id / series.currency / series.market
    # / series.exchange / series.last_bar_time 与 instrument.symbol /
    # instrument.name，列裁剪后无功能差异。
    series_row = session.execute(
        select(
            MarketDataSeries.id,
            MarketDataSeries.instrument_id,
            MarketDataSeries.interval,
            MarketDataSeries.market,
            MarketDataSeries.exchange,
            MarketDataSeries.currency,
            MarketDataSeries.last_bar_time,
        ).where(MarketDataSeries.id == int(series_id))
    ).first()
    if series_row is None or series_row.interval != "1d":
        return 0
    instrument_row = session.execute(
        select(Instrument.id, Instrument.symbol, Instrument.name).where(
            Instrument.id == int(series_row.instrument_id)
        )
    ).first()
    if instrument_row is None:
        return 0

    version = SignalReadModelVersion(
        status="building",
        source_run_id=source_run_id,
        started_at=datetime.now(UTC),
    )
    session.add(version)
    session.flush()

    pool_keys = list(session.scalars(
        select(SymbolPool.pool_key)
        .join(SymbolPoolMember, SymbolPoolMember.pool_id == SymbolPool.id)
        .where(SymbolPoolMember.symbol == instrument_row.symbol, SymbolPool.is_active.is_(True))
    ))
    segments = list(session.scalars(
        select(MarketDataSignalSegment)
        .where(MarketDataSignalSegment.series_id == series_row.id)
        .order_by(MarketDataSignalSegment.start_time)
    ))
    if not segments:
        version.status = "ready"
        version.completed_at = datetime.now(UTC)
        return int(version.version)

    # 先清理汇总再重建逐日数据：汇总触发器采用累加 UPSERT，不能依赖
    # 现场库一定存在级联外键。显式按 segment_id 删除也避免逐行级联扫描。
    # 保持外键和汇总触发器启用，所有删除及插入仍处于调用方的同一事务。
    target_segment_ids = [segment.id for segment in segments]
    session.execute(
        text("DELETE FROM signal_segment_pnl_rollups WHERE segment_id IN :segment_ids")
        .bindparams(bindparam("segment_ids", expanding=True)),
        {"segment_ids": target_segment_ids},
    )
    for child_model in (
        SignalSegmentDailyPnl,
        SignalSegmentPoolMembership,
        SignalSegmentReadModel,
    ):
        session.execute(
            delete(child_model).where(
                child_model.segment_id.in_(target_segment_ids)
            )
        )

    # 在 SQL 端把 bars 限定到所有 segment 实际覆盖的日期范围，把 5K-8K 行的全
    # 量 fetch 进一步压缩到 segment 持有窗口，减少 Python 端循环次数。
    min_start = min(segment.start_time for segment in segments)
    max_end = max(
        (segment.end_time or series_row.last_bar_time) for segment in segments
    )
    bars = list(session.execute(
        select(MarketDataBar.bar_time, func.coalesce(MarketDataBar.adj_close, MarketDataBar.close))
        .where(
            MarketDataBar.series_id == series_row.id,
            MarketDataBar.bar_time >= min_start,
            MarketDataBar.bar_time <= max_end,
        )
        .order_by(MarketDataBar.bar_time)
    ))

    market = _market_code(series_row)
    currency = str(series_row.currency or "").upper()
    instrument_name = instrument_row.name
    data_version = int(version.version)
    calculated_at = datetime.now(UTC)
    first_date: date | None = None
    last_date: date | None = None

    # 收集所有 read_model / pool_membership / daily_pnl 行，最后一次性 flush +
    # 批量 insert。原先每段 ``session.flush()`` 一次，229 段带来 ~2.9s 空耗；
    # 改为仅在末尾 flush，所有行通过 Core ``insert().values([...])`` 走
    # ``executemany``，单次往返。
    read_model_rows: list[dict[str, object]] = []
    membership_rows: list[dict[str, object]] = []
    daily_pnl_rows: list[dict[str, object]] = []

    # 把 ``bars`` 拆成 3 个并行 list 并预计算 ``date``，供每段 ``bisect`` 切片。
    # 原版每段都对全量 ``bars`` 做 Python 过滤 + ``bar_time.date()``，一次重建
    # 会产生 ``seg_count × bar_count`` 次 ``date()`` 调用；现在只产生
    # ``bar_count`` 次，剩余都是 ``O(log N)`` 切片。
    bar_times: list[datetime] = [bar_time for bar_time, _close in bars]
    bar_closes: list[float] = [float(close) for _bar_time, close in bars]
    bar_dates: list[date] = [bar_time.date() for bar_time in bar_times]

    for segment in segments:
        end_mark = segment.end_time or series_row.last_bar_time
        end_date = segment.end_time.date() if segment.end_time else None
        holding_days = (end_mark.date() - segment.start_time.date()).days if end_mark else None
        since_ret = float(segment.since_ret) if segment.since_ret is not None else None
        direction_return = since_ret if int(segment.signal) == 1 or since_ret is None else -since_ret
        read_model_rows.append({
            "segment_id": segment.id,
            "series_id": series_row.id,
            "instrument_id": instrument_row.id,
            "signal_key": segment.signal_key,
            "parameter_hash": segment.parameter_hash,
            "market": market,
            "currency": currency,
            "symbol": instrument_row.symbol,
            "instrument_name": instrument_name,
            "signal": segment.signal,
            "signal_status": segment.signal_status,
            "start_date": segment.start_time.date(),
            "end_date": end_date,
            "holding_days": holding_days,
            "direction_return": direction_return,
            "is_win": (direction_return > 0) if direction_return is not None else None,
            "start_price": segment.start_price,
            "end_price": segment.end_price,
            "max_gain": segment.max_gain,
            "max_drawdown": segment.max_drawdown,
            "data_version": data_version,
            "calculated_at": calculated_at,
        })
        for pool_key in pool_keys:
            membership_rows.append({"segment_id": segment.id, "pool_key": pool_key})

        segment_rows = _build_daily_pnl_rows(
            segment=segment,
            bar_dates=bar_dates,
            bar_times=bar_times,
            bar_closes=bar_closes,
            currency=currency,
            data_version=data_version,
            last_bar_time=series_row.last_bar_time,
        )
        if segment_rows:
            trade_dates = [row["trade_date"] for row in segment_rows]
            seg_first = min(trade_dates)
            seg_last = max(trade_dates)
            first_date = seg_first if first_date is None else min(first_date, seg_first)
            last_date = seg_last if last_date is None else max(last_date, seg_last)
        daily_pnl_rows.extend(segment_rows)

    session.execute(insert(SignalSegmentReadModel), read_model_rows)
    if membership_rows:
        session.execute(insert(SignalSegmentPoolMembership), membership_rows)
    if daily_pnl_rows:
        # daily_pnl 是宽行窄列，纯 executemany 仍要逐条解析；改走 COPY
        # 协议，1 个 series ≈ 11K 行单次往返搞定；多 series 累积也只需
        # 一次 SQL+网络。INSERT chunk 路径在并发 + 大行数时容易成为瓶颈。
        _copy_daily_pnl_rows(session, daily_pnl_rows)

    version.status = "ready"
    version.first_date = first_date
    version.last_date = last_date
    version.completed_at = datetime.now(UTC)
    return data_version


def aggregate_daily_pnl_for_segments(
    session: Session,
    *,
    segment_ids: list[int],
) -> list[dict[str, object]] | None:
    """在 PostgreSQL 内聚合逐日增量；覆盖不完整时返回 None 触发旧路径。"""

    if not segment_ids:
        return []
    unique_ids = sorted(set(segment_ids))
    totals: dict[tuple[object, str], list[float]] = {}
    covered_total = 0
    for offset in range(0, len(unique_ids), 10_000):
        batch = unique_ids[offset:offset + 10_000]
        covered_total += int(session.scalar(
            select(func.count(func.distinct(SignalSegmentDailyPnl.segment_id)))
            .where(SignalSegmentDailyPnl.segment_id.in_(batch))
        ) or 0)
        rows = session.execute(
            select(
                SignalSegmentDailyPnl.trade_date,
                SignalSegmentDailyPnl.currency,
                func.sum(SignalSegmentDailyPnl.pnl_delta),
                func.sum(SignalSegmentDailyPnl.return_delta),
                func.sum(SignalSegmentDailyPnl.entry_count),
                func.sum(SignalSegmentDailyPnl.exit_count),
                func.sum(SignalSegmentDailyPnl.buy_count),
                func.sum(SignalSegmentDailyPnl.sell_count),
            )
            .where(SignalSegmentDailyPnl.segment_id.in_(batch))
            .group_by(SignalSegmentDailyPnl.trade_date, SignalSegmentDailyPnl.currency)
        )
        for trade_date, currency, pnl_delta, return_delta, entry_count, exit_count, buy_count, sell_count in rows:
            bucket = totals.setdefault((trade_date, str(currency or "")), [0.0] * 6)
            for index, value in enumerate((pnl_delta, return_delta, entry_count, exit_count, buy_count, sell_count)):
                bucket[index] += float(value or 0)
    if covered_total != len(unique_ids):
        return None
    return [
        {
            "trade_date": trade_date,
            "currency": currency,
            "pnl_delta": values[0],
            "return_delta": values[1],
            "entry_count": int(values[2]),
            "exit_count": int(values[3]),
            "buy_count": int(values[4]),
            "sell_count": int(values[5]),
        }
        for (trade_date, currency), values in sorted(totals.items())
    ]
