"""CLI 取消事件注册表与锁的唯一所有者。"""
from __future__ import annotations

import threading

_CANCEL_REGISTRY: dict[str, threading.Event] = {}

_CANCEL_REGISTRY_LOCK = threading.Lock()

def _register_cancel_event(run_key: str) -> threading.Event:
    """把 ``run_key`` 对应的 ``threading.Event`` 注册到全局表，返回 event。

    同一个 run_key 第二次注册时复用旧 event（避免重复注册覆盖导致
    set 状态丢失）；调 ``_unregister_cancel_event(run_key)`` 清理。
    """

    with _CANCEL_REGISTRY_LOCK:
        existing = _CANCEL_REGISTRY.get(run_key)
        if existing is not None:
            return existing
        event = threading.Event()
        _CANCEL_REGISTRY[run_key] = event
        return event

def _unregister_cancel_event(run_key: str) -> None:
    with _CANCEL_REGISTRY_LOCK:
        _CANCEL_REGISTRY.pop(run_key, None)

def _trigger_cancel_for_run(run_key: str) -> bool:
    """把 ``run_key`` 对应 event set 起来，让 fast_persist / in_memory 立刻短路。

    由 ``_cancel_active_jobs_for_run`` 在 run 收口时调用；返回 True
    表示有注册过的 event 并已 set，False 表示该 run 没用内存通道。
    """

    with _CANCEL_REGISTRY_LOCK:
        event = _CANCEL_REGISTRY.get(run_key)
    if event is None:
        return False
    event.set()
    return True
