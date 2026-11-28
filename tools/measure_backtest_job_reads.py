"""隔离量测 Web 任务列表读取；不访问业务库，不是 CLI 性能模板。"""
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
def job_read_database(count=250, padding=16384, *, all_tables=False, all_queued=False):
    engine = create_engine("sqlite:///:memory:")
    tables = None if all_tables else [model.__table__ for model in (Instrument, BacktestJob, BacktestReport)]
    Instrument.metadata.create_all(engine, tables=tables)
    factory = sessionmaker(engine)
    now = datetime(2026, 1, 1)
    statuses = ("succeeded", "failed", "cancelled", "running", "cancel_requested", "queued")
    try:
        with factory() as session:
            instrument = Instrument(symbol="SPY", name="隔离样本", exchange="US", asset_type="etf")
            session.add(instrument)
            session.flush()
            for index in range(count):
                status = "queued" if all_queued else statuses[index % len(statuses)]
                job = BacktestJob(
                    status=status, job_type="signal_backtest" if index % 2 else "backtest",
                    request_payload_json={"symbol": "SPY", "interval": "1d", "strategy_kind": "dca", "jobs": 2},
                    runtime_details_json={"elapsed_seconds": 90, "eta_seconds": 30, "nested": {"message": "原始运行信息"}},
                    progress_pct=50 if status in ("running", "cancel_requested") else 0 if status == "queued" else 100,
                    submitted_at=now + timedelta(minutes=index // 2),
                    started_at=None if status == "queued" else now,
                    completed_at=now + timedelta(seconds=90) if status in ("succeeded", "failed", "cancelled") else None,
                    error_message="隔离错误" if status == "failed" else "",
                )
                session.add(job)
                session.flush()
                # 有报告和无报告、同任务多报告、隐藏报告、策略/信号模式均保留。
                for order in range((index + 1) % 4):
                    session.add(BacktestReport(
                        job_id=job.id, instrument_id=instrument.id, interval="15m" if order else "1d",
                        strategy_kind="grid" if order else "dca", backtest_mode="signal" if order else "strategy",
                        signal_key="composite_daily_signal" if order else "", is_library_visible=order != 1,
                        report_name="" if index % 13 == 0 else f"报告 {index}-{order}",
                        dataset_start=now, dataset_end=now + timedelta(days=365), created_at=now,
                        summary_metrics_json={"unused": "m" * padding}, parameters_json={"unused": "p" * padding},
                        artifacts_json={"unused": "a" * padding},
                    ))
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
    from strategy_studio.domains.backtests import service

    cases = {}
    for name, count, padding, limit, all_queued in (("empty", 0, 0, 100, False), ("typical", 30, 1024, 100, False),
                                                  ("large", 250, 16384, 100, False), ("unlimited", 250, 16384, None, False),
                                                  ("one", 30, 1024, 1, False), ("queued-tail", 1000, 128, 100, True),
                                                  ("queued-all", 1000, 128, None, True)):
        with job_read_database(count, padding, all_queued=all_queued) as (factory, engine):
            statements = []
            def on_sql(_conn, _cursor, statement, *_args):
                statements.append(statement)
            event.listen(engine, "after_cursor_execute", on_sql)
            elapsed, sql_counts = [], []
            try:
                # SQLite 会去除时区；固定相同时钟以核对活跃任务的运行时间。
                with patch.object(service, "managed_session", factory), patch("strategy_studio.domains.backtests.job_runtime._utc_now", return_value=datetime(2026, 1, 2)):
                    for _ in range(args.samples):
                        statements.clear()
                        start = time.perf_counter()
                        result = service.fetch_jobs(limit=limit)
                        body = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
                        elapsed.append((time.perf_counter() - start) * 1000)
                        sql_counts.append(len(statements))
                cases[name] = {"fixture": {"jobs": count, "padding_per_report_json": padding, "limit": limit, "all_queued": all_queued},
                               "elapsed_ms": elapsed, "median_ms": statistics.median(elapsed), "sql_counts": sql_counts,
                               "report_select": [sql for sql in statements if "FROM backtest_reports" in sql],
                               "response_bytes": len(body), "rows": len(result), "result": result}
            finally:
                event.remove(engine, "after_cursor_execute", on_sql)
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        assert cases.keys() == before["cases"].keys(), "对照场景不同"
        for name, case in cases.items():
            assert case["fixture"] == before["cases"][name]["fixture"], f"{name} 样本不同"
            assert case["result"] == before["cases"][name]["result"], f"{name} 完整任务响应变化"
    report = {"engine": "SQLite memory", "cases": cases}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps({name: {key: value for key, value in case.items() if key not in ("result", "report_select")}
                      for name, case in cases.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
