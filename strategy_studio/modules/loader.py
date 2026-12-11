"""惰性路由加载与模块禁用诊断。"""

from importlib import import_module
import re

from fastapi import APIRouter
from starlette.responses import JSONResponse
from starlette.routing import compile_path
from starlette.types import ASGIApp, Receive, Scope, Send

from .context import override_module_graph
from .manifest import MODULES, PROFILES
from .resolver import ResolvedModuleGraph


def load_routers_for_graph(graph: ResolvedModuleGraph) -> list[APIRouter]:
    routers = []
    for module_id in graph.resolved_modules:
        path, name = MODULES[module_id].router_import_path.split(":")
        routers.extend(getattr(import_module(path), name)())
    return routers


class DisabledModuleMiddleware:
    def __init__(self, app: ASGIApp, graph: ResolvedModuleGraph) -> None:
        self.app = app
        self.graph = graph
        prefixes = sorted(
            ((prefix, module.id) for module in MODULES.values() for prefix in module.api_prefixes),
            key=lambda entry: len(entry[0]), reverse=True,
        )
        self.owners = []
        for prefix, module_id in prefixes:
            if prefix.endswith("*"):
                pattern = compile_path(prefix[:-1])[0].pattern.removesuffix("$")
            else:
                pattern = compile_path(prefix)[0].pattern.removesuffix("$") + r"(?:/|$)"
            self.owners.append((re.compile(pattern), module_id))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            for pattern, module_id in self.owners:
                if not pattern.match(scope["path"]):
                    continue
                if self.graph.is_enabled(module_id):
                    break
                module = MODULES[module_id]
                modules = ",".join((*self.graph.requested_modules, module_id))
                profiles = [profile.id for profile in PROFILES.values()
                            if profile.id != "full" and module_id in profile.explicit_modules]
                suggestions = " / ".join([*profiles, "full"])
                response = JSONResponse({
                    "detail": f"模块 [{module_id}]（{module.name}）当前未启用。请在启动脚本中将 {module_id} "
                              f"加入 STRATEGY_STUDIO_MODULES 或切换至包含该模块的预设（{suggestions}）后重启。",
                    "code": "MODULE_DISABLED",
                    "module_id": module_id,
                    "module_name": module.name,
                    "active_profile": self.graph.profile,
                    "enabled_modules": list(self.graph.resolved_modules),
                    "enable_hint": f"start.bat --modules {modules}",
                }, status_code=503, headers={
                    "X-Strategy-Studio-Module-Disabled": module_id, "Cache-Control": "no-store",
                })
                await response(scope, receive, send)
                return
        with override_module_graph(self.graph):
            await self.app(scope, receive, send)
