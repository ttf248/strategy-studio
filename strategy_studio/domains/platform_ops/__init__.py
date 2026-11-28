"""平台运维域（platform_ops）。

承担"统一后端的运维控制面"职责——所有 /api/platform/* 与 /api/queue-*
相关业务逻辑都集中在此域。本域是 services/platform.py（2847 行）拆分后的
落地，按职责切分为 9 个子模块：

- :mod:`.health`：数据库 / 心跳 / Alembic 版本 / 连接池占用 / 健康检查
  （fetch_platform_health_check、record_platform_heartbeat 等）。
- :mod:`.processes`：进程扫描 / 进程信息查询 / 进程重启
  （fetch_platform_processes、restart_platform_process 等）。
- :mod:`.logs`：日志文件读取 / 解析 / 导出（fetch_platform_logs、
  export_platform_logs 等）。
- :mod:`.runtime`：核心状态聚合（fetch_platform_status）、运行时指标、
  缓存失效、前端 probe、监控告警、特性开关、通知运行时、heartbeat 读、
  队列运行时统计、新鲜度统计、yahoo 运行时等。
- :mod:`.integrity`：综合完整性报告（export_platform_integrity_report）。
- :mod:`.metadata`：平台元数据（fetch_platform_metadata）— 同步来源 / 宏观来源。
- :mod:`.metrics`：平台请求指标（record_request / fetch_runtime_metrics）。
- :mod:`.queue_metrics`：队列时序样本（fetch_queue_timeseries）。
- :mod:`.jobs_cleanup`：过期任务清理（cleanup_aged_jobs）。

模块边界原则：
- 模块之间通过 :mod:`strategy_studio.domains.platform_ops` 的 ``__init__``
  再导出公共入口，HTTP 层（:mod:`strategy_studio.api`）只 import 该域。
- 私有 helper（_ 前缀）只在同模块内可见，避免跨子模块的隐式耦合。
"""

from strategy_studio.domains.platform_ops.health import (
    fetch_database_diagnostics,
    fetch_platform_health_check,
    fetch_platform_status,
    record_platform_heartbeat,
)
from strategy_studio.domains.platform_ops.integrity import (
    export_platform_integrity_report,
)
from strategy_studio.domains.platform_ops.jobs_cleanup import (
    cleanup_aged_jobs,
)
from strategy_studio.domains.platform_ops.logs import (
    export_platform_logs,
    fetch_platform_logs,
)
from strategy_studio.domains.platform_ops.metadata import (
    fetch_platform_metadata,
)
from strategy_studio.domains.platform_ops.metrics import (
    fetch_runtime_metrics,
    record_request,
)
from strategy_studio.domains.platform_ops.processes import (
    fetch_platform_processes,
    restart_platform_process,
)
from strategy_studio.domains.platform_ops.queue_metrics import (
    fetch_queue_timeseries,
)
from strategy_studio.domains.platform_ops.runtime import (
    fetch_platform_queue_detail,
)

__all__ = [
    "cleanup_aged_jobs",
    "export_platform_integrity_report",
    "export_platform_logs",
    "fetch_database_diagnostics",
    "fetch_platform_health_check",
    "fetch_platform_logs",
    "fetch_platform_metadata",
    "fetch_platform_processes",
    "fetch_platform_queue_detail",
    "fetch_platform_status",
    "fetch_runtime_metrics",
    "record_platform_heartbeat",
    "record_request",
    "restart_platform_process",
]
