"""业务路由的惰性导出。"""

from importlib import import_module

from strategy_studio.modules.manifest import MODULES

__all__ = ["runtime_router", *(f"{module_id}_router" for module_id in MODULES)]


def __getattr__(name: str):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return import_module(f".{name.removesuffix('_router')}", __name__).router
