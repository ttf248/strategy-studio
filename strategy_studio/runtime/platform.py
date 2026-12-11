from __future__ import annotations

"""统一后端进程内的组件生命周期管理。"""

import threading
from dataclasses import dataclass

from loguru import logger

from strategy_studio.core.runtime_config import get_runtime_config, get_runtime_config_path
from strategy_studio.core.logging import shutdown_logging
from strategy_studio.runtime.work_pool import HARD_MAX_PROCESSES, WorkPool
from strategy_studio.modules import ResolvedModuleGraph, get_active_module_graph, override_module_graph
from strategy_studio.runtime.warmup import prewarm_runtime_caches


@dataclass(frozen=True)
class RuntimeOptions:
    """统一后端运行参数。"""

    max_processes: int = HARD_MAX_PROCESSES
    poll_interval_seconds: float = 5.0
    proxy: str | None = None
    runtime_config_path: str | None = None
    shutdown_timeout_seconds: float = 15.0
    module_graph: ResolvedModuleGraph | None = None


class PlatformRuntime:
    """在一个后端父进程内管理 Work 父循环。"""

    def __init__(self, options: RuntimeOptions | None = None) -> None:
        self.options = options or RuntimeOptions()
        self.module_graph = self.options.module_graph or get_active_module_graph()
        self.work_pool = self._build_work_pool() if self.module_graph.enabled_worker_queues else None
        self._work_thread: threading.Thread | None = None
        self._started = False
        self._has_started = False
        self._dca_worker: PoolWorker | None = None

    def _build_work_pool(self) -> WorkPool:
        return WorkPool(
            max_processes=self.options.max_processes,
            enabled_queues=self.module_graph.enabled_worker_queues,
            runtime_config=get_runtime_config() if self.options.runtime_config_path is None else None,
            module_graph=self.module_graph,
            poll_interval_seconds=self.options.poll_interval_seconds,
            runtime_config_path=self.options.runtime_config_path
            or (str(get_runtime_config_path()) if get_runtime_config_path() is not None else None),
        )

    def start(self) -> None:
        """启动 Work 主循环；重复调用不产生额外线程。"""

        if self._started:
            return
        if self._has_started and self.module_graph.enabled_worker_queues:
            self.work_pool = self._build_work_pool()
        self._has_started = True
        self._started = True
        try:
            if self.work_pool is not None:
                self._work_thread = threading.Thread(
                    target=self._run_work_pool, name="strategy-studio-work-main", daemon=False,
                )
                self._work_thread.start()
            elif not self.module_graph.enable_dca_pool_worker:
                logger.info("按需模式（{}）：未启用后台任务队列，跳过 WorkPool 与 PoolWorker 启动。", self.module_graph.profile)
            with override_module_graph(self.module_graph):
                prewarm_runtime_caches(self.module_graph)
                if self.module_graph.enable_dca_pool_worker:
                    from strategy_studio.application.tasks.dca_pool_worker import PoolWorker

                    self._dca_worker = PoolWorker()
                    self._dca_worker.start()
        except BaseException:
            self.stop()
            raise
        logger.bind(worker_name="backend").info(
            "统一后端运行时已启动: max_processes={} poll_interval={}s",
            self.options.max_processes,
            self.options.poll_interval_seconds,
        )

    def _run_work_pool(self) -> None:
        with override_module_graph(self.module_graph):
            self.work_pool.run(install_signal_handlers=False, configure_logs=False)

    def stop(self) -> None:
        """等待 Work 循环收口。"""

        if not self._started:
            return
        if self.work_pool is not None:
            self.work_pool.request_stop()
        dca_worker_stopped = True
        if self._dca_worker is not None:
            if self._dca_worker.thread.ident is not None:
                self._dca_worker.close()
                dca_worker_stopped = not self._dca_worker.thread.is_alive()
            if dca_worker_stopped:
                self._dca_worker = None
        work_thread_stopped = True
        if self._work_thread is not None:
            if self._work_thread.ident is not None:
                self._work_thread.join(timeout=self.options.shutdown_timeout_seconds)
            if self._work_thread.is_alive():
                work_thread_stopped = False
                logger.bind(worker_name="backend").warning("Work 主循环未在关闭窗口内退出。")
        if work_thread_stopped:
            self._work_thread = None
        self._started = not (work_thread_stopped and dca_worker_stopped)
        if not self._started:
            logger.bind(worker_name="backend").info("统一后端运行时已停止。")
            shutdown_logging()
        else:
            logger.bind(worker_name="backend").warning("后端仍有组件正在停止，保留运行状态等待收口。")


__all__ = ["PlatformRuntime", "RuntimeOptions"]
