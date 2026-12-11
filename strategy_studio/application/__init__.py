"""应用层入口。

本层把"业务用例"与"基础设施"清晰分开，避免上一代"web 后端 + CLI 双套实现"的
架构漂移。

分层约定：

::

    ┌────────────────────────────────────────────┐
    │  api/routes  +  cli/platform_commands      │  ← HTTP/CLI 边缘
    └────────────────────┬───────────────────────┘
                         │ 调用
    ┌────────────────────▼───────────────────────┐
    │  application/use_cases/*                   │  ← 业务用例（薄包装）
    │    dashboard / reports / platform_ops /    │
    │    workbench / search / market_data /      │
    │    macro_data / database_diagnostics       │
    └────────────────────┬───────────────────────┘
                         │ 调用
    ┌────────────────────▼───────────────────────┐
    │  domains/*   +   persistence/*             │  ← 业务实现 + 持久化
    └────────────────────────────────────────────┘

不变量：

- ``use_cases`` 模块**不持有**全局缓存（缓存由 ``domains`` 提供）。
- ``use_cases`` 函数签名仅允许 keyword 参数（见 ``test_use_cases_registry.py``）。
- API 路由与 CLI 必须**只能**调用 ``use_cases``，禁止绕过它直接 import domain。
  这条规则通过哨兵测试守护（``test_cli_check_runtime_uses_use_case`` 等）。
"""