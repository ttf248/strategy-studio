"""Strategy Studio 业务模块、导航与预设的静态注册表。"""

from dataclasses import dataclass
from typing import Literal

ModuleId = Literal[
    "symbols", "market_data", "macro_data", "indicators", "signals", "dca",
    "strategies", "backtests", "reports", "dashboard", "platform_ops",
]
ModuleLayer = Literal["base", "extension", "domain", "aggregator", "ops"]
ModuleLoadMode = Literal["explicit", "dependency"]
WorkerQueueKind = Literal["market_data", "backtest"]
WORKER_QUEUES: tuple[WorkerQueueKind, ...] = ("market_data", "backtest")


@dataclass(frozen=True)
class NavDescriptor:
    key: str
    label: str
    icon: str
    order: int
    route_prefixes: tuple[str, ...]


@dataclass(frozen=True)
class ModuleDescriptor:
    id: ModuleId
    name: str
    description: str
    layer: ModuleLayer
    requires: tuple[ModuleId, ...] = ()
    optional_peers: tuple[ModuleId, ...] = ()
    router_import_path: str = ""
    worker_queues: tuple[WorkerQueueKind, ...] = ()
    uses_dca_pool_worker: bool = False
    nav: NavDescriptor | None = None
    allowed_routes: tuple[str, ...] = ()
    api_prefixes: tuple[str, ...] = ()
    cli_task_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProfileDescriptor:
    id: str
    name: str
    description: str
    explicit_modules: tuple[ModuleId, ...]
    default_route: str
    start_dependency_workers: bool = False


def _module(
    module_id: ModuleId, name: str, description: str, layer: ModuleLayer, **options,
) -> ModuleDescriptor:
    return ModuleDescriptor(
        module_id, name, description, layer,
        router_import_path=f"strategy_studio.api.routes.{module_id}:get_routers", **options,
    )


MODULES = {module.id: module for module in (
    _module("symbols", "合约池与标的基座", "管理研究合约池与标的规则", "base",
            api_prefixes=("/api/symbol-pools",)),
    _module("market_data", "行情管理与 K 线", "管理行情覆盖、同步与 K 线", "base",
            requires=("symbols",), optional_peers=("macro_data", "indicators", "signals", "dca", "backtests"),
            worker_queues=("market_data",),
            nav=NavDescriptor("/market-data", "行情数据", "market", 40, ("/market-data",)),
            allowed_routes=("/market-data", "/market-data/kline"), api_prefixes=("/api/market-data",)),
    _module("macro_data", "宏观数据", "管理宏观数据源与序列", "extension",
            requires=("market_data",), worker_queues=("market_data",), api_prefixes=("/api/macro-data",)),
    _module("indicators", "技术指标计算", "计算和查询技术指标", "extension", requires=("market_data",),
            api_prefixes=("/api/market-data/indicators", "/api/market-data/derivatives/recalculate")),
    _module("signals", "信号计算与预览", "计算信号并预览闭环信号段", "domain",
            requires=("market_data", "indicators", "symbols"), worker_queues=("market_data",),
            nav=NavDescriptor("/signals", "信号预览", "signals", 20, ("/signals",)), allowed_routes=("/signals",),
            api_prefixes=("/api/signals", "/api/market-data/signals", "/api/market-data/research-catalog")),
    _module("dca", "智能定投计算", "测算定投、组合策略与持仓复盘", "domain",
            requires=("market_data", "symbols"), uses_dca_pool_worker=True,
            nav=NavDescriptor("/dca-pools", "股票池定投", "dca", 30, ("/dca-pools",)), allowed_routes=("/dca-pools",),
            api_prefixes=("/api/dca-pools", "/api/market-data/dca-*")),
    _module("strategies", "策略库与模板", "管理策略能力和参数模板", "domain",
            requires=("market_data",), optional_peers=("signals", "reports"),
            nav=NavDescriptor("/templates", "策略模板", "templates", 70, ("/templates",)), allowed_routes=("/templates",),
            api_prefixes=("/api/strategies", "/api/templates")),
    _module("backtests", "策略回测与实验", "提交与管理回测和批量实验", "domain",
            requires=("market_data", "symbols", "strategies"), optional_peers=("signals", "reports"),
            worker_queues=("backtest",), nav=NavDescriptor("/backtests", "策略回测", "backtests", 50, ("/backtests", "/experiments")),
            allowed_routes=("/backtests", "/experiments"), api_prefixes=("/api/backtests", "/api/experiments")),
    _module("reports", "策略回报与报告中心", "查看、对比与导出回测报告", "domain",
            requires=("market_data", "strategies"), optional_peers=("backtests",),
            nav=NavDescriptor("/reports", "策略回报", "reports", 60, ("/reports",)),
            allowed_routes=("/reports", "/share"),
            api_prefixes=("/api/reports", "/api/reports/export.csv", "/api/report-batches", "/api/share",
                          "/api/principal/favorites", "/api/principal/portfolio/snapshot",
                          "/api/market-data/instruments/{symbol}/reports")),
    _module("dashboard", "工作台驾驶舱", "聚合工作台摘要与全局搜索", "aggregator",
            optional_peers=("symbols", "market_data", "macro_data", "indicators", "signals", "dca",
                            "strategies", "backtests", "reports", "platform_ops"),
            nav=NavDescriptor("/", "工作台", "home", 10, ("/", "/dashboard")), allowed_routes=("/", "/dashboard"),
            api_prefixes=("/api/dashboard", "/api/workbench", "/api/search")),
    _module("platform_ops", "平台运行维护", "检查平台健康、队列与日志", "ops",
            optional_peers=("market_data", "backtests", "dca"),
            nav=NavDescriptor("/platform", "运行维护", "platform", 80, ("/platform",)), allowed_routes=("/platform",),
            api_prefixes=("/api/platform",)),
)}

PROFILES = {profile.id: profile for profile in (
    ProfileDescriptor("full", "完整工作台", "启用全部业务模块", tuple(MODULES), "/"),
    ProfileDescriptor("dca-only", "定投研究工作台", "定投、组合与持仓复盘", ("dca",), "/dca-pools"),
    ProfileDescriptor("signal-research", "信号研究工作台", "行情同步与信号筛选",
                      ("signals", "market_data"), "/signals"),
    ProfileDescriptor("market-only", "行情与看图终端", "行情、宏观和技术分析",
                      ("market_data", "macro_data", "indicators"), "/market-data"),
    ProfileDescriptor("backtest-lab", "策略研发与回测", "策略开发、批量实验和报告",
                      ("strategies", "backtests", "reports", "signals"), "/backtests"),
    ProfileDescriptor("report-viewer", "报告复盘", "浏览与导出历史报告", ("reports",), "/reports"),
    ProfileDescriptor("ops-only", "运维诊断终端", "平台健康、日志与任务诊断", ("platform_ops",), "/platform"),
)}

_SIGNAL_PIPELINE = ("market_data", "symbols", "indicators", "signals")
_SIGNAL_BACKTEST = (*_SIGNAL_PIPELINE, "strategies", "backtests", "reports")
CLI_TASK_MODULES: dict[str, tuple[ModuleId, ...]] = {
    "instrument_pipeline": ("market_data", "symbols"),
    "market_universe_refresh": ("market_data", "symbols"),
    "symbol_pool_update": ("symbols",),
    "symbol_pool_csv_import": ("symbols",),
    "market_signal_pipeline": _SIGNAL_PIPELINE,
    "signal_backtest": _SIGNAL_BACKTEST,
    "symbol_pool_signal_backtest": _SIGNAL_BACKTEST,
}
