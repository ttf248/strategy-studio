"""研究页面查询的只读性能与结果对照；输出必须显式指定，不修改数据库。"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def query_cases():
    threshold = {"page": 7, "page_size": 16, "sort_by": "start_time", "sort_order": "desc",
                 "signal_keys": ["ema_cross_20_100"], "market": "CN", "days": 1095,
                 "min_win_rate": 60, "min_signal_count": 5}
    for name, extra in [
        ("cold", {}), ("warm", {}), ("page8", {"page": 8}), ("page1", {"page": 1}),
        ("empty-page", {"page": 10000}), ("size100", {"page_size": 100}),
        ("asc", {"sort_order": "asc"}), ("win-sort", {"sort_by": "win_rate"}),
        ("amount-sort", {"sort_by": "asset_delta"}),
        ("count-only", {"min_win_rate": None}), ("rate-only", {"min_signal_count": None}),
        ("zero-rate", {"min_win_rate": 0}), ("perfect-rate", {"min_win_rate": 100}),
        ("holding", {"min_holding_days": 30, "max_holding_days": 180}),
        ("returns", {"min_direction_return": -.1, "max_direction_return": .3}),
        ("open", {"closed": False}), ("closed", {"closed": True}),
        ("sell", {"direction": "sell"}), ("buy", {"direction": "buy"}),
        ("event", {"event_type": "golden_cross"}), ("capital", {"capital_limits": {"CNY": 10000}}),
        ("all-markets", {"market": None}), ("hk", {"market": "HK"}),
        ("multi-signal", {"signal_keys": ["ema_cross_20_100", "merla_trend_sma_6_13"]}),
        ("date", {"start_date": "2024-01-01", "end_date": "2025-12-31"}),
        ("pool", {"symbol_pool": "hstech", "market": "HK"}),
        ("symbol", {"symbol": "510300.SS"}),
    ]:
        yield "search-threshold-" + name, "search", {**threshold, **extra}
    single = {"symbol": "510300.SS", "signal_keys": ["ema_cross_20_100"], "start_year": 1970, "end_year": 2026}
    broad = {"signal_keys": ["merla_trend_sma_6_13"], "days": 365, "sort_by": "direction_return", "sort_order": "desc"}
    for name, payload in [
        ("broad-cold", broad), ("broad-warm", broad),
        ("broad-page2", {**broad, "page": 2}), ("broad-size12", {**broad, "page_size": 12}),
        ("broad-1825", {**broad, "days": 1825}), ("broad-3650", {**broad, "days": 3650}),
        ("single-cold", single), ("single-size1", {**single, "page_size": 1}),
        ("single-size100", {**single, "page_size": 100}), ("single-empty-page", {**single, "page": 100}),
    ]:
        yield "search-" + name, "search", payload
    for key, variants in {
        "sort_by": ["since_ret", "direction_return", "max_gain", "max_drawdown", "start_time", "end_time", "holding_days", "win_rate", "benchmark_return"],
        "sort_order": ["asc", "desc"], "closed": [True, False], "direction": ["buy", "sell", "all"],
        "market": ["CN", "HK"], "min_holding_days": [1, 100], "max_holding_days": [100],
        "min_direction_return": [0.0], "max_direction_return": [0.1], "min_win_rate": [0, 60],
        "min_signal_count": [1, 100], "event_type": ["buy", "sell"],
        "capital_limits": [{"CNY": 10000}, {"CNY": 1}],
        "symbol_pool": ["hstech"], "signal_keys": [["ema_cross_20_100", "merla_trend_sma_6_13"]],
    }.items():
        for index, value in enumerate(variants):
            yield f"search-param-{key}-{index}", "search", {**single, key: value}
    for name, payload in [
        ("date", {"start_date": "2024-01-01", "end_date": "2025-12-31"}),
        ("date-priority", {"start_date": "2024-01-01", "end_date": "2025-12-31", "start_year": 2020, "end_year": 2021, "days": 1}),
        ("start-only", {"start_date": "2024-01-01"}), ("end-only", {"end_date": "2025-12-31"}),
        ("year", {"start_year": 2024, "end_year": 2025}), ("empty", {"days": 1}),
        ("combined", {"start_year": 2020, "end_year": 2025, "closed": True, "direction": "buy", "min_holding_days": 3, "max_holding_days": 1000, "min_direction_return": -1, "max_direction_return": 10, "min_signal_count": 1, "min_win_rate": 0, "capital_limits": {"CNY": 20000}}),
    ]:
        yield "search-window-" + name, "search", {"symbol": "510300.SS", "signal_keys": single["signal_keys"], **payload}
    for name, payload in [("broad-cold", broad), ("broad-warm", broad), ("single", single), ("capital", {**single, "capital_limits": {"CNY": 10000}}), ("sell", {**single, "direction": "sell"})]:
        yield "equity-" + name, "equity", payload
    for resolution in ["daily", "3d", "weekly", "monthly"]:
        yield "equity-resolution-" + resolution, "equity", {**single, "resolution": resolution}
    for page in [1, 2]:
        yield f"trades-page{page}", "trades", {**single, "page": page, "page_size": 10}
    yield "context-single", "context", {"symbol": "510300.SS"}
    for index, query in enumerate(["", "510300", "沪深", "hk", "SPY", "%", "_", "不存在"]):
        yield f"lookup-{index}", "lookup", {"query": query, "limit": 8}
    for name, extra in [("default", {}), ("range", {"start": "2024-01-01", "end": "2024-12-31"}), ("limit1", {"limit": 1})]:
        yield "batch-" + name, "batch", {"symbol": "510300.SS", "interval": "1d", "signal_requests": [{"signal_key": "ema_cross_20_100"}], "limit": 2500, **extra}
    yield "batch-custom", "batch", {"symbol": "510300.SS", "interval": "1d", "signal_requests": [{"signal_key": "ema_cross_20_100", "parameters": {"fast_span": 10, "slow_span": 60}}], "limit": 100}

    from strategy_studio.domains.signals.definitions import DEFAULT_SIGNAL_KEYS
    base = {"symbol": "510300.SS", "interval": "1d", "signal_requests": [{"signal_key": "ema_cross_20_100"}], "limit": 2500}
    for name, extra in [
        ("all-signals", {"signal_requests": [{"signal_key": key} for key in DEFAULT_SIGNAL_KEYS]}),
        ("mixed", {"signal_requests": [{"signal_key": "ema_cross_20_100", "parameters": {"fast_span": 10, "slow_span": 60}}, {"signal_key": "ema_cross_20_100"}]}),
        ("long", {"limit": 12000}), ("start", {"start": "2024-01-01"}), ("end", {"end": "2020-01-01"}),
        ("empty", {"start": "2099-01-01"}), ("reversed", {"start": "2025-01-01", "end": "2024-01-01"}),
        ("bad-date", {"start": "bad"}), ("bad-provider", {"provider_key": "missing"}),
        ("bad-adjustment", {"adjustment_kind": "missing"}), ("bad-interval", {"interval": "1m"}),
        ("bad-signal", {"signal_requests": [{"signal_key": "missing"}]}),
        ("no-signals", {"signal_requests": []}),
    ]:
        yield "batch-" + name, "batch", {**base, **extra}


def difference(left, right, path="$"):
    if isinstance(left, dict) and isinstance(right, dict):
        if left.keys() != right.keys():
            return f"{path}: keys {left.keys() ^ right.keys()}"
        return next((diff for key in left if (diff := difference(left[key], right[key], f"{path}.{key}"))), None)
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return f"{path}: lengths {len(left)} != {len(right)}"
        return next((diff for i, (a, b) in enumerate(zip(left, right)) if (diff := difference(a, b, f"{path}[{i}]"))), None)
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return None if math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-8) else f"{path}: {left} != {right}"
    return None if left == right else f"{path}: {left!r} != {right!r}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--prefix", default="")
    args = parser.parse_args()
    from sqlalchemy import event
    from strategy_studio.core.runtime_config import load_and_activate_default_runtime_config
    load_and_activate_default_runtime_config(None)
    from strategy_studio.persistence.session import get_engine
    from strategy_studio.domains.signals.query_api import fetch_signal_segment_search, fetch_signal_segment_equity, fetch_signal_segment_trades
    from strategy_studio.domains.signals.service import fetch_signal_batch
    from strategy_studio.domains.signals.query_cache import invalidate_recent_segments_dataset_cache
    from strategy_studio.api.routes.market_data import get_kline_context
    from strategy_studio.domains.market_data.service import fetch_instrument_search
    from strategy_studio.api.schemas import SignalSegmentQueryModel, SignalSegmentEquityQueryModel
    handlers = {"search": fetch_signal_segment_search, "equity": fetch_signal_segment_equity, "trades": fetch_signal_segment_trades}
    sql = []
    @event.listens_for(get_engine(), "after_cursor_execute")
    def after(conn, cursor, statement, parameters, context, executemany):
        sql.append(max(0, cursor.rowcount))
    baseline = json.loads(args.compare.read_text(encoding="utf-8")) if args.compare else {}
    results = {}
    failures = []
    invalidate_recent_segments_dataset_cache()
    for name, kind, payload in query_cases():
        if not name.startswith(args.prefix):
            continue
        if name.endswith("cold"):
            invalidate_recent_segments_dataset_cache()
        sql.clear()
        started = time.perf_counter()
        try:
            if kind in handlers:
                model = SignalSegmentEquityQueryModel if kind == "equity" else SignalSegmentQueryModel
                result = handlers[kind](model(**payload).model_dump(exclude_none=True))
            else:
                result = {"context": get_kline_context, "batch": fetch_signal_batch, "lookup": fetch_instrument_search}[kind](**payload)
            result = json.loads(json.dumps(result, ensure_ascii=False, default=str))
        except (ValueError, KeyError) as error:
            result = {"error_type": type(error).__name__, "error": str(error)}
        entry = {"ms": round((time.perf_counter() - started) * 1000, 2), "sql_count": len(sql), "sql_rows": sum(sql), "payload": payload, "result": result}
        results[name] = entry
        expected = baseline.get(name, {}).get("result")
        if kind == "context" and expected and "instruments" in expected:
            expected = {"chart_summary": expected["chart_summary"]}
        if kind == "lookup" and "context-single" in baseline:
            needle = payload["query"].strip().lower()
            expected = [item for item in baseline["context-single"]["result"]["instruments"]
                        if any(needle in str(item.get(field) or "").lower() for field in ("symbol", "name", "exchange"))][:payload["limit"]]
        if isinstance(expected, dict) and "data_version" in expected and "data_version" in result:
            expected = {**expected, "data_version": result["data_version"]}
        diff = difference(expected, result) if expected is not None else None
        if diff:
            failures.append((name, diff))
        print(json.dumps({"case": name, **{k: entry[k] for k in ("ms", "sql_count", "sql_rows")}, "before_ms": baseline.get(name, {}).get("ms"), "difference": diff}, ensure_ascii=False), flush=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
    if failures:
        raise SystemExit(f"{len(failures)} 个结果不一致，见上方字段路径")


if __name__ == "__main__":
    main()
