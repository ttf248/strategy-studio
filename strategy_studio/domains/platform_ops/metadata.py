from __future__ import annotations

"""平台静态元信息。

这里集中维护前后端都需要理解的 provider/mode 合法值和展示文案，避免
CLI、API schema、文档和前端提示各自解释 Yahoo 同步模式。
"""

from strategy_studio.modules import get_active_module_graph

SYNC_PROVIDERS = ("yahoo",)
SYNC_MODES = ("single", "pipeline")

SYNC_PROVIDER_LABELS = {
    "yahoo": "Yahoo",
}

SYNC_MODE_LABELS = {
    "single": "Yahoo 单周期同步",
    "pipeline": "Yahoo 工作流同步",
}

SYNC_MODE_DESCRIPTIONS = {
    "single": "按选定周期单次拉取并入库。",
    "pipeline": "按运行时配置串行执行多个周期同步；未配置时默认只同步日 K。",
}

PLATFORM_SERVICE_CATALOG = (
    {"key": "api", "label": "API Service", "role": "API", "description": "FastAPI 控制面和业务接口。"},
    {"key": "worker", "label": "Worker Service", "role": "Worker", "description": "回测任务和行情导入任务执行进程。"},
    {"key": "frontend", "label": "Frontend Proxy", "role": "Proxy", "description": "Next.js 运维和研究工作台入口。"},
    {"key": "database", "label": "Database (PostgreSQL)", "role": "Database", "description": "策略、行情、任务、报告和平台心跳存储。"},
)


def _market_data_sources() -> list[dict[str, object]]:
    """返回运行维护页可展示的行情数据源目录。"""

    return [
        {
            "key": provider,
            "label": SYNC_PROVIDER_LABELS[provider],
            "kind": "market_data",
            "status": "enabled",
            "description": "Yahoo Finance 行情数据源，覆盖日线同步链路。",
        }
        for provider in SYNC_PROVIDERS
    ]


def _macro_data_sources() -> list[dict[str, object]]:
    from strategy_studio.domains.macro_data.catalog import list_macro_series_definitions, macro_series_code
    """返回宏观数据源目录，按 source_key 聚合支持的序列。"""

    grouped: dict[str, dict[str, object]] = {}
    for definition in list_macro_series_definitions():
        source = grouped.setdefault(
            definition.source_key,
            {
                "key": definition.source_key,
                "label": definition.source_key,
                "kind": "macro_data",
                "status": "enabled",
                "series": [],
            },
        )
        series = source["series"]
        if isinstance(series, list):
            series.append(
                {
                    "key": definition.series_key,
                    "code": macro_series_code(definition.series_key),
                    "name": definition.series_name,
                    "region": definition.region,
                    "category": definition.category,
                    "unit": definition.unit,
                }
            )
    return list(grouped.values())


def fetch_platform_metadata() -> dict[str, object]:
    """返回前端可缓存的平台静态元信息。"""
    graph = get_active_module_graph()
    return {
        "active_profile": graph.profile,
        "enabled_modules": list(graph.resolved_modules),
        "market_data": {
            "providers": [
                {
                    "key": provider,
                    "label": SYNC_PROVIDER_LABELS[provider],
                }
                for provider in SYNC_PROVIDERS
            ],
            "sync_modes": [
                {
                    "key": mode,
                    "label": SYNC_MODE_LABELS[mode],
                    "description": SYNC_MODE_DESCRIPTIONS[mode],
                }
                for mode in SYNC_MODES
            ],
            "sources": _market_data_sources(),
        },
        "macro_data": {
            "sources": _macro_data_sources() if graph.is_enabled("macro_data") else [],
        },
        "services": list(PLATFORM_SERVICE_CATALOG),
    }
