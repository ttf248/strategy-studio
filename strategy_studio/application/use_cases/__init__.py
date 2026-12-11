"""应用层用例（use cases）。

本包负责把 ``strategy_studio.domains.*`` 的领域函数聚合成"业务可直接调用"
的接口，供 API 路由、CLI 命令和后续潜在的调度/脚本复用。

约定：

- 每个模块对应一个业务域（例如 ``dashboard`` / ``reports`` / ``macro_data``）。
- 每个函数都是**薄包装**：参数透传、返回值原样吐回，不做裁剪/转换。
- 仅做"前置参数规范化"和"异常到业务语义的映射"，不持有业务状态。
- 业务实现仍位于 ``strategy_studio.domains.*``；这里**不**做缓存、SQL、
  副作用（写库/外部 IO）的实现，只负责"调谁"。
- API 路由层只做 HTTP 边缘（路径绑定 / HTTPException / 流式响应），CLI
  只做 stdout 格式化；二者都从这里取数。

只读模块清单见 :func:`_registry.list_read_use_case_modules`。
"""

from strategy_studio.application.use_cases._health import health_check

__all__ = [
    "dashboard",
    "database_diagnostics",
    "indicators",
    "macro_data",
    "market_data",
    "platform_ops",
    "reports",
    "search",
    "workbench",
    "backtests",
    "symbols",
    "list_read_use_case_modules",
    "list_read_use_case_functions",
    "health_check",
]


def list_read_use_case_modules():
    from strategy_studio.application.use_cases import _registry

    return _registry.list_read_use_case_modules()


def list_read_use_case_functions():
    from strategy_studio.application.use_cases import _registry

    return _registry.list_read_use_case_functions()
