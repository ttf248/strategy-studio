"""模块运行时上下文与跨域守卫。"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache

from .manifest import ModuleId, WorkerQueueKind
from .resolver import ResolvedModuleGraph, resolve_module_graph

_active_graph: ResolvedModuleGraph | None = None
_override: ContextVar[ResolvedModuleGraph | None] = ContextVar("module_graph_override", default=None)


class ModuleDisabledError(ValueError):
    def __init__(self, module_id: ModuleId, feature: str = "") -> None:
        self.module_id = module_id
        self.feature = feature
        super().__init__(f"模块 [{module_id}] 当前未启用" + (f"，无法使用 {feature}" if feature else ""))


def activate_module_graph(graph: ResolvedModuleGraph) -> ResolvedModuleGraph:
    global _active_graph
    _active_graph = graph
    return graph


@cache
def _default_graph() -> ResolvedModuleGraph:
    return resolve_module_graph()


def get_active_module_graph() -> ResolvedModuleGraph:
    return _override.get() or _active_graph or _default_graph()


@contextmanager
def override_module_graph(graph: ResolvedModuleGraph) -> Iterator[None]:
    token = _override.set(graph)
    try:
        yield
    finally:
        _override.reset(token)


def is_module_enabled(module_id: ModuleId) -> bool:
    return get_active_module_graph().is_enabled(module_id)


def is_worker_queue_enabled(queue: WorkerQueueKind) -> bool:
    return queue in get_active_module_graph().enabled_worker_queues


def require_module(module_id: ModuleId, *, feature: str = "") -> None:
    if not is_module_enabled(module_id):
        raise ModuleDisabledError(module_id, feature)
