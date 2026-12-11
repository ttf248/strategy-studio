"""worker 父进程调度器。

父进程负责：

- 启动并维护最多 :attr:`max_processes` 个挂起子进程；
- 按 ``status='queued'`` 领取 ``data_ingestion_jobs`` 和 ``backtest_jobs``
  中的待办任务，写入租约；
- 把 task_id 通过 :class:`multiprocessing.Queue` 推给空闲子进程；
- 消费子进程回报结果，触发业务状态机的回写；
- 定期扫描超时租约并强制回收；
- 子进程异常退出时自动 spawn 补位；
- 写入 :func:`strategy_studio.domains.platform_ops.record_platform_heartbeat`
  心跳，供前端和运维页观测。

子进程逻辑见 :mod:`strategy_studio.runtime.work_process`，跨进程日志见
:mod:`strategy_studio.runtime.work_process_logging`。
"""

from __future__ import annotations

import dataclasses
import multiprocessing
import multiprocessing.queues
import os
import signal
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Callable
from uuid import uuid4

from loguru import logger
from sqlalchemy import func, select, update
from sqlalchemy.exc import InterfaceError, OperationalError, TimeoutError as PoolTimeoutError

from strategy_studio.core.runtime_config import RuntimeConfig, get_runtime_config_path
from strategy_studio.modules import ResolvedModuleGraph
from strategy_studio.modules.manifest import WORKER_QUEUES, WorkerQueueKind
from strategy_studio.persistence.models import BacktestJob, DataIngestionJob
from strategy_studio.persistence.session import managed_session
from strategy_studio.runtime.work_process import (
    TaskEnvelope,
    TaskResult,
    child_process_entrypoint,
)
from strategy_studio.runtime.work_process_logging import (
    configure_parent_logging,
    start_log_listener,
)


# 进程池上限：用户口径"最多 8 个子进程"。CLI 可以传更小的值，但不能超过此上限。
HARD_MAX_PROCESSES = 8

# 租约默认 TTL；子进程正常完成任务后会立即写回 succeeded，所以租约主要起
# 兜底作用——子进程崩溃 / 失联后由父进程在此 TTL 之后回收。
DEFAULT_LEASE_TTL_SECONDS = 300

# 父进程主循环轮询间隔（秒）。子进程内部无需 tick，事件驱动。
DEFAULT_POLL_INTERVAL_SECONDS = 5.0

# 心跳间隔：与旧 worker 行为保持一致，每 5 秒写一次。
HEARTBEAT_INTERVAL_SECONDS = 5.0

# 任务优先级：行情下载优先，避免 Yahoo 限流队列空跑；回测次之。
QUEUE_KIND_MARKET = "market_data"
QUEUE_KIND_BACKTEST = "backtest"
def _queue_model(kind: WorkerQueueKind):
    return DataIngestionJob if kind == QUEUE_KIND_MARKET else BacktestJob


def _is_transient_database_error(error: Exception) -> bool:
    if isinstance(error, (InterfaceError, PoolTimeoutError)):
        return True
    if not isinstance(error, OperationalError):
        return False
    sqlstate = getattr(error.orig, "sqlstate", None) or getattr(error.orig, "pgcode", None)
    return bool(error.connection_invalidated or sqlstate is None or str(sqlstate).startswith("08")
        or sqlstate in {"40001", "40P01", "53300", "57P01", "57P02", "57P03"})


def _json_safe(value: object) -> object:
    """递归把 ``datetime`` / ``date`` / 其它无法 JSON 序列化的对象转成字符串。

    WorkPool 心跳会写 ``details_json`` 到 PostgreSQL JSONB；如果不做这一步，
    任何 ``datetime`` 字段都会让 SQLAlchemy 抛 ``Object of type datetime is not
    JSON serializable``，导致每 5s 一条 WARNING 噪音。心跳是控制面信号，不应
    因为序列化问题反复刷错误。
    """

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    # datetime / date 统一 isoformat；其它未知类型转 str 兜底（心跳只用来观测，不参与业务）
    if hasattr(value, "isoformat") and callable(value.isoformat):
        try:
            return value.isoformat()
        except TypeError:
            pass
    return str(value)


@dataclass
class _ChildRecord:
    """父进程维护的子进程元数据。"""

    index: int
    worker_name: str
    process: multiprocessing.Process
    task_queue: multiprocessing.queues.Queue
    busy_with_task: int | None = None
    # 子进程当前执行的 task kind（"market_data" / "backtest"），派发时写入、
    # 回报时清空；用字段记录避免 snapshot() 反复查 DB 反推 task_id。
    busy_with_kind: str | None = None
    busy_lease_token: str | None = None
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass
class PoolSnapshot:
    """父进程对外暴露的状态快照，供心跳使用。"""

    pid: int
    max_processes: int
    children: list[dict[str, object]]
    active_market_data: int
    active_backtest: int
    last_dispatched_at: datetime | None
    last_completed_at: datetime | None
    lease_reclaimed: int
    tasks_dispatched: int
    tasks_completed: int
    tasks_failed: int


class WorkPool:
    """父进程调度器：长驻运行，hold 住一组挂起子进程。"""

    def __init__(
        self,
        *,
        max_processes: int = HARD_MAX_PROCESSES,
        lease_ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS,
        poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
        enabled_queues: tuple[WorkerQueueKind, ...] = WORKER_QUEUES,
        module_graph: ResolvedModuleGraph | None = None,
        heartbeat_callback: Callable[[PoolSnapshot], None] | None = None,
        task_run_key: str | None = None,
        runtime_config_path: str | None = None,
        runtime_config: RuntimeConfig | None = None,
    ) -> None:
        if max_processes <= 0:
            raise ValueError("max_processes must be greater than 0")
        self.max_processes = min(max_processes, HARD_MAX_PROCESSES)
        self.lease_ttl_seconds = max(30, int(lease_ttl_seconds))
        self.poll_interval_seconds = max(0.5, float(poll_interval_seconds))
        self.enabled_queues = enabled_queues
        self.module_graph = module_graph
        self._heartbeat_callback = heartbeat_callback
        self.task_run_key = (task_run_key or "").strip()
        self.runtime_config_path = runtime_config_path or (
            str(get_runtime_config_path()) if get_runtime_config_path() is not None else None
        )
        # CLI task run 需要把任务 YAML 叠加后的运行配置快照透传到子进程；
        # 否则 spawn 子进程仅按 startup YAML 重载，会丢失 task-level
        # market_data_runtime 覆盖。
        self.runtime_config = runtime_config
        self._ctx = multiprocessing.get_context("spawn")
        self._result_queue: multiprocessing.queues.Queue = self._ctx.Queue()
        self._log_queue: multiprocessing.queues.Queue = self._ctx.Queue()
        self._log_listener = None
        self._children: dict[int, _ChildRecord] = {}
        # 名称定位子进程；结果还必须匹配当前任务的唯一 lease_token。
        self._children_by_worker_name: dict[str, _ChildRecord] = {}
        self._free_child_pids: list[int] = []
        self._tasks_dispatched = 0
        self._tasks_completed = 0
        self._tasks_failed = 0
        self._lease_reclaimed = 0
        self._last_dispatched_at: datetime | None = None
        self._last_completed_at: datetime | None = None
        self._last_heartbeat_at = 0.0
        self._stop_requested = False
        self._stop_event = threading.Event()
        # 队列摘要日志：上次写入时间戳；用于按 30s 节奏刷一条业务可读的队列摘要
        self._last_queue_summary_at = 0.0
        # 队列摘要周期（秒）。每 30s 落一次 INFO 摘要到 business.log，让运维看清
        # 当前 backend 有多少 market_data / backtest 排队、worker 并发利用率。
        _QUEUE_SUMMARY_INTERVAL_SECONDS = 30.0

    # ------------------------------------------------------------------
    # 主入口
    # ------------------------------------------------------------------
    def run(self, *, install_signal_handlers: bool = True, configure_logs: bool = True) -> None:
        """运行父调度循环。

        独立 ``worker`` 入口可以让 WorkPool 自己接管信号和日志；统一后端则
        由 Uvicorn 主线程接管信号、由平台运行时统一配置日志，因此必须关闭
        这两个动作后在后台线程运行。
        """

        if install_signal_handlers:
            self._install_signal_handlers()
        # 父进程直接写自己的 logs/work.log；不再使用 multiprocessing.Queue
        # 转发，避免 loguru 的 Queue sink 不支持错误（loguru 不接受
        # multiprocessing.Queue 作为 logger.add 的 sink）。
        if configure_logs:
            configure_parent_logging()
        self._log_listener = start_log_listener(self._log_queue)
        run_started_at = time.monotonic()
        logger.info(
            "WorkPool 启动: pid={} max_processes={} lease_ttl={}s poll_interval={}s",
            os.getpid(),
            self.max_processes,
            self.lease_ttl_seconds,
            self.poll_interval_seconds,
        )

        retry_delay = self.poll_interval_seconds
        try:
            while not self._stop_requested:
                loop_started = time.monotonic()
                try:
                    self._reap_dead_children()
                    self._drain_results()
                    self._renew_active_leases()
                    self._release_expired_leases()
                    self._spawn_children_for_pending_tasks()
                    self._dispatch_pending_tasks()
                    self._maybe_heartbeat()
                except (OperationalError, InterfaceError, PoolTimeoutError) as exc:
                    if not _is_transient_database_error(exc):
                        raise
                    logger.opt(exception=True).warning("调度数据库暂时不可用，{} 秒后重试", retry_delay)
                    self._stop_event.wait(retry_delay)
                    retry_delay = min(30.0, retry_delay * 2)
                    continue
                retry_delay = self.poll_interval_seconds
                elapsed = time.monotonic() - loop_started
                remaining = self.poll_interval_seconds - elapsed
                if remaining > 0:
                    self._stop_event.wait(remaining)
                # 队列摘要：每 6 个轮询周期（约 30s）打一次，让运维一眼看清待办积压
                self._maybe_log_queue_summary(loop_started)
        finally:
            self._shutdown_children()
            self._log_queue.put(None)
            if self._log_listener is not None:
                self._log_listener.join(timeout=2)
                self._log_listener = None
            self._close_queue_resource(self._result_queue)
            self._close_queue_resource(self._log_queue)
            logger.info(
                "WorkPool 收尾统计: dispatched={} completed={} failed={} lease_reclaimed={} elapsed={:.1f}s",
                self._tasks_dispatched,
                self._tasks_completed,
                self._tasks_failed,
                self._lease_reclaimed,
                time.monotonic() - run_started_at,
            )

    def request_stop(self) -> None:
        """请求主循环停止；可由 FastAPI lifespan 的关闭阶段安全调用。"""

        self._stop_requested = True
        self._stop_event.set()

    def _maybe_log_queue_summary(self, now: float) -> None:
        """每 30s 在 business.log 刷一条队列摘要。

        让运维无需依赖前端就能看到"现在还有多少 market_data / backtest 排队、
        worker 并发利用率多少"，快速判断积压是否异常。
        """

        interval = getattr(self, "_QUEUE_SUMMARY_INTERVAL_SECONDS", 30.0)
        if now - self._last_queue_summary_at < interval:
            return
        self._last_queue_summary_at = now
        try:
            with managed_session() as session:
                counts = {
                    (kind, status): self._count_jobs(session, _queue_model(kind), status)
                    for kind in self.enabled_queues for status in ("queued", "running")
                }
        except Exception as exc:
            logger.warning("WorkPool 队列摘要查询失败: {}", exc)
            return
        active_children = sum(1 for record in self._children.values() if record.busy_with_task is not None)
        logger.info(
            "WorkPool 队列摘要: queued_market_data={} running_market_data={} "
            "queued_backtest={} running_backtest={} active_workers={}/{} dispatched={} completed={} failed={}",
            counts.get((QUEUE_KIND_MARKET, "queued"), 0),
            counts.get((QUEUE_KIND_MARKET, "running"), 0),
            counts.get((QUEUE_KIND_BACKTEST, "queued"), 0),
            counts.get((QUEUE_KIND_BACKTEST, "running"), 0),
            active_children,
            len(self._children),
            self._tasks_dispatched,
            self._tasks_completed,
            self._tasks_failed,
        )

    def _count_jobs(self, session, model, status: str) -> int:
        statement = select(func.count()).select_from(model).where(model.status == status)
        statement = self._apply_task_run_filter(statement, model)
        return int(session.scalar(statement) or 0)

    def _apply_task_run_filter(self, statement, model):
        if model is DataIngestionJob:
            run_key = DataIngestionJob.options_json["task_run_key"].as_string()
            statement = statement.where(DataIngestionJob.requested_via != "cli-direct")
            if not self.task_run_key:
                statement = statement.where(DataIngestionJob.requested_via != "cli-task")
        elif model is BacktestJob:
            run_key = BacktestJob.request_payload_json["task_run_key"].as_string()
        else:
            raise ValueError("不支持的任务模型")
        return statement.where(run_key == self.task_run_key) if self.task_run_key else statement.where(func.coalesce(run_key, "") == "")

    # ------------------------------------------------------------------
    # 子进程生命周期
    # ------------------------------------------------------------------
    def _spawn_children_to_capacity(self, target_count: int | None = None) -> None:
        """按需要补充子进程；默认补到硬容量，仅供测试和显式调用。"""

        target = self.max_processes if target_count is None else min(target_count, self.max_processes)
        while len(self._children) < target:
            self._spawn_one_child()

    def _spawn_children_for_pending_tasks(self) -> None:
        """仅在数据库存在待办任务时创建所需子进程。"""

        try:
            with managed_session() as session:
                pending = sum(self._count_jobs(session, _queue_model(kind), "queued")
                              for kind in self.enabled_queues)
        except Exception as exc:
            logger.warning("读取待办任务数量失败，本轮不扩容: {}", exc)
            return
        busy = sum(1 for record in self._children.values() if record.busy_with_task is not None)
        self._spawn_children_to_capacity(min(self.max_processes, busy + pending))

    def _spawn_one_child(self) -> None:
        index = self._next_child_index()
        worker_name = f"work-child-{index}"
        task_queue = self._ctx.Queue(maxsize=1)
        process = self._ctx.Process(
            target=child_process_entrypoint,
            name=worker_name,
            args=(index, task_queue, self._result_queue, self._log_queue, self.runtime_config_path, self.runtime_config, self.module_graph),
        )
        process.start()
        record = _ChildRecord(index=index, worker_name=worker_name, process=process, task_queue=task_queue)
        self._children[process.pid] = record
        self._children_by_worker_name[worker_name] = record
        self._free_child_pids.append(process.pid)
        logger.info(
            "WorkPool spawn 子进程: pid={} worker={} alive={}",
            process.pid,
            worker_name,
            process.is_alive(),
        )

    def _next_child_index(self) -> int:
        used = {record.index for record in self._children.values()}
        for index in range(self.max_processes):
            if index not in used:
                return index
        # 不会到达：父进程在容量用满前才会 spawn。
        return len(self._children)

    def _reap_dead_children(self) -> None:
        """清理已退出的子进程，并按策略 spawn 补位。"""

        dead: list[tuple[int, _ChildRecord]] = []
        for pid, record in self._children.items():
            if not record.process.is_alive():
                dead.append((pid, record))
        for pid, record in dead:
            exitcode = record.process.exitcode
            logger.error(
                "子进程退出: pid={} worker={} exitcode={} busy_with_task={}",
                pid,
                record.worker_name,
                exitcode,
                record.busy_with_task,
            )
            # 把挂在该子进程上的任务标记为 lease_lost；父进程下次
            # _release_expired_leases 会把它放回 queued。
            if record.busy_with_task is not None:
                self._release_lease_for_record(record)
            self._children.pop(pid, None)
            self._children_by_worker_name.pop(record.worker_name, None)
            self._free_child_pids = [free_pid for free_pid in self._free_child_pids if free_pid != pid]
            try:
                record.process.join(timeout=2)
            except Exception:
                pass
            # 是否补位由下一轮待办数量决定，空队列不会产生新进程。

    def _release_lease_for_record(self, record: _ChildRecord) -> None:
        """子进程失联后，把挂在它身上的任务释放回 queued。"""

        if record.busy_with_task is None or record.busy_with_kind is None or not record.busy_lease_token:
            return
        try:
            with managed_session() as session:
                model = DataIngestionJob if record.busy_with_kind == QUEUE_KIND_MARKET else BacktestJob
                statement = self._apply_task_run_filter(
                    update(model).where(model.id == record.busy_with_task, model.lease_owner == record.busy_lease_token, model.status == "running"), model
                )
                session.execute(
                    statement.values(status="queued", lease_owner="", lease_expires_at=None)
                )
        except (OperationalError, InterfaceError, PoolTimeoutError):
            raise
        except Exception as exc:
            logger.exception("回收崩溃子进程的租约失败: worker={} error={}", record.worker_name, exc)

    def _shutdown_children(self) -> None:
        """优雅退出：先发哨兵，等子进程自然退出，再 join 兜底。"""

        records = list(self._children.values())
        for record in records:
            try:
                record.task_queue.put(None)
            except Exception:
                continue
        deadline = time.monotonic() + 5.0
        for record in records:
            remaining = max(0.0, deadline - time.monotonic())
            record.process.join(timeout=remaining)
        for record in records:
            if record.process.is_alive():
                logger.warning("子进程超时未退出，强制终止: pid={}", record.process.pid)
                record.process.terminate()
                record.process.join(timeout=2)
                if record.process.is_alive() and hasattr(record.process, "kill"):
                    logger.warning("子进程 terminate 后仍存活，执行 kill: pid={}", record.process.pid)
                    record.process.kill()
                    record.process.join(timeout=2)
        for record in records:
            self._close_queue_resource(record.task_queue)
        self._children.clear()
        self._children_by_worker_name.clear()
        self._free_child_pids.clear()

    # ------------------------------------------------------------------
    # 任务派发与回报
    # ------------------------------------------------------------------
    def _dispatch_pending_tasks(self) -> None:
        """按优先级把待办任务推送给空闲子进程。"""

        while self._free_child_pids:
            pid = self._free_child_pids[0]
            record = self._children.get(pid)
            if record is None:
                self._free_child_pids.pop(0)
                continue
            envelope = None
            for kind in self.enabled_queues:
                # _claim_next_task 从同一个 free 列表头选择 owner；这里的 record
                # 正是该列表头，因此租约与独立队列目标保持一致。
                envelope = self._claim_next_task(kind)
                if envelope is not None:
                    break
            if envelope is None:
                return
            self._free_child_pids.pop(0)
            record.busy_with_task = envelope.task_id
            record.busy_with_kind = envelope.kind
            record.busy_lease_token = envelope.lease_token
            try:
                record.task_queue.put(envelope)
            except Exception as exc:
                logger.exception("任务下发失败，回滚租约: task_id={} error={}", envelope.task_id, exc)
                record.busy_with_task = None
                record.busy_with_kind = None
                record.busy_lease_token = None
                self._free_child_pids.append(pid)
                self._release_lease(envelope.kind, envelope.task_id, envelope.lease_token)
                continue
            self._tasks_dispatched += 1
            self._last_dispatched_at = datetime.now(UTC)
            logger.info(
                "WorkPool 派发任务: kind={} task_id={} → pid={} worker={}",
                envelope.kind,
                envelope.task_id,
                pid,
                record.worker_name,
            )

    def _claim_next_task(self, kind: str) -> TaskEnvelope | None:
        """从数据库领取一个待办任务，并写入租约。"""

        lease_owner = self._pick_lease_owner(kind)
        if lease_owner is None:
            return None
        return self._claim_next_task_for_owner(kind, lease_owner)

    def _claim_next_task_for_owner(self, kind: str, lease_owner: str) -> TaskEnvelope | None:
        lease_expires_at = datetime.now(UTC) + timedelta(seconds=self.lease_ttl_seconds)
        lease_token = uuid4().hex
        with managed_session() as session:
            if kind == QUEUE_KIND_MARKET:
                job = self._claim_ingestion_job(session, lease_token, lease_expires_at)
            else:
                job = self._claim_backtest_job(session, lease_token, lease_expires_at)
            if job is None:
                return None
            return TaskEnvelope(kind=kind, task_id=job, worker_name=lease_owner, lease_token=lease_token)

    def _renew_active_leases(self) -> None:
        """长任务运行期间由父进程续租，避免五分钟后被误回收。"""

        expires_at = datetime.now(UTC) + timedelta(seconds=self.lease_ttl_seconds)
        try:
            with managed_session() as session:
                for record in self._children.values():
                    if record.busy_with_task is None or record.busy_with_kind is None:
                        continue
                    model = DataIngestionJob if record.busy_with_kind == QUEUE_KIND_MARKET else BacktestJob
                    session.execute(
                        update(model)
                        .where(model.id == record.busy_with_task)
                        .where(model.status == "running")
                        .where(model.lease_owner == record.busy_lease_token)
                        .where(model.lease_expires_at > datetime.now(UTC))
                        .values(lease_expires_at=expires_at)
                    )
                session.commit()
        except (OperationalError, InterfaceError, PoolTimeoutError):
            raise
        except Exception as exc:
            logger.warning("续租在途任务失败: {}", exc)

    def _pick_lease_owner(self, kind: str) -> str | None:
        """从空闲子进程池里取一个 worker 名；若没空闲子进程则返回 None。"""
        while self._free_child_pids:
            pid = self._free_child_pids[0]
            record = self._children.get(pid)
            if record is None or not record.process.is_alive():
                self._free_child_pids.pop(0)
                continue
            return record.worker_name
        return None

    def _claim_ingestion_job(
        self,
        session,
        lease_owner: str,
        lease_expires_at: datetime,
    ) -> int | None:
        """用 SKIP LOCKED 领取一个 queued 行情任务。"""

        return self._claim_ingestion_job_on_session(session, lease_owner, lease_expires_at)

    def _claim_ingestion_job_on_session(
        self,
        session,
        lease_owner: str,
        lease_expires_at: datetime,
    ) -> int | None:
        """与 :meth:`_claim_ingestion_job` 同语义，但允许调用方传入任意 Session。"""

        statement = (
            select(DataIngestionJob)
            .where(DataIngestionJob.status == "queued")
            .order_by(DataIngestionJob.priority.desc(), DataIngestionJob.requested_at, DataIngestionJob.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        statement = self._apply_task_run_filter(statement, DataIngestionJob)
        job = session.scalars(statement).first()
        if job is None:
            session.rollback()
            return None
        job.status = "running"
        job.started_at = job.started_at or datetime.now(UTC)
        job.lease_owner = lease_owner
        job.lease_expires_at = lease_expires_at
        return int(job.id)

    def _claim_backtest_job(
        self,
        session,
        lease_owner: str,
        lease_expires_at: datetime,
    ) -> int | None:
        return self._claim_backtest_job_on_session(session, lease_owner, lease_expires_at)

    def _claim_backtest_job_on_session(
        self,
        session,
        lease_owner: str,
        lease_expires_at: datetime,
    ) -> int | None:
        """用 SKIP LOCKED 领取一个 queued 回测任务。"""

        statement = (
            select(BacktestJob)
            .where(BacktestJob.status == "queued")
            .order_by(BacktestJob.submitted_at, BacktestJob.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        statement = self._apply_task_run_filter(statement, BacktestJob)
        job = session.scalars(statement).first()
        if job is None:
            session.rollback()
            return None
        job.status = "running"
        job.started_at = job.started_at or datetime.now(UTC)
        job.lease_owner = lease_owner
        job.lease_expires_at = lease_expires_at
        return int(job.id)

    def _drain_results(self) -> None:
        """消费子进程汇报结果，并把对应子进程重新放回空闲池。"""

        while True:
            try:
                result = self._result_queue.get_nowait()
            except multiprocessing.queues.Empty:
                return
            self._handle_result(result)

    def _handle_result(self, result: TaskResult) -> None:
        """处理单条子进程回报。"""

        record = self._children_by_worker_name.get(result.worker_name)
        if record is None or (record.busy_with_kind, record.busy_with_task, record.busy_lease_token) != (result.kind, result.task_id, result.lease_token):
            logger.warning("丢弃过期或重复的 worker 结果: task_id={} worker={}", result.task_id, result.worker_name)
            return
        record.busy_with_task = None
        record.busy_with_kind = None
        record.busy_lease_token = None
        if record.process.pid not in self._free_child_pids:
            self._free_child_pids.append(record.process.pid)

        if result.status == "succeeded":
            self._clear_terminal_lease(result.kind, result.task_id, result.lease_token)
            self._tasks_completed += 1
            self._last_completed_at = datetime.now(UTC)
            logger.info(
                "WorkPool 任务成功: kind={} task_id={} status={}",
                result.kind,
                result.task_id,
                result.status,
            )
            return
        if result.status == "lease_lost":
            # 父进程可能在子进程执行前已回收租约；不需要额外动作。
            logger.warning(
                "WorkPool 任务 lease_lost: kind={} task_id={}",
                result.kind,
                result.task_id,
            )
            return
        # failed：业务层 service 已经在数据库写明状态；这里只记录统计。
        self._tasks_failed += 1
        self._last_completed_at = datetime.now(UTC)
        logger.error(
            "WorkPool 任务失败: kind={} task_id={} error={}",
            result.kind,
            result.task_id,
            result.error,
        )

    def _clear_terminal_lease(self, kind: str, task_id: int, lease_token: str) -> None:
        """业务状态机已落终态后清空运行租约，保留审计状态。"""

        try:
            with managed_session() as session:
                model = DataIngestionJob if kind == QUEUE_KIND_MARKET else BacktestJob
                session.execute(
                    update(model)
                    .where(model.id == task_id, model.lease_owner == lease_token)
                    .where(model.status.in_(("succeeded", "completed", "skipped", "failed", "partially_failed", "cancelled")))
                    .values(lease_owner="", lease_expires_at=None)
                )
                session.commit()
        except Exception as exc:
            logger.warning("清理终态任务租约失败: kind={} task_id={} error={}", kind, task_id, exc)

    # ------------------------------------------------------------------
    # 租约超时回收
    # ------------------------------------------------------------------
    def _release_expired_leases(self) -> None:
        """把 lease_expires_at < now 的 running 行释放回 queued。"""

        now = datetime.now(UTC)
        try:
            with managed_session() as session:
                for kind in self.enabled_queues:
                    model = _queue_model(kind)
                    statement = (
                        update(model)
                        .where(model.status == "running")
                        .where(model.lease_expires_at.is_not(None))
                        .where(model.lease_expires_at < now)
                    )
                    statement = self._apply_task_run_filter(statement, model)
                    rows = session.execute(
                        statement.values(
                            status="queued",
                            lease_owner="",
                            lease_expires_at=None,
                        ).returning(model.id)
                    ).all()
                    if rows:
                        self._lease_reclaimed += len(rows)
                        logger.warning(
                            "WorkPool 回收过期租约: kind={} count={}",
                            model.__tablename__,
                            len(rows),
                        )
                session.commit()
        except (OperationalError, InterfaceError, PoolTimeoutError):
            raise
        except Exception as exc:
            logger.exception("扫描过期租约失败: error={}", exc)

    def _release_lease(self, kind: str, task_id: int, lease_token: str) -> None:
        """强制释放指定任务的租约（派发失败兜底）。"""

        with managed_session() as session:
            model = DataIngestionJob if kind == QUEUE_KIND_MARKET else BacktestJob
            session.execute(
                update(model)
                .where(model.id == task_id, model.lease_owner == lease_token, model.status == "running")
                .values(
                    status="queued",
                    lease_owner="",
                    lease_expires_at=None,
                )
            )
            session.commit()

    # ------------------------------------------------------------------
    # 心跳
    # ------------------------------------------------------------------
    def _maybe_heartbeat(self) -> None:
        now = time.monotonic()
        if now - self._last_heartbeat_at < HEARTBEAT_INTERVAL_SECONDS:
            return
        self._last_heartbeat_at = now
        snapshot = self.snapshot()
        if self._heartbeat_callback is not None:
            try:
                self._heartbeat_callback(snapshot)
                return
            except Exception as exc:
                logger.exception("心跳回调执行失败: error={}", exc)
        self._record_default_heartbeat(snapshot)

    def _record_default_heartbeat(self, snapshot: PoolSnapshot) -> None:
        from strategy_studio.domains.platform_ops import record_platform_heartbeat

        details = _json_safe(dataclasses.asdict(snapshot))
        details["active_jobs"] = snapshot.active_market_data + snapshot.active_backtest
        try:
            record_platform_heartbeat("worker", details)
        except Exception as exc:
            logger.warning("worker 心跳写入失败: {}", exc)

    # ------------------------------------------------------------------
    # 状态快照
    # ------------------------------------------------------------------
    def snapshot(self) -> PoolSnapshot:
        active_market = sum(
            1 for record in self._children.values()
            if record.busy_with_kind == QUEUE_KIND_MARKET
        )
        active_backtest = sum(
            1 for record in self._children.values()
            if record.busy_with_kind == QUEUE_KIND_BACKTEST
        )
        return PoolSnapshot(
            pid=os.getpid(),
            max_processes=self.max_processes,
            children=[
                {
                    "pid": record.process.pid,
                    "worker_name": record.worker_name,
                    "alive": record.process.is_alive(),
                    "busy_with_task": record.busy_with_task,
                    "busy_with_kind": record.busy_with_kind,
                    "started_at": record.started_at.isoformat(sep=" "),
                }
                for record in self._children.values()
            ],
            active_market_data=active_market,
            active_backtest=active_backtest,
            last_dispatched_at=self._last_dispatched_at,
            last_completed_at=self._last_completed_at,
            lease_reclaimed=self._lease_reclaimed,
            tasks_dispatched=self._tasks_dispatched,
            tasks_completed=self._tasks_completed,
            tasks_failed=self._tasks_failed,
        )

    # ------------------------------------------------------------------
    # 信号处理
    # ------------------------------------------------------------------
    def _install_signal_handlers(self) -> None:
        def _handle_signal(signum, _frame):
            logger.warning("WorkPool 收到信号 {}，准备优雅退出", signum)
            self.request_stop()

        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(signum, _handle_signal)
            except (ValueError, OSError):
                # 某些运行环境（例如 PyInstaller 子进程）不支持注册 signal。
                pass

    @staticmethod
    def _close_queue_resource(queue_obj) -> None:
        """父进程收尾时关闭 Queue 管道与 feeder thread。"""

        try:
            queue_obj.close()
        except (AttributeError, OSError, ValueError):
            pass
        try:
            queue_obj.join_thread()
        except (AttributeError, AssertionError, OSError, RuntimeError, ValueError):
            pass


# ----------------------------------------------------------------------
# 导出
# ----------------------------------------------------------------------
__all__ = [
    "WorkPool",
    "PoolSnapshot",
    "HARD_MAX_PROCESSES",
    "DEFAULT_LEASE_TTL_SECONDS",
    "DEFAULT_POLL_INTERVAL_SECONDS",
    "QUEUE_KIND_MARKET",
    "QUEUE_KIND_BACKTEST",
]
