"""API 共享依赖。

集中 HTTP 层用到的辅助函数（当前主要是 principal 标识），让多个
``routes/*.py`` 共享同一份定义，避免在 ``app.py`` 与每个 routes 文件
里重复 ``_principal_key_or_default`` 这类 helper。

约定：

- ``principal_key_or_default``：单参数无值场景下的统一入口；
- ``resolve_principal_key_or(value)``：调用方已经有一个候选 principal
  （例如来自 query / header / body）时使用，未提供则 fallback 到
  ``resolve_principal_key(None)``。

所有 helper 都是纯函数（无 IO / 无 DB），便于单测 monkeypatch。
"""

from __future__ import annotations

from typing import Final

from fastapi import Depends

from strategy_studio.modules import is_worker_queue_enabled
from strategy_studio.modules.manifest import WorkerQueueKind

from strategy_studio.persistence.principal import resolve_principal_key


def principal_key_or_default() -> str:
    """统一返回当前 principal 标识；HTTP 层用这个而非手写 ``default``。"""

    return resolve_principal_key(None)


# FastAPI Depends 用法：直接传 ``principal_key_or_default``（无括号）。
PRINCIPAL_DEPENDENCY: Final = principal_key_or_default


def resolve_principal_key_or(value: str | None) -> str:
    """调用方已知一个 principal 候选值时使用；空值走默认 resolver。"""

    if value:
        return value
    return resolve_principal_key(None)


__all__ = [
    "principal_key_or_default",
    "resolve_principal_key_or",
    "PRINCIPAL_DEPENDENCY",
]


def require_worker_queue(queue: WorkerQueueKind):
    def check_queue() -> None:
        if not is_worker_queue_enabled(queue):
            module = "market_data" if queue == "market_data" else "backtests"
            raise WorkerDisabledError(queue, module)

    return Depends(check_queue)


class WorkerDisabledError(Exception):
    def __init__(self, queue: WorkerQueueKind, module: str) -> None:
        self.queue = queue
        self.module = module
