"""CLI 行情下载进程宿主；拥有 spawn、取消信号和跨进程日志资源。"""
from __future__ import annotations

import multiprocessing
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from collections.abc import Callable

from strategy_studio.modules import activate_module_graph, resolve_module_graph
from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config
from strategy_studio.persistence.session import reset_cached_engine
from strategy_studio.runtime.work_process_logging import configure_child_logging, start_log_listener


_child_cancel_event = None
SHUTDOWN_GRACE_SECONDS = 15.0


class DownloadProcessError(RuntimeError):
    def __init__(self, child_id: int):
        self.child_id = child_id
        super().__init__(f"行情子任务进程异常，child_id={child_id}")


def _configure_child(log_queue, cancel_event) -> None:
    global _child_cancel_event
    _child_cancel_event = cancel_event
    identity = multiprocessing.current_process()._identity
    configure_child_logging(process_index=int(identity[-1]) if identity else 0, log_queue=log_queue)


def _check_child_cancellation(*_args, **_kwargs) -> None:
    if _child_cancel_event is not None and _child_cancel_event.is_set():
        raise InterruptedError("行情下载已取消")


def execute_market_data_child(child_id: int, runtime_config: RuntimeConfig) -> int | None:
    from strategy_studio.domains.market_data.sync import execute_next_market_data_job

    activate_runtime_config(runtime_config)
    activate_module_graph(resolve_module_graph(runtime_config.modules))
    reset_cached_engine()
    _check_child_cancellation()
    return execute_next_market_data_job(
        preferred_job_id=child_id, worker_name="cli-direct", on_progress=_check_child_cancellation,
    )


def _shutdown_cancelled_pool(pool, futures, *, grace_seconds=SHUTDOWN_GRACE_SECONDS) -> None:
    """先取消排队项，再给运行项有限时间收尾；最终确保子进程停止写入。"""
    processes = tuple((getattr(pool, "_processes", None) or {}).values())
    manager = getattr(pool, "_executor_manager_thread", None)
    for future in futures:
        future.cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    if futures:
        wait(futures, timeout=grace_seconds)
    for process in processes:
        if process.is_alive():
            process.terminate()
    deadline = time.monotonic() + 2.0
    for process in processes:
        process.join(timeout=max(0.0, deadline - time.monotonic()))
        if process.is_alive():
            process.kill()
            process.join(timeout=2.0)
        if process.is_alive():
            raise RuntimeError(f"行情子进程未能停止，pid={process.pid}")
    # Python 3.13 的首次 shutdown(wait=False) 已清除 executor 的线程引用。
    # 保存实际线程后再等待，避免第二次 shutdown 看似阻塞、实际没有 join。
    if manager is not None:
        manager.join(timeout=2.0)
        if manager.is_alive():
            raise RuntimeError("行情进程池管理线程未在关闭窗口内退出")


def run_market_downloads(
    *,
    child_ids: list[int],
    runtime_config: RuntimeConfig,
    max_workers: int,
    on_poll: Callable[[], None],
    poll_interval_seconds: float,
    cancel_event: threading.Event | None,
) -> None:
    context = multiprocessing.get_context("spawn")
    child_cancel = context.Event()
    log_queue = context.Queue()
    listener = None
    pool = None
    futures = {}
    try:
        listener = start_log_listener(log_queue)
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("行情下载已取消")
        pool = ProcessPoolExecutor(
            max_workers=max_workers, mp_context=context,
            initializer=_configure_child, initargs=(log_queue, child_cancel),
        )
        futures = {pool.submit(execute_market_data_child, child_id, runtime_config): child_id for child_id in child_ids}
        pending = set(futures)
        while pending:
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("行情下载已取消")
            done, pending = wait(pending, timeout=poll_interval_seconds, return_when=FIRST_COMPLETED)
            for future in done:
                try:
                    future.result()
                except Exception as exc:
                    raise DownloadProcessError(futures[future]) from exc
            on_poll()
    except BaseException:
        child_cancel.set()
        if cancel_event is not None:
            cancel_event.set()
        if pool is not None:
            closing_pool = pool
            pool = None
            _shutdown_cancelled_pool(closing_pool, tuple(futures))
        raise
    finally:
        if pool is not None:
            pool.shutdown(wait=True, cancel_futures=False)
        if listener is not None:
            log_queue.put(None)
            listener.join(timeout=5.0)
        log_queue.cancel_join_thread()
        log_queue.close()
