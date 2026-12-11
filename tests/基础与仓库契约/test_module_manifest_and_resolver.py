import pytest

from strategy_studio.core.runtime_config import RuntimeConfig
from strategy_studio.modules import ModuleConfigError, ModulesRuntimeConfig, resolve_module_graph
from strategy_studio.modules.manifest import MODULES, PROFILES
from tools.service_processes import resolve_launcher_modules


@pytest.mark.parametrize(("profile", "queues", "dca"), [
    ("full", ("market_data", "backtest"), True),
    ("dca-only", (), True),
    ("signal-research", ("market_data",), False),
    ("market-only", ("market_data",), False),
    ("backtest-lab", ("market_data", "backtest"), False),
    ("report-viewer", (), False),
    ("ops-only", (), False),
])
def test_profiles_are_complete_and_topologically_sorted(profile, queues, dca):
    graph = resolve_module_graph(cli_profile=profile)
    descriptor = PROFILES[profile]
    assert graph.requested_modules == descriptor.explicit_modules
    assert graph.default_route == descriptor.default_route
    assert graph.enabled_worker_queues == queues
    assert graph.enable_dca_pool_worker is dca
    assert set(graph.resolved_modules).isdisjoint(graph.disabled_modules)
    assert set(graph.resolved_modules) | set(graph.disabled_modules) == set(MODULES)
    visited = set()
    for module_id in graph.resolved_modules:
        assert set(MODULES[module_id].requires) <= visited
        visited.add(module_id)


def test_priority_normalization_and_diagnostics(monkeypatch):
    config = ModulesRuntimeConfig(profile="report-viewer", enabled=("backtests",))
    assert resolve_module_graph(config).requested_modules == ("backtests",)
    assert resolve_module_graph(config, cli_profile="OPS_ONLY").profile == "ops-only"
    graph = resolve_module_graph(config, cli_modules=" DCA, market-data, dca, pool, kline")
    assert graph.requested_modules == ("dca", "market_data", "symbols")
    assert graph.default_route == "/dca-pools"
    assert resolve_module_graph(config, cli_modules="").profile == "full"
    assert resolve_module_graph(cli_modules="indicators").default_route == "/market-data/kline"
    assert resolve_module_graph(cli_modules="symbols").default_route == "/runtime-status"
    with pytest.raises(ModuleConfigError, match="sigals.*signals"):
        resolve_module_graph(cli_modules="sigals")
    with pytest.raises(ModuleConfigError, match="至少"):
        resolve_module_graph(cli_modules=" , ")
    with pytest.raises(ModuleConfigError, match="互斥"):
        resolve_module_graph(cli_profile="full", cli_modules="dca")
    runtime = RuntimeConfig(modules=config)
    monkeypatch.setenv("STRATEGY_STUDIO_MODULES", "dca")
    monkeypatch.setenv("STRATEGY_STUDIO_PROFILE", "full")
    monkeypatch.setenv("STRATEGY_STUDIO_NAV_SHOW_DEPS", "1")
    assert resolve_launcher_modules(runtime).requested_modules == ("dca",)
    assert resolve_launcher_modules(runtime).nav_show_dependencies
    assert resolve_launcher_modules(runtime, "ops-only", cli_nav_show_deps=False).profile == "ops-only"
    assert not resolve_launcher_modules(runtime, "ops-only", cli_nav_show_deps=False).nav_show_dependencies


def test_capabilities_payload_and_dependency_workers():
    graph = resolve_module_graph(ModulesRuntimeConfig(profile="dca-only", start_dependency_workers=True))
    payload = graph.to_capabilities_payload()
    assert payload["schema_version"] == 1
    assert payload["enabled_modules"] == ["symbols", "market_data", "dca"]
    assert payload["modules"]["symbols"]["required_by"] == ["market_data", "dca"]
    assert payload["workers"] == {"work_pool_queues": ["market_data"], "dca_pool_worker": True}
    assert [item["key"] for item in payload["navigation"] if item["visible_in_topbar"]] == ["/dca-pools"]
    assert "/market-data/kline" in payload["allowed_route_prefixes"]
