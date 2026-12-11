"""解析启动意图、强依赖闭包和运行时能力契约。"""

from collections.abc import Sequence
from dataclasses import dataclass
from difflib import get_close_matches

from .manifest import MODULES, PROFILES, WORKER_QUEUES, ModuleId, ModuleLoadMode, WorkerQueueKind


class ModuleConfigError(ValueError):
    """模块配置无效。"""


@dataclass(frozen=True)
class ModulesRuntimeConfig:
    profile: str | None = None
    enabled: tuple[str, ...] = ()
    nav_show_dependencies: bool = False
    start_dependency_workers: bool | None = None


@dataclass(frozen=True)
class ResolvedModuleEntry:
    id: ModuleId
    load_mode: ModuleLoadMode
    required_by: tuple[ModuleId, ...] = ()


@dataclass(frozen=True)
class ResolvedModuleGraph:
    profile: str
    profile_label: str
    requested_modules: tuple[ModuleId, ...]
    resolved_modules: tuple[ModuleId, ...]
    entries: dict[ModuleId, ResolvedModuleEntry]
    disabled_modules: tuple[ModuleId, ...]
    nav_show_dependencies: bool
    default_route: str
    enabled_worker_queues: tuple[WorkerQueueKind, ...]
    enable_dca_pool_worker: bool
    start_dependency_workers: bool = False

    def is_enabled(self, module_id: str) -> bool:
        return module_id in self.entries

    def is_explicit(self, module_id: str) -> bool:
        return module_id in self.requested_modules

    def to_capabilities_payload(self) -> dict[str, object]:
        navigation = []
        for module_id in self.resolved_modules:
            nav = MODULES[module_id].nav
            if nav is not None:
                navigation.append({
                    "module_id": module_id, "key": nav.key, "label": nav.label, "icon": nav.icon,
                    "order": nav.order, "load_mode": self.entries[module_id].load_mode,
                    "visible_in_topbar": self.is_explicit(module_id) or self.nav_show_dependencies,
                    "route_prefixes": list(nav.route_prefixes),
                })
        return {
            "schema_version": 1, "profile": self.profile, "profile_label": self.profile_label,
            "default_route": self.default_route, "nav_show_dependencies": self.nav_show_dependencies,
            "requested_modules": list(self.requested_modules), "enabled_modules": list(self.resolved_modules),
            "disabled_modules": list(self.disabled_modules),
            "modules": {
                module_id: {
                    "enabled": True, "load_mode": entry.load_mode, "required_by": list(entry.required_by),
                    "name": MODULES[module_id].name,
                }
                for module_id, entry in self.entries.items()
            },
            "workers": {
                "work_pool_queues": list(self.enabled_worker_queues),
                "dca_pool_worker": self.enable_dca_pool_worker,
            },
            "navigation": sorted(navigation, key=lambda item: item["order"]),
            "allowed_route_prefixes": [
                route for module_id in self.resolved_modules for route in MODULES[module_id].allowed_routes
            ],
        }


def _unknown(label: str, value: str, options: Sequence[str]) -> ModuleConfigError:
    matches = get_close_matches(value, options, n=1)
    suggestion = f"，是否指 '{matches[0]}'" if matches else ""
    return ModuleConfigError(f"未知{label} '{value}'{suggestion}？可选：{', '.join(options)}")


def _normalize_modules(values: str | Sequence[str]) -> tuple[ModuleId, ...]:
    values = values.split(",") if isinstance(values, str) else values
    aliases = {"pool": "symbols", "kline": "market_data"}
    normalized = {}
    for value in values:
        key = value.strip().lower().replace("-", "_")
        key = aliases.get(key, key)
        if not key:
            continue
        if key not in MODULES:
            raise _unknown("模块", key, tuple(MODULES))
        normalized[key] = None
    if not normalized:
        raise ModuleConfigError("至少需启用一个业务模块")
    return tuple(normalized)


def resolve_module_graph(
    config: ModulesRuntimeConfig | None = None, *,
    cli_profile: str | None = None, cli_modules: str | Sequence[str] | None = None,
    cli_nav_show_dependencies: bool | None = None,
) -> ResolvedModuleGraph:
    config = config or ModulesRuntimeConfig()
    if cli_profile is not None and cli_modules is not None:
        raise ModuleConfigError("--profile 与 --modules 互斥")

    profile = None
    if cli_modules is not None and cli_modules != "":
        requested = _normalize_modules(cli_modules)
    elif cli_profile is None and cli_modules is None and config.enabled:
        requested = _normalize_modules(config.enabled)
    else:
        profile_id = (cli_profile or (config.profile if cli_modules is None else None) or "full").strip().lower().replace("_", "-")
        profile = PROFILES.get(profile_id)
        if profile is None:
            raise _unknown("预设", profile_id, tuple(PROFILES))
        requested = profile.explicit_modules

    closure: dict[ModuleId, None] = {}
    visiting: set[ModuleId] = set()
    required_by: dict[ModuleId, list[ModuleId]] = {}

    def visit(module_id: ModuleId) -> None:
        if module_id in visiting:
            raise ModuleConfigError(f"模块依赖存在环：{module_id}")
        if module_id in closure:
            return
        visiting.add(module_id)
        for dependency in MODULES[module_id].requires:
            required_by.setdefault(dependency, []).append(module_id)
            visit(dependency)
        visiting.remove(module_id)
        closure[module_id] = None

    for module_id in requested:
        visit(module_id)

    # 从闭包中依次取出已满足全部强依赖的节点，保留声明顺序。
    entries = {}
    pending = dict.fromkeys(closure)
    while pending:
        ready = [module_id for module_id in pending if all(dep in entries for dep in MODULES[module_id].requires)]
        for module_id in ready:
            explicit = module_id in requested
            entries[module_id] = ResolvedModuleEntry(
                module_id, "explicit" if explicit else "dependency",
                () if explicit else tuple(sorted(required_by[module_id], key=tuple(MODULES).index)),
            )
            del pending[module_id]

    dependency_workers = config.start_dependency_workers
    if dependency_workers is None:
        dependency_workers = profile.start_dependency_workers if profile else False
    worker_modules = entries if dependency_workers else requested
    queues = {queue for module_id in worker_modules for queue in MODULES[module_id].worker_queues}
    explicit_navigation = [MODULES[module_id].nav for module_id in requested if MODULES[module_id].nav is not None]
    if profile:
        default_route = profile.default_route
    elif explicit_navigation:
        default_route = min(explicit_navigation, key=lambda item: item.order).key
    else:
        default_route = "/market-data/kline" if "market_data" in entries else "/runtime-status"
    return ResolvedModuleGraph(
        profile=profile.id if profile else "custom", profile_label=profile.name if profile else "自定义组合",
        requested_modules=requested, resolved_modules=tuple(entries), entries=entries,
        disabled_modules=tuple(module_id for module_id in MODULES if module_id not in entries),
        nav_show_dependencies=(config.nav_show_dependencies if cli_nav_show_dependencies is None else cli_nav_show_dependencies),
        default_route=default_route, enabled_worker_queues=tuple(queue for queue in WORKER_QUEUES if queue in queues),
        enable_dca_pool_worker=any(MODULES[module_id].uses_dca_pool_worker for module_id in entries),
        start_dependency_workers=dependency_workers,
    )
