"""滚动定投性能测量；支持合成样本或只读本地合约，不属于 CLI 性能基线。"""
import argparse
from datetime import date, timedelta
import json
from hashlib import sha256
from pathlib import Path
import platform
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from strategy_studio.domains.dca.rolling import estimate_rolling, iterate_rolling
from strategy_studio.domains.dca.engine import DcaSettings
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule, resolve_buy_order_rule


def measure(size, workers=None):
    dates, day = [], date(2000, 1, 3)
    while len(dates) < size + 300:
        if day.weekday() < 5:
            dates.append(day)
        day += timedelta(days=1)
    prices = {"target": [(day, 100 + index * .03) for index, day in enumerate(dates[300:])],
        "reference": [(day, 100 + index * .02) for index, day in enumerate(dates)],
        "corporate_actions": [], "volumes": {day: 1000000 for day in dates}, "currency": "USD"}
    rule = BuyOrderRule("US", 1, 1, None, "deterministic benchmark", "")
    settings = DcaSettings(dates[300], dates[-1])
    return measure_prices(prices, settings, rule, workers)


def measure_prices(prices, settings, rule, workers=None):
    planning = perf_counter()
    plan = estimate_rolling(prices, settings, rule)
    context_ms = round((perf_counter() - planning) * 1000)
    begun = perf_counter()
    last = None
    for event in iterate_rolling(prices, settings, rule, workers=workers):
        last = event
    data = last["data"]
    statistics = {key: value for key, value in data.items() if key not in ("elapsed_ms", "model_version", "workers", "account_groups")}
    return {"bars": len(prices["target"]), **plan, "actual_ms": round((perf_counter() - begun) * 1000),
        "context_ms": context_ms, "workers": data["workers"], "account_groups": data["account_groups"],
        "max_months": data["max_months"], "strategies": 4,
        "result_digest": sha256(json.dumps(statistics, sort_keys=True, ensure_ascii=False).encode()).hexdigest()}


def measure_symbol(symbol, config, workers=None):
    from strategy_studio.core.runtime_config import load_and_activate_runtime_config
    from strategy_studio.persistence.repositories.smart_dca import load_dca_rolling_prices
    from strategy_studio.persistence.session import open_session
    load_and_activate_runtime_config(config)
    with open_session() as session:
        settings, prices = load_dca_rolling_prices(session, symbol, {})
    rule = resolve_buy_order_rule(symbol, prices["asset_type"])
    return {"symbol": symbol, **measure_prices(prices, settings, rule, workers)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    samples = parser.add_mutually_exclusive_group()
    samples.add_argument("--bars", type=int, nargs="+")
    samples.add_argument("--symbol", help="只读完整本地合约，配合 --config")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3, 4), help="实验时固定进程数，默认按工作量自动选择")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    sizes = args.bars or [300, 400, 800]
    if any(size < 300 or size > 10000 for size in sizes):
        parser.error("计时样本需为 300 至 10000 根日线。")
    if args.symbol and args.config is None:
        parser.error("真实合约测量必须提供 --config。")
    if args.config is not None and not args.symbol:
        parser.error("--config 仅用于 --symbol 真实合约测量。")
    payload = {"python": platform.python_version(), "platform": platform.platform(), "results": []}
    for sample in ([args.symbol] if args.symbol else sizes):
        row = measure_symbol(sample.strip().upper(), args.config, args.workers) if args.symbol else measure(sample, args.workers)
        payload["results"].append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
