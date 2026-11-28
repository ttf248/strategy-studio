"""隔离量测 Web 行情覆盖聚合；只建内存库，不是策略 CLI 性能模板。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import statistics
import sys
import time
import tracemalloc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from strategy_studio.persistence.models import MarketDataCoverageSummary
from strategy_studio.persistence.repositories.market_data import _build_backtest_coverage_totals


def coverage_rows(count: int, *, ambiguous: bool = False) -> list[dict[str, object]]:
    rows = []
    for index in range(count):
        for interval in ("1d", "15m", "1m"):
            base = {"instrument_symbol": f"S{index:06}", "interval": interval,
                    "bar_count": 1000 * (index + 1), "adjustment_kind": "adjusted" if interval == "1m" else "raw"}
            rows.append(base)
            if ambiguous or (index % 5 == 0 and interval == "15m"):
                rows.append({**base, "adjustment_kind": "other"})
        if index % 7 == 0:
            rows.extend([{**base, "is_active": False}, {**base, "provider_key": "other"},
                         {**base, "source_kind": "other"}])
    return rows


@contextmanager
def coverage_database(rows):
    engine = create_engine("sqlite:///:memory:")
    # 此读取只访问覆盖表；SQLite 样本不模拟外键写入或 PostgreSQL 查询计划。
    MarketDataCoverageSummary.__table__.create(engine)
    factory = sessionmaker(engine)
    now = datetime(2026, 1, 1)
    values = [{"summary_key": f"fixture-{index}", "source_kind": "market_data_series", "instrument_id": index + 1,
               "instrument_symbol": "SPY", "instrument_name": "隔离覆盖样本" + "名" * 100, "instrument_exchange": "US",
               "provider_key": "yahoo", "interval": "1d", "adjustment_kind": "raw", "bar_count": 100,
               "first_bar_time": now, "last_bar_time": now, "last_ingested_at": now, "is_active": True, **row}
              for index, row in enumerate(rows)]
    try:
        with factory() as session:
            if values:
                session.bulk_insert_mappings(MarketDataCoverageSummary, values)
                session.commit()
        yield factory, engine
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples 必须大于 0")
    cases = {}
    for name, count, ambiguous in [("empty", 0, False), ("typical", 30, False), ("large", 5000, False), ("ambiguous", 1000, True)]:
        rows = coverage_rows(count, ambiguous=ambiguous)
        with coverage_database(rows) as (factory, engine):
            statements, elapsed, sql_counts = [], [], []
            def sql(_connection, _cursor, statement, *_args):
                statements.append(statement)
            event.listen(engine, "after_cursor_execute", sql)
            try:
                for _ in range(args.samples):
                    statements.clear()
                    start = time.perf_counter()
                    with factory() as session:
                        result = _build_backtest_coverage_totals(session)
                        body = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
                    elapsed.append((time.perf_counter() - start) * 1000)
                    sql_counts.append(len(statements))
                loaded = []
                with factory() as session:
                    event.listen(session, "loaded_as_persistent", lambda _session, instance: loaded.append(type(instance).__name__))
                    tracemalloc.start()
                    try:
                        proof = _build_backtest_coverage_totals(session)
                        peak = tracemalloc.get_traced_memory()[1]
                    finally:
                        tracemalloc.stop()
                assert proof == result
                cases[name] = {"fixture": {"symbols": count, "rows": len(rows), "ambiguous": ambiguous},
                               "elapsed_ms": elapsed, "median_ms": statistics.median(elapsed), "sql_counts": sql_counts,
                               "diagnosticOutsideTiming": {"ormObjects": len(loaded), "pythonPeakBytes": peak},
                               "statements": statements, "response_bytes": len(body), "result": json.loads(body)}
            finally:
                event.remove(engine, "after_cursor_execute", sql)
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        assert cases.keys() == before["cases"].keys()
        for name, case in cases.items():
            assert case["fixture"] == before["cases"][name]["fixture"], name
            assert case["result"] == before["cases"][name]["result"], f"{name} 完整聚合变化"
    report = {"engine": "SQLite memory", "timing": "query + complete serialization + session close; native wall clock; no tracemalloc or ORM load observer inside timing",
              "limitations": "not PostgreSQL query plan, production latency, P95, cache hit or CLI pipeline speedup", "cases": cases}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({name: {key: value for key, value in case.items() if key not in ("result", "statements")} for name, case in cases.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
