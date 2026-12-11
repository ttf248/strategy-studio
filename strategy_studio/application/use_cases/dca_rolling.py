"""定投滚动研究：计时规划、只读快照缓存、逐起点进度与取消。"""
from collections import OrderedDict
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock, RLock

from decimal import Decimal
from strategy_studio.domains.dca.rolling import MODEL_VERSION, AUTO_BUDGET_MS, estimate_rolling, iterate_rolling
from strategy_studio.domains.dca.engine import DcaOpeningInput, DcaSettings
from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule
from strategy_studio.persistence.repositories.smart_dca import load_dca_rolling_prices
from strategy_studio.persistence.session import open_session

_CACHE = OrderedDict()
_PLANS = OrderedDict()
_LOCK = RLock()
_CAPACITY = 8
_DISK_CACHE_LIMIT = 128
_DISK_CACHE_DIR = Path(__file__).resolve().parents[3] / "data" / "cache" / "dca_rolling"
_SLOT = BoundedSemaphore(1)


def _disk_cache_path(fingerprint: str) -> Path:
    return _DISK_CACHE_DIR / f"{fingerprint}.json.gz"


def _load_cached(fingerprint: str):
    with _LOCK:
        cached = _CACHE.get(fingerprint)
    if cached is not None:
        return cached
    path = _disk_cache_path(fingerprint)
    if not path.is_file():
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict) and data.get("fingerprint") == fingerprint and data.get("model_version") == MODEL_VERSION:
            _put(_CACHE, fingerprint, data)
            return data
    except (OSError, ValueError, TypeError):
        return None
    return None


def _save_disk_cache(fingerprint: str, data: dict) -> None:
    try:
        _DISK_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        target = _disk_cache_path(fingerprint)
        tmp = target.with_suffix(".gz.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, allow_nan=False)
        os.replace(tmp, target)
        files = sorted(_DISK_CACHE_DIR.glob("*.json.gz"), key=lambda item: item.stat().st_mtime, reverse=True)
        for stale in files[_DISK_CACHE_LIMIT:]:
            try:
                stale.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _put(cache, key, value):
    with _LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > _CAPACITY:
            cache.popitem(last=False)


_OPENING_KEYS = ("opening_amount", "opening_return_pct", "opening_cost", "opening_units")


def _extract_opening(parameters):
    raw = {key: parameters.pop(key, None) for key in _OPENING_KEYS}
    if raw["opening_amount"] is not None:
        return DcaOpeningInput(
            holding_amount=Decimal(str(raw["opening_amount"])),
            holding_return_pct=Decimal(str(raw["opening_return_pct"])),
        )
    if raw["opening_cost"] is not None:
        return DcaOpeningInput(
            cost=Decimal(str(raw["opening_cost"])),
            units=Decimal(str(raw["opening_units"])),
        )
    return None


def _prepare(symbol, parameters):
    symbol = symbol.strip().upper()
    if not symbol:
        raise ValueError("请选择研究合约。")
    params = dict(parameters)
    start_step = params.pop("start_step", "daily")
    if start_step not in ("daily", "weekly"):
        raise ValueError("滚动起点抽样步长仅支持 daily 或 weekly。")
    opening_input = _extract_opening(params)
    # 在访问数据库前校验，与现有定投参数使用同一套规则。
    DcaSettings(start_date=datetime.now().date(), end_date=datetime.now().date(), **params)
    with open_session() as session:
        settings, prices = load_dca_rolling_prices(session, symbol, params)
    rule = resolve_buy_order_rule(symbol, prices["asset_type"])
    opening_identity = asdict(opening_input) if opening_input is not None else None
    identity = {"model": MODEL_VERSION, "start_step": start_step, "parameters": asdict(settings), "opening": opening_identity, "symbol": symbol,
        "target": prices["target"], "reference": prices["reference"], "actions": prices["corporate_actions"],
        "volumes": sorted((str(day), volume) for day, volume in prices["volumes"].items()),
        "rule": rule.as_dict(), "currency": prices["currency"]}
    fingerprint = sha256(json.dumps(identity, sort_keys=True, default=str, allow_nan=False).encode()).hexdigest()
    cached = _load_cached(fingerprint)
    with _LOCK:
        plan = _PLANS.get(fingerprint)
    if plan is None:
        if cached is not None:
            plan = {
                "status": "ready",
                "eligible_starts": cached.get("eligible_starts", 0),
                "estimated_ms": 0,
                "auto_allowed": True,
                "pilot_ms": 0,
                "reason": None,
                "account_groups": cached.get("account_groups"),
                "workers": cached.get("workers"),
            }
        else:
            plan = estimate_rolling(prices, settings, rule, opening_input=opening_input, start_step=start_step)
        _put(_PLANS, fingerprint, plan)
    dates = [day for day, _ in prices["target"]]
    metadata = {"symbol": symbol, "currency": prices["currency"], "model_version": MODEL_VERSION,
        "start_step": start_step,
        "fingerprint": fingerprint,
        "parameters": {key: value for key, value in asdict(settings).items() if key not in ("start_date", "end_date")},
        "opening": {k: float(v) if v is not None else None for k, v in opening_identity.items()} if opening_identity else None,
        "data_start_date": min(dates).isoformat() if dates else None,
        "data_end_date": max(dates).isoformat() if dates else None, "bar_count": len(dates),
        "auto_budget_ms": AUTO_BUDGET_MS, "order_rule": rule.as_dict()}
    return metadata, plan, prices, settings, rule, opening_input


def get_dca_rolling_context(*, symbol, **parameters):
    metadata, plan, _, _, _, _ = _prepare(symbol, parameters)
    cached = _load_cached(metadata["fingerprint"])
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
    metadata, plan, prices, settings, rule, opening_input = _prepare(symbol, parameters)
    if fingerprint != metadata["fingerprint"]:
        raise ValueError("行情、交易规则或研究参数已变化，请重新读取研究范围。")
    if plan["status"] != "ready":
        raise ValueError(plan["reason"])
    cached = _load_cached(fingerprint)
    if automatic and not plan["auto_allowed"] and cached is None:
        raise ValueError("本次研究预计耗时较长，请点击开始计算。")

    stopped = Event()
    start_step = metadata.get("start_step", "daily")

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
            with closing(iterate_rolling(prices, settings, rule, cancelled=stopped, opening_input=opening_input, start_step=start_step)) as calculations:
                for event in calculations:
                    if event["type"] == "result":
                        data = {**metadata, **event["data"], "cached": False,
                                "computed_at": datetime.now(timezone.utc).isoformat()}
                        if stopped.is_set():
                            return
                        _put(_CACHE, fingerprint, data)
                        _save_disk_cache(fingerprint, data)
                        event = {"type": "result", "data": data}
                    yield event
        finally:
            _SLOT.release()
    return _CancellableEvents(events(), stopped)
