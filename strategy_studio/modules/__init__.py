"""按需加载的模块配置与运行时接口。"""

from .context import (
    ModuleDisabledError, activate_module_graph, get_active_module_graph, is_module_enabled,
    is_worker_queue_enabled, override_module_graph, require_module,
)
from .manifest import ModuleId
from .resolver import ModuleConfigError, ModulesRuntimeConfig, ResolvedModuleGraph, resolve_module_graph

__all__ = [
    "ModuleDisabledError", "activate_module_graph", "get_active_module_graph", "is_module_enabled",
    "is_worker_queue_enabled", "override_module_graph", "require_module", "ModuleId",
    "ModuleConfigError", "ModulesRuntimeConfig", "ResolvedModuleGraph", "resolve_module_graph",
]
