"""隔离测量工作台模板读取；其他聚合输入固定，不连接项目数据库。"""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime
import json
from pathlib import Path
import statistics
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from strategy_studio.persistence.models import StrategyParameterTemplate


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


FIXTURE_TIME = datetime(2026, 1, 1)


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXTURE_TIME.replace(tzinfo=tz)


@contextmanager
def template_database(count: int = 1000):
    engine = create_engine("sqlite:///:memory:")
    StrategyParameterTemplate.__table__.create(engine)
    factory = sessionmaker(engine)
    try:
        with factory() as session:
            for index in range(count):
                session.add(StrategyParameterTemplate(
                    template_key=f"fixture-{index}", template_name=f"模板 {count - index:05d}",
                    strategy_kind=("grid", "dca", "daily_rebound")[index % 3],
                    interval=("1d", "15m")[index % 2], is_active=index % 5 != 0,
                    is_default=index % 7 == 0, execution_profile="realistic",
                    validation_start="2020-01-01", lookback_days=365, validation_ratio=.7,
                    jobs=2, execution_overrides_json={"commission_bps": 5, "fixture": "e" * 4096},
                    parameter_space_json={"fixture": "p" * 4096, "index": index},
                    description=f"隔离样本 {index}", created_at=FIXTURE_TIME, updated_at=FIXTURE_TIME,
                ))
            session.commit()
        yield factory, engine
    finally:
        engine.dispose()


@contextmanager
def isolated_workbench(factory):
    from strategy_studio.domains import workbench

    market = {"instrument_count": 2, "total_bars": 120,
              "backtest_instrument_count": 2, "backtest_total_bars": 100,
              "backtest_by_interval": [{"interval": "1d", "bar_count": 100}],
              "provider_summaries": [],
              "recent_ingestion_jobs": [], "coverages": [], "header_summary": {},
              "management_overview": {}}
    with ExitStack() as stack:
        stack.enter_context(patch.object(workbench, "open_session", factory))
        stack.enter_context(patch.object(workbench, "get_market_data_page_summary", return_value=market))
        stack.enter_context(patch("strategy_studio.domains.market_data.service.fetch_market_data_page_summary", return_value=market))
        stack.enter_context(patch("strategy_studio.domains.macro_data.service.fetch_macro_chart_summary", return_value={}))
        stack.enter_context(patch("strategy_studio.domains.dashboard.page_summary.datetime", FixedDatetime))
        for name in ("list_backtest_coverages", "stream_backtest_jobs_for_summary",
                     "stream_reports_for_summary", "list_backtest_jobs", "list_reports"):
            stack.enter_context(patch.object(workbench, name, return_value=[]))
        stack.enter_context(patch("strategy_studio.domains.strategies.service.list_strategy_capabilities", return_value=[]))
        workbench._workbench_compact_snapshot_cache.invalidate()
        try:
            yield workbench
        finally:
            workbench._workbench_compact_snapshot_cache.invalidate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples 必须大于 0")
    results = {}
    with template_database() as (factory, engine), isolated_workbench(factory) as workbench:
        statements, loaded = [], []

        def count_sql(_conn, _cursor, statement, *_args):
            statements.append(statement)

        def count_loaded(_session, instance):
            if isinstance(instance, StrategyParameterTemplate):
                loaded.append(instance.id)

        event.listen(engine, "after_cursor_execute", count_sql)
        event.listen(factory, "loaded_as_persistent", count_loaded)
        try:
            for compact, limit in ((True, 1), (False, 1), (False, 80), (False, 200)):
                elapsed, counts, materialized = [], [], []
                for _ in range(args.samples):
                    workbench._workbench_compact_snapshot_cache.invalidate()
                    statements.clear()
                    loaded.clear()
                    start = time.perf_counter()
                    result = workbench.fetch_workbench_snapshot(compact=compact, template_limit=limit)
                    elapsed.append(round((time.perf_counter() - start) * 1000, 3))
                    counts.append(len(statements))
                    materialized.append(len(loaded))
                results[f"{'compact' if compact else 'full'}-{limit}"] = {
                    "ms": elapsed, "median_ms": statistics.median(elapsed), "sql_count": counts,
                    "templates_materialized": materialized, "result": result,
                }
        finally:
            event.remove(engine, "after_cursor_execute", count_sql)
            event.remove(factory, "loaded_as_persistent", count_loaded)
    report = {"fixture": {"engine": "SQLite memory", "templates": 1000, "active_templates": 800,
                          "json_bytes_per_template_approximately": 8192,
                          "other_snapshot_inputs": "fixed; no SQL"}, "cases": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        if before["fixture"] != report["fixture"] or before["cases"].keys() != results.keys():
            raise SystemExit("对照样本或场景不同")
        for name, item in results.items():
            if before["cases"][name]["result"] != item["result"]:
                raise SystemExit(f"{name} 完整响应不一致")
    print(json.dumps({name: {k: v for k, v in item.items() if k != "result"}
                      for name, item in results.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
