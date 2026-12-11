"""K 线研究链路的只读结果、SQL 与耗时对照；不会下载、派生重算或修改行情。"""
from __future__ import annotations

import argparse
import cProfile
from datetime import date
import io
import json
from pathlib import Path
import pstats
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.measure_research_queries import difference


def cases(end: str):
    from strategy_studio.api.routes.market_data import get_kline_context
    from strategy_studio.api.schemas import SignalSegmentQueryModel
    from strategy_studio.application.use_cases.period_comparison import get_period_comparison
    from strategy_studio.application.use_cases.smart_dca import get_dca_comparison, get_dca_details
    from strategy_studio.domains.indicators.service import fetch_indicator_batch
    from strategy_studio.domains.market_data.service import fetch_price_bars
    from strategy_studio.domains.signals.query_api import fetch_signal_segment_search
    from strategy_studio.domains.signals.service import fetch_signal_batch
    from strategy_studio.domains.dca.engine import DcaSettings

    for symbol in ("510300.SS", "003816.SZ", "1810.HK"):
        yield f"context:{symbol}", lambda s=symbol: get_kline_context(symbol=s)
        yield f"bars:{symbol}", lambda s=symbol: fetch_price_bars(symbol=s, interval="1d", limit=4000)
        yield f"signals:{symbol}", lambda s=symbol: fetch_signal_batch(symbol=s, interval="1d",
            signal_requests=[{"signal_key": "ema_cross_20_100"}], limit=4000)
        yield f"indicators:{symbol}", lambda s=symbol: fetch_indicator_batch(symbol=s, interval="1d",
            indicator_requests=[{"indicator_key": "sma"}, {"indicator_key": "ema"}], limit=4000)
        for window in ({"start_year": 1970, "end_year": 2026}, {"start_date": "2025-10-21", "end_date": end}):
            payload = SignalSegmentQueryModel(symbol=symbol, signal_keys=["ema_cross_20_100"],
                benchmark_symbol="510300.SS", page=1, page_size=100, **window).model_dump(exclude_none=True)
            yield f"segments:{symbol}:{next(iter(window))}", lambda p=payload: fetch_signal_segment_search(p)
        for start in ("2026-04-21", "2025-10-21", "2023-10-21", "2016-10-21"):
            yield f"period:{symbol}:{start}", lambda s=symbol, d=start: get_period_comparison(symbol=s,
                benchmark_symbol="510300.SS", start_date=date.fromisoformat(d), end_date=date.fromisoformat(end))
            settings = DcaSettings(start_date=date.fromisoformat(start), end_date=date.fromisoformat(end))
            yield f"dca:{symbol}:{start}", lambda s=symbol, c=settings: get_dca_comparison(symbol=s, settings=c)
        for name, extra in {
            "bounded": {"execution_mode": "bounded_close", "slippage_bps": 3, "fee_rate_bps": 3, "minimum_fee": 5},
            "monthly": {"frequency": "monthly", "month_day": 31},
            "custom": {"investment_mode": "quantity", "base_quantity": 600, "reference_symbol": symbol, "ma_window": 180},
        }.items():
            settings = DcaSettings(start_date=date(2023, 10, 21), end_date=date.fromisoformat(end), **extra)
            yield f"dca:{symbol}:{name}", lambda s=symbol, c=settings: get_dca_comparison(symbol=s, settings=c, include_curves=True)
        settings = DcaSettings(start_date=date(2023, 10, 21), end_date=date.fromisoformat(end))
        for strategy in ("fixed", "alipay", "alipay_change", "danjuan"):
            yield f"details:{symbol}:{strategy}", lambda s=symbol, c=settings, k=strategy: get_dca_details(symbol=s, settings=c, strategy=k)
    # 失败、零时间跨度和无行情同样是结果契约。
    for start, end_date in ((end, end), ("2099-01-01", "2099-02-01")):
        settings = DcaSettings(start_date=date.fromisoformat(start), end_date=date.fromisoformat(end_date))
        yield f"dca-edge:{start}", lambda c=settings: get_dca_comparison(symbol="510300.SS", settings=c)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--end", default="2026-10-21")
    parser.add_argument("--prefix", default="")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("samples 必须大于 0")
    from strategy_studio.core.runtime_config import load_and_activate_default_runtime_config
    load_and_activate_default_runtime_config(None)
    from sqlalchemy import event
    from strategy_studio.persistence.session import get_engine
    sql_counts = []

    @event.listens_for(get_engine(), "after_cursor_execute")
    def on_sql(*_):
        sql_counts.append(1)

    baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else {}
    output = {"end": args.end, "samples": args.samples, "cases": {}}
    failures = []
    for name, run in cases(args.end):
        if not name.startswith(args.prefix):
            continue
        elapsed, counts = [], []
        for _ in range(args.samples):
            sql_counts.clear()
            started = time.perf_counter()
            try:
                result = run()
            except (ValueError, KeyError) as error:
                result = {"error_type": type(error).__name__, "error": str(error)}
            elapsed.append(round((time.perf_counter() - started) * 1000, 3))
            counts.append(len(sql_counts))
        result = json.loads(json.dumps(result, ensure_ascii=False, default=str, allow_nan=False))
        expected = baseline.get("cases", {}).get(name, {}).get("result")
        if isinstance(expected, dict) and "data_version" in expected and "data_version" in result:
            expected = {**expected, "data_version": result["data_version"]}
        diff = difference(expected, result) if expected is not None else None
        if expected is not None and expected != result and diff is None:
            diff = "业务结果存在浮点或类型差异，严格结果对照未通过"
        if diff:
            failures.append({"case": name, "difference": diff})
        entry = {"ms": elapsed, "median_ms": statistics.median(elapsed), "sql_count": counts, "result": result}
        output["cases"][name] = entry
        print(json.dumps({"case": name, "ms": entry["median_ms"], "sql": counts, "difference": diff}, ensure_ascii=False), flush=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(output, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        if args.profile and name == "dca:510300.SS:2016-10-21":
            profiler = cProfile.Profile()
            profiler.runcall(run)
            stream = io.StringIO()
            pstats.Stats(profiler, stream=stream).sort_stats("cumulative").print_stats(40)
            args.profile.parent.mkdir(parents=True, exist_ok=True)
            args.profile.write_text(stream.getvalue(), encoding="utf-8")
    if baseline:
        missing = {name for name in baseline.get("cases", {}) if name.startswith(args.prefix)} - set(output["cases"])
        failures.extend({"missing_case": name} for name in sorted(missing))
    if failures:
        raise SystemExit(json.dumps(failures, ensure_ascii=False))


if __name__ == "__main__":
    main()
