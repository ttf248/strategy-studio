"""报告详情的隔离多窗口测量：完整响应严格比较，不连接业务数据库。"""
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

from sqlalchemy import event, select
from strategy_studio.persistence.models import BacktestEquityCurve, BacktestEvent, BacktestReport, BacktestTrade
from tools.measure_experiment_queries import experiment_database


@contextmanager
def report_database(runs=120):
    with experiment_database(experiments=2, runs=runs) as (factory, engine):
        BacktestReport.metadata.create_all(engine, tables=[model.__table__ for model in (BacktestEquityCurve, BacktestTrade, BacktestEvent)])
        with factory() as session:
            for index, report in enumerate(session.scalars(select(BacktestReport).order_by(BacktestReport.id))):
                report.validation_start = (datetime(2020, 1, 1) + timedelta(days=120 - index)).date().isoformat()
                report.validation_end = "2026-01-01"
                report.summary_metrics_json = {
                    **report.summary_metrics_json,
                    "performance": {"net_return_pct": index - 4, "buy_hold_return_pct": 5,
                                    "annual_return_pct": 1, "excess_return_pct": index - 9},
                    "risk": {"max_drawdown_pct": index % 10},
                    "risk_adjusted": {"sharpe_ratio": .5},
                    "trade_quality": {"trade_count": index, "win_rate_pct": 50},
                    "extra": {"peak_return_pct_in_window": index + 1, "trough_return_pct_in_window": -5},
                }
                report.parameters_json = {"unused": "p" * 16384}
                report.artifacts_json = {"unused": "a" * 16384}
            now = datetime(2026, 1, 1)
            session.add_all([
                BacktestEquityCurve(report_id=1, curve_time=now, equity=11000, drawdown_pct=0, return_pct=10),
                BacktestTrade(report_id=1, trade_time=now, side="buy", price=10, quantity=100, amount=1000, fee=1, slippage_cost=0),
                BacktestEvent(report_id=1, event_time=now, event_type="entry", price=10, payload_json={"note": "fixture"}),
            ])
            session.commit()
        yield factory, engine


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples 必须大于 0")
    from strategy_studio.domains.reports import queries as service
    results = {}
    with report_database() as (factory, engine):
        statements = []
        def count(_conn, _cursor, statement, *_args):
            statements.append(statement)
        event.listen(engine, "after_cursor_execute", count)
        with patch.object(service, "managed_session", factory):
            for name, handler, report_id in (
                ("initial-multi", service.fetch_report_initial_detail, 1),
                ("full-multi", service.fetch_report_detail, 1),
                ("initial-standalone", service.fetch_report_initial_detail, 2),
                ("full-standalone", service.fetch_report_detail, 2),
                ("missing", service.fetch_report_initial_detail, 99999),
            ):
                elapsed, counts = [], []
                for _ in range(args.samples):
                    statements.clear()
                    start = time.perf_counter()
                    result = handler(report_id)
                    elapsed.append(round((time.perf_counter() - start) * 1000, 3))
                    counts.append(len(statements))
                results[name] = {"ms": elapsed, "median_ms": statistics.median(elapsed), "sql_count": counts, "result": result}
        event.remove(engine, "after_cursor_execute", count)
    report = {"fixture": {"engine": "SQLite memory", "runs": 240, "linked_windows_per_experiment": 20}, "cases": results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        if before["fixture"] != report["fixture"] or before["cases"].keys() != results.keys():
            raise SystemExit("对照样本或场景不同")
        for name, item in results.items():
            if before["cases"][name]["result"] != item["result"]:
                raise SystemExit(f"{name} 完整响应不一致")
    print(json.dumps({name: {k: v for k, v in item.items() if k != "result"} for name, item in results.items()}, indent=2))


if __name__ == "__main__":
    main()
