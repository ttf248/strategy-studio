"""恒生科技 CLI 回归的业务数据快照，排除运行时间和代理主键。"""

import json

from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session

from strategy_studio.domains.market_data.targets import _resolve_yahoo_targets
from strategy_studio.persistence.models import MarketDataSeries, Instrument


def hstech_series_ids(engine) -> list[int]:
    with Session(engine) as session:
        specs = _resolve_yahoo_targets(session, symbol=None, symbol_set="hstech", market=None, limit=None)
        if len(specs) != 30:
            raise AssertionError(f"性能基线要求恒生科技 30 只，实际 {len(specs)} 只")
        ids = list(session.scalars(
            select(MarketDataSeries.id).join(Instrument)
            .where(Instrument.symbol.in_([spec.symbol for spec in specs]),
                   MarketDataSeries.interval == "1d", MarketDataSeries.is_active.is_(True),
                   MarketDataSeries.adjustment_kind == "raw")
        ))
        if len(ids) != 30:
            raise AssertionError(f"性能基线要求 30 条日线序列，实际 {len(ids)} 条")
        return ids


def snapshot_pipeline_data(engine, series_ids: list[int]) -> dict[str, list[str]]:
    tables = (
        "market_data_bars", "market_data_indicators", "market_data_signal_points",
        "market_data_signal_events", "market_data_signal_segments", "signal_segment_read_models",
        "signal_segment_daily_pnl", "signal_segment_pool_memberships",
    )
    if inspect(engine).has_table("signal_segment_pnl_rollups"):
        tables += ("signal_segment_pnl_rollups",)
    ignored = {"id", "segment_id", "calculated_at", "created_at", "updated_at", "ingested_at", "data_version"}
    result = {}
    with engine.connect() as connection:
        for name in tables:
            fields, join, scope = "t.*", "", "t.series_id"
            if name.startswith("signal_segment_"):
                fields += ", s.series_id AS segment_series, s.signal_key AS segment_signal, s.parameter_hash AS segment_parameters, s.start_time AS segment_start"
                join = " JOIN market_data_signal_segments s ON s.id=t.segment_id"
                scope = "s.series_id"
            rows = connection.execute(text(
                f"SELECT {fields} FROM {name} t{join} WHERE {scope} = ANY(:ids)"
            ), {"ids": series_ids}).mappings()
            result[name] = sorted(json.dumps(
                {k:v for k,v in row.items() if k not in ignored}, sort_keys=True, default=str,
            ) for row in rows)
    return result


def assert_read_model_coverage(test_case, snapshot):
    segments = len(snapshot["market_data_signal_segments"])
    test_case.assertGreater(segments, 0, "恒生科技基线未产生闭环段")
    test_case.assertEqual(len(snapshot["signal_segment_read_models"]), segments)
    test_case.assertGreaterEqual(len(snapshot["signal_segment_daily_pnl"]), segments)
    test_case.assertGreaterEqual(len(snapshot["signal_segment_pool_memberships"]), segments)
