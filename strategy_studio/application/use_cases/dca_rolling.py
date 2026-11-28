"""定投滚动研究：计时规划、只读快照缓存、逐起点进度与取消。"""
from collections import OrderedDict
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from hashlib import sha256
import json
from threading import BoundedSemaphore, Event, Lock, RLock

from strategy_studio.domains.dca.rolling import MODEL_VERSION, AUTO_BUDGET_MS, estimate_rolling, iterate_rolling
from strategy_studio.domains.dca.engine import DcaSettings
from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule
from strategy_studio.persistence.repositories.smart_dca import load_dca_rolling_prices
from strategy_studio.persistence.session import open_session

_CACHE = OrderedDict()
_PLANS = OrderedDict()
_LOCK = RLock()
_CAPACITY = 8
_SLOT = BoundedSemaphore(1)


def _put(cache, key, value):
    with _LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > _CAPACITY:
            cache.popitem(last=False)


def _prepare(symbol, parameters):
    symbol = symbol.strip().upper()
    if not symbol:
        raise ValueError("请选择研究合约。")
    # 在访问数据库前校验，与现有定投参数使用同一套规则。
    DcaSettings(start_date=datetime.now().date(), end_date=datetime.now().date(), **parameters)
    with open_session() as session:
        settings, prices = load_dca_rolling_prices(session, symbol, parameters)
    rule = resolve_buy_order_rule(symbol, prices["asset_type"])
    identity = {"model": MODEL_VERSION, "parameters": asdict(settings), "symbol": symbol,
        "target": prices["target"], "reference": prices["reference"], "actions": prices["corporate_actions"],
        "volumes": sorted((str(day), volume) for day, volume in prices["volumes"].items()),
        "rule": rule.as_dict(), "currency": prices["currency"]}
    fingerprint = sha256(json.dumps(identity, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()
    with _LOCK:
        plan = _PLANS.get(fingerprint)
    if plan is None:
        plan = estimate_rolling(prices, settings, rule)
        _put(_PLANS, fingerprint, plan)
    dates = [day for day, _ in prices["target"]]
    metadata = {"symbol": symbol, "currency": prices["currency"], "model_version": MODEL_VERSION,
        "fingerprint": fingerprint, "parameters": {key: value for key, value in asdict(settings).items() if key not in ("start_date", "end_date")},
        "data_start_date": min(dates).isoformat() if dates else None,
        "data_end_date": max(dates).isoformat() if dates else None, "bar_count": len(dates),
        "auto_budget_ms": AUTO_BUDGET_MS, "order_rule": rule.as_dict()}
    return metadata, plan, prices, settings, rule


def get_dca_rolling_context(*, symbol, **parameters):
    metadata, plan, _, _, _ = _prepare(symbol, parameters)
    with _LOCK:
        cached = _CACHE.get(metadata["fingerprint"])
    return {**metadata, **plan, "result": {**cached, "cached": True} if cached else None}


class _CancellableEvents:
    """断流立即通知计算取消，安全关闭生成器并等待子进程回收后释放槽位。"""
    def __init__(self, iterator, stopped=None):
        self.iterator = iterator
        self.stopped = stopped if stopped is not None else Event()
        self.advancing = Lock()

    def __iter__(self):
        return self

    def __next__(self):
        with self.advancing:
            if self.stopped.is_set():
                self.iterator.close()
                raise StopIteration
            event = next(self.iterator)
            if self.stopped.is_set():
                self.iterator.close()
                raise StopIteration
            return event

    def close(self):
        self.stopped.set()
        if self.advancing.acquire(blocking=False):
            try:
                self.iterator.close()
            finally:
                self.advancing.release()


def stream_dca_rolling(*, symbol, fingerprint, automatic=False, wait_for_slot=False, **parameters):
    metadata, plan, prices, settings, rule = _prepare(symbol, parameters)
    if fingerprint != metadata["fingerprint"]:
        raise ValueError("行情、交易规则或研究参数已变化，请重新读取研究范围。")
    if plan["status"] != "ready":
        raise ValueError(plan["reason"])
    with _LOCK:
        cached = _CACHE.get(fingerprint)
    if automatic and not plan["auto_allowed"] and cached is None:
        raise ValueError("本次研究预计耗时较长，请点击开始计算。")

    stopped = Event()

    def events():
        if cached is not None:
            yield {"type": "result", "data": {**cached, "cached": True}}
            return
        acquired = _SLOT.acquire(blocking=False)
        while not acquired and wait_for_slot and not stopped.is_set():
            acquired = _SLOT.acquire(timeout=0.5)
        if stopped.is_set():
            if acquired:
                _SLOT.release()
            return
        if not acquired:
            yield {"type": "error", "message": "已有滚动研究正在计算，请稍后重试。"}
            return
        try:
            with closing(iterate_rolling(prices, settings, rule, cancelled=stopped)) as calculations:
                for event in calculations:
                    if event["type"] == "result":
                        data = {**metadata, **event["data"], "cached": False,
                                "computed_at": datetime.now(timezone.utc).isoformat()}
                        if stopped.is_set():
                            return
                        _put(_CACHE, fingerprint, data)
                        event = {"type": "result", "data": data}
                    yield event
        finally:
            _SLOT.release()
    return _CancellableEvents(events(), stopped)
