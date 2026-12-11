from __future__ import annotations

"""worker 子进程入口。

子进程由 :class:`strategy_studio.runtime.work_pool.WorkPool` 启动，
生命周期与父进程相同，不在单任务完成后退出。子进程在
``task_queue`` 上阻塞挂起，父进程把 ``TaskEnvelope`` 放入队列后立即
被唤醒并执行：

- ``kind == "market_data"``：执行 ``execute_next_market_data_job``；
- ``kind == "backtest"``：执行 ``execute_next_job``。

业务执行通过 ``lease_owner`` 保存的唯一执行令牌判定任务归属；
进程名称仅用于展示，过期或被回收的执行不能继续写入业务结果。
"""

import multiprocessing
import multiprocessing.queues
from dataclasses import dataclass

from loguru import logger

from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config, get_runtime_config, load_and_activate_runtime_config
from strategy_studio.modules import ResolvedModuleGraph, activate_module_graph, resolve_module_graph
from strategy_studio.persistence.session import managed_session, reset_cached_engine
from strategy_studio.persistence.repositories.job_leases import LeaseLostError, TaskLease, guard_task_lease
from strategy_studio.runtime.work_process_logging import configure_child_logging


# 子进程名格式前缀，匹配父进程对子进程的命名规范。
WORKER_CHILD_NAME_PREFIX = "work-child"


@dataclass(frozen=True)
class TaskEnvelope:
    """父进程投递给子进程的任务信封。

    字段全部为基础类型（int / str / None），避免跨进程 pickle 大对象；
    子进程在领到信封后再用 task_id 去数据库读取最新业务上下文。
    """

    kind: str  # "market_data" | "backtest"
    task_id: int
    worker_name: str  # 仅供日志和界面展示
    lease_token: str


@dataclass(frozen=True)
class TaskResult:
    """子进程汇报给父进程的结果。"""

    kind: str
    task_id: int
    status: str  # "succeeded" | "failed" | "skipped" | "lease_lost"
    worker_name: str  # 用于父进程定位 worker 实例并放回空闲池
    lease_token: str
    error: str | None = None


def child_process_entrypoint(
    process_index: int,
    task_queue: multiprocessing.queues.Queue,
    result_queue: multiprocessing.queues.Queue,
    log_queue: multiprocessing.queues.Queue,
    runtime_config_path: str | None = None,
    runtime_config: RuntimeConfig | None = None,
    module_graph: ResolvedModuleGraph | None = None,
) -> None:
    """子进程入口（由 ``multiprocessing.Process`` 调用）。

    行为：

    1. 重置缓存的 SQLAlchemy engine，确保使用本进程的连接池；
    2. 调用 :func:`configure_child_logging` 让 loguru 直接把日志
       写到本进程的 ``work-child-{index}.log``（不跨进程共享文件）；
    3. 循环阻塞 ``task_queue.get()``；每条任务先校验租约，再调用业务函数。
    """

    if runtime_config is not None:
        activate_runtime_config(runtime_config)
    elif runtime_config_path:
        load_and_activate_runtime_config(runtime_config_path)
    activate_module_graph(module_graph or resolve_module_graph(get_runtime_config().modules))
    reset_cached_engine()
    # 每个子进程各自直接写自己的 logs/work-child-{index}.log；
    # loguru 内部用 enqueue 模式异步落盘，避免业务线程被文件 I/O 阻塞。
    configure_child_logging(process_index=process_index, log_queue=log_queue)
    worker_name = f"{WORKER_CHILD_NAME_PREFIX}-{process_index}"
    logger.info("子进程启动: worker={} pid={}", worker_name, _safe_pid())

    try:
        while True:
            try:
                envelope = task_queue.get()
            except (EOFError, OSError):
                logger.info("任务队列已关闭，子进程 {} 退出", worker_name)
                return
            if envelope is None:
                logger.info("收到 shutdown 哨兵，子进程 {} 退出", worker_name)
                return
            result = _run_one_task(envelope)
            try:
                result_queue.put(result)
            except Exception as exc:
                logger.exception("子进程结果回写失败: {}", exc)
    except KeyboardInterrupt:
        logger.warning("子进程被中断退出")
    finally:
        # Windows 的 multiprocessing.Queue 在写端进程退出时会等待 feeder thread
        # flush 管道；若父进程已进入停服阶段，这里不主动 cancel/close 很容易让
        # 子进程长期挂住，进而继续占着父进程的退出路径。
        _release_process_queue(task_queue)
        _release_process_queue(result_queue)
        _release_process_queue(log_queue)
        logger.remove()


def _run_one_task(envelope: TaskEnvelope) -> TaskResult:
    """执行单个任务，并把执行结果封装为 :class:`TaskResult`。

    子进程不写心跳、不调度其它任务；业务层 service 函数本身就是同步执行
    的，子进程只负责：

    1. 校验 lease_owner 仍然匹配；
    2. 调对应 service 函数；
    3. 把执行结果封装成纯数据结构，交给父进程写状态机。
    """

    logger.bind(worker_name=envelope.worker_name).info(
        "子进程领取任务: kind={} task_id={}", envelope.kind, envelope.task_id,
    )

    try:
        if envelope.kind == "market_data":
            job_id = _run_market_data_job(envelope)
        elif envelope.kind == "backtest":
            job_id = _run_backtest_job(envelope)
        else:
            return TaskResult(
                kind=envelope.kind,
                task_id=envelope.task_id,
                status="failed",
                worker_name=envelope.worker_name,
                lease_token=envelope.lease_token,
                error=f"unknown task kind: {envelope.kind}",
            )
    except LeaseLostError:
        logger.warning(
            "任务租约已失效（task_id={}），子进程放弃执行",
            envelope.task_id,
        )
        return TaskResult(
            kind=envelope.kind,
            task_id=envelope.task_id,
            status="lease_lost",
            worker_name=envelope.worker_name,
            lease_token=envelope.lease_token,
        )
    except Exception as exc:
        logger.exception("任务执行失败: kind={} task_id={} error={}", envelope.kind, envelope.task_id, exc)
        return TaskResult(
            kind=envelope.kind,
            task_id=envelope.task_id,
            status="failed",
            worker_name=envelope.worker_name,
            lease_token=envelope.lease_token,
            error=_truncate(str(exc), 2000),
        )

    logger.bind(worker_name=envelope.worker_name).info(
        "子进程完成任务: kind={} task_id={} job_id={}", envelope.kind, envelope.task_id, job_id,
    )
    return TaskResult(
        kind=envelope.kind,
        task_id=envelope.task_id,
        status="succeeded",
        worker_name=envelope.worker_name,
        lease_token=envelope.lease_token,
    )


def _verify_lease(envelope: TaskEnvelope) -> None:
    """校验任务的租约仍归当前子进程持有，否则抛 :class:`LeaseLostError`。"""

    with managed_session() as session:
        guard_task_lease(session, TaskLease(envelope.kind, envelope.task_id, envelope.lease_token))


def _run_market_data_job(envelope: TaskEnvelope) -> int:
    """行情任务入口，封装现有 ``execute_next_market_data_job``。"""

    from strategy_studio.domains.market_data.sync import execute_next_market_data_job

    _verify_lease(envelope)
    job_id = execute_next_market_data_job(
        worker_name=envelope.worker_name,
        preferred_job_id=envelope.task_id,
        lease_token=envelope.lease_token,
    )
    if job_id is None:
        # 当前任务可能被父进程回收；仍然返回 None 让父进程知道任务已被消化。
        return envelope.task_id
    return job_id


def _run_backtest_job(envelope: TaskEnvelope) -> int:
    """回测任务入口，封装现有 ``execute_next_job``。"""

    from strategy_studio.domains.backtests.execution import execute_next_job

    _verify_lease(envelope)
    job_id = execute_next_job(
        preferred_job_id=envelope.task_id,
        worker_name=envelope.worker_name,
        lease_token=envelope.lease_token,
        # 合约级并发由 WorkPool 统一控制，子进程内部禁止再创建优化进程池。
        max_optimization_workers=1,
        worker_concurrency=1,
    )
    if job_id is None:
        return envelope.task_id
    return job_id


def _safe_pid() -> int:
    try:
        import os
        return os.getpid()
    except Exception:
        return -1


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _release_process_queue(queue_obj) -> None:
    """子进程收尾时释放 Queue 句柄，避免 feeder thread 阻塞退出。"""

    try:
        queue_obj.cancel_join_thread()
    except (AttributeError, OSError, ValueError):
        pass
    try:
        queue_obj.close()
    except (AttributeError, OSError, ValueError):
        pass


__all__ = [
    "TaskEnvelope",
    "TaskResult",
    "LeaseLostError",
    "WORKER_CHILD_NAME_PREFIX",
    "child_process_entrypoint",
]
