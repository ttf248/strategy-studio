"""隔离量测模板页的报告上下文；不连接业务库，不是 CLI 性能模板。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta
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

from strategy_studio.persistence.models import BacktestJob, BacktestReport, Instrument


@compiles(JSONB, "sqlite")
def _sqlite_jsonb(_type, _compiler, **_kwargs):
    return "JSON"


@contextmanager
def report_context_database(count: int = 250, padding: int = 16384):
    engine = create_engine("sqlite:///:memory:")
    Instrument.metadata.create_all(engine, tables=[model.__table__ for model in (Instrument, BacktestJob, BacktestReport)])
    factory = sessionmaker(engine)
    now = datetime(2026, 1, 1)
    variants = [{"validation": {"NetReturnPct": 0}}, {"validation": {"NetReturnPct": -12.5}},
                {"validation": {"NetReturnPct": 13.25}}, {"validation": {}}, {"validation": None},
                {"performance": {"net_return_pct": 99}}, {"validation": {"NetReturnPct": "7.25"}}, {}]
    try:
        with factory() as session:
            instruments = [Instrument(symbol=f"S{index:02d}.HK", name=f"隔离标的 {index}", exchange="HK", asset_type="equity") for index in range(12)]
            job = BacktestJob(status="succeeded", request_payload_json={}, runtime_details_json={})
            session.add_all([*instruments, job])
            session.flush()
            for index in range(count):
                session.add(BacktestReport(
                    job_id=job.id, instrument_id=instruments[(index // 6) % 12].id,
                    interval=("15m", "1d")[index % 2],
                    strategy_kind=("grid", "dca", "daily_rebound")[index % 3],
                    report_name="" if index % 17 == 0 else f"报告 {index:03d}",
                    dataset_start=now, dataset_end=now + timedelta(days=365),
                    is_library_visible=index % 13 != 0,
                    summary_metrics_json={**variants[index % len(variants)], "unused": "m" * padding},
                    parameters_json={"unused": "p" * padding},
                    artifacts_json={"unused": "a" * padding},
                    created_at=now + timedelta(minutes=index // 2),
                ))
            session.commit()
        yield factory, engine
    finally:
        engine.dispose()


def project_legacy_reports(reports):
    """仅保留模板页原来读取的字段；缺失收益仍由页面按零展示。"""
    result = []
    for report in reports:
        validation = (report.get("summary_metrics") or {}).get("validation")
        result.append({**{key: report[key] for key in ("id", "symbol", "interval", "strategy_kind", "report_name", "created_at")},
                       "validation_net_return_pct": validation.get("NetReturnPct") if isinstance(validation, dict) else None})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("full", "context"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples 必须大于 0")
    from strategy_studio.domains.backtests import service as backtests
    from strategy_studio.domains.templates import service as templates

    cases = {}
    for name, count, padding in (("empty", 0, 0), ("typical", 30, 1024), ("large", 250, 16384)):
        with report_context_database(count, padding) as (factory, engine):
            statements, loaded = [], []

            def on_sql(_conn, _cursor, statement, *_args):
                statements.append(statement)

            def on_load(_session, instance):
                loaded.append(type(instance).__name__)

            event.listen(engine, "after_cursor_execute", on_sql)
            event.listen(factory, "loaded_as_persistent", on_load)
            elapsed, handlers, encodings, sql_counts, hydration_counts = [], [], [], [], []
            try:
                with patch.object(backtests, "managed_session", factory), patch.object(templates, "open_session", factory):
                    for _ in range(args.samples):
                        statements.clear()
                        loaded.clear()
                        start = time.perf_counter()
                        result = backtests.fetch_reports(limit=200) if args.mode == "full" else templates.fetch_template_report_context()
                        serialized = time.perf_counter()
                        body = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
                        finish = time.perf_counter()
                        handlers.append(round((serialized - start) * 1000, 3))
                        encodings.append(round((finish - serialized) * 1000, 3))
                        elapsed.append(round((finish - start) * 1000, 3))
                        sql_counts.append(len(statements))
                        hydration_counts.append(len(loaded))
                cases[name] = {"fixture": {"reports": count, "padding_per_json_bytes": padding},
                               "total_ms": elapsed, "median_total_ms": statistics.median(elapsed),
                               "handler_ms": handlers, "median_handler_ms": statistics.median(handlers),
                               "json_encode_ms": encodings, "median_json_encode_ms": statistics.median(encodings),
                               "sql_counts": sql_counts, "orm_objects_loaded": hydration_counts,
                               "response_bytes": len(body), "rows": len(result), "result": result}
            finally:
                event.remove(engine, "after_cursor_execute", on_sql)
                event.remove(factory, "loaded_as_persistent", on_load)
    report = {"mode": args.mode, "engine": "SQLite memory", "cases": cases}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        if args.mode != "context" or before["mode"] != "full" or cases.keys() != before["cases"].keys():
            raise SystemExit("对照需要相同场景的 full → context")
        for name, case in cases.items():
            if case["fixture"] != before["cases"][name]["fixture"] or case["result"] != project_legacy_reports(before["cases"][name]["result"]):
                raise SystemExit(f"{name} 模板页消费字段或顺序变化")
    print(json.dumps({name: {key: value for key, value in case.items() if key != "result"} for name, case in cases.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
