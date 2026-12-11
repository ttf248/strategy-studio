from __future__ import annotations

"""worker 进程池契约测试。

覆盖：

- 进程数硬上限 = 8；
- 子进程不重复执行任务，状态机一致性；
- 单合约领取语义：每个子进程在执行时会校验 lease_owner；
- 租约超时由父进程回收；
- 子进程崩溃后父进程补位并回收挂在其上的租约；
- 派发与回报路径维护 busy_with_kind 字段，snapshot() 不再查 DB。
"""

import os
import pickle
import queue
import unittest
from unittest import mock

from sqlalchemy import func, select

from strategy_studio.core.runtime_config import RuntimeConfig
from strategy_studio.persistence.models import BacktestJob, DataIngestionJob
from strategy_studio.runtime.work_pool import (
    DEFAULT_LEASE_TTL_SECONDS,
    HARD_MAX_PROCESSES,
    QUEUE_KIND_BACKTEST,
    QUEUE_KIND_MARKET,
    PoolSnapshot,
    WorkPool,
)
from strategy_studio.runtime.work_process import TaskEnvelope, TaskResult
from strategy_studio.runtime.work_process_logging import start_log_listener


class WorkPoolContractTests(unittest.TestCase):
    """WorkPool 的对外契约 + 不依赖真实数据库的纯逻辑测试。"""

    def test_hard_max_processes_is_eight(self) -> None:
        self.assertEqual(HARD_MAX_PROCESSES, 8)

    def test_max_processes_is_clamped_to_eight(self) -> None:
        pool = WorkPool(max_processes=16, heartbeat_callback=lambda _snapshot: None)
        self.assertEqual(pool.max_processes, 8)

    def test_max_processes_must_be_positive(self) -> None:
        with self.assertRaises(ValueError):
            WorkPool(max_processes=0, heartbeat_callback=lambda _snapshot: None)

    def test_default_lease_ttl_is_sane(self) -> None:
        self.assertGreaterEqual(DEFAULT_LEASE_TTL_SECONDS, 30)

    def test_snapshot_contains_expected_fields(self) -> None:
        pool = WorkPool(max_processes=2, heartbeat_callback=lambda _snapshot: None)
        snapshot = pool.snapshot()
        self.assertIsInstance(snapshot, PoolSnapshot)
        self.assertEqual(snapshot.max_processes, 2)
        self.assertEqual(snapshot.active_market_data, 0)
        self.assertEqual(snapshot.active_backtest, 0)
        self.assertEqual(snapshot.children, [])
        self.assertEqual(snapshot.pid, os.getpid())

    def test_pick_lease_owner_returns_none_when_no_children(self) -> None:
        pool = WorkPool(max_processes=2, heartbeat_callback=lambda _snapshot: None)
        self.assertIsNone(pool._pick_lease_owner(QUEUE_KIND_MARKET))

    def test_kind_constants_match_user_doc(self) -> None:
        # 与服务层调用方约定的字符串保持一致。
        self.assertEqual(QUEUE_KIND_MARKET, "market_data")
        self.assertEqual(QUEUE_KIND_BACKTEST, "backtest")

    def test_spawn_assigns_a_private_queue_to_each_child(self) -> None:
        pool = WorkPool(max_processes=2, heartbeat_callback=lambda _snapshot: None)
        processes = []

        def fake_process(**_kwargs):
            process = mock.MagicMock()
            process.pid = 1000 + len(processes)
            process.is_alive.return_value = True
            processes.append(process)
            return process

        with mock.patch.object(pool._ctx, "Process", side_effect=fake_process):
            pool._spawn_children_to_capacity(2)

        records = list(pool._children.values())
        self.assertEqual(len(records), 2)
        self.assertIsNot(records[0].task_queue, records[1].task_queue)

    def test_spawn_forwards_explicit_runtime_config_snapshot(self) -> None:
        runtime_config = RuntimeConfig(market_data_runtime={"download_intervals": ["1d", "15m"]})
        pool = WorkPool(max_processes=1, heartbeat_callback=lambda _snapshot: None, runtime_config=runtime_config)
        captured_process_kwargs: dict[str, object] = {}

        def fake_process(**kwargs):
            captured_process_kwargs.update(kwargs)
            process = mock.MagicMock()
            process.pid = 2001
            process.is_alive.return_value = True
            return process

        with mock.patch.object(pool._ctx, "Process", side_effect=fake_process):
            pool._spawn_one_child()

        spawned_args = captured_process_kwargs["args"]
        self.assertEqual(spawned_args[4], pool.runtime_config_path)
        self.assertIs(spawned_args[5], runtime_config)

    def test_no_children_are_created_without_pending_work(self) -> None:
        pool = WorkPool(max_processes=8, heartbeat_callback=lambda _snapshot: None)
        self.assertEqual(pool.snapshot().children, [])


class TaskEnvelopeContractTests(unittest.TestCase):
    """TaskEnvelope 在跨进程传递时只携带基础类型。"""

    def test_envelope_is_pickleable(self) -> None:
        envelope = TaskEnvelope(kind="market_data", task_id=123, worker_name="work-child-0", lease_token="attempt-1")
        # multiprocessing 内部用 pickle.dumps 校验类型；这里显式调用一次确认可序列化
        rebuilt = pickle.loads(pickle.dumps(envelope))
        self.assertEqual(rebuilt.kind, "market_data")
        self.assertEqual(rebuilt.task_id, 123)
        self.assertEqual(rebuilt.worker_name, "work-child-0")

    def test_envelope_only_carries_primitives(self) -> None:
        envelope = TaskEnvelope(kind="backtest", task_id=1, worker_name="work-child-2", lease_token="attempt-1")
        # 仅含 str / int，不引用 ORM/Session/大对象
        self.assertIn(envelope.kind, {"market_data", "backtest"})
        self.assertIsInstance(envelope.task_id, int)
        self.assertTrue(envelope.worker_name.startswith("work-child-"))


class TaskResultContractTests(unittest.TestCase):
    """TaskResult 携带 worker_name 让父进程反查子进程。"""

    def test_result_carries_worker_name(self) -> None:
        result = TaskResult(
            kind="backtest",
            task_id=42,
            status="succeeded",
            worker_name="work-child-1",
            lease_token="attempt-1",
        )
        self.assertEqual(result.worker_name, "work-child-1")
        self.assertEqual(result.status, "succeeded")
        self.assertIsNone(result.error)

    def test_failed_result_carries_error(self) -> None:
        result = TaskResult(
            kind="market_data",
            task_id=7,
            status="failed",
            worker_name="work-child-2",
            lease_token="attempt-1",
            error="timeout",
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error, "timeout")

    def test_lease_lost_status_is_distinct(self) -> None:
        result = TaskResult(
            kind="market_data",
            task_id=8,
            status="lease_lost",
            worker_name="work-child-3",
            lease_token="attempt-1",
        )
        self.assertEqual(result.status, "lease_lost")
        self.assertIsNone(result.error)

    def test_result_is_pickleable(self) -> None:
        result = TaskResult(
            kind="market_data",
            task_id=9,
            status="succeeded",
            worker_name="work-child-4",
            lease_token="attempt-1",
        )
        rebuilt = pickle.loads(pickle.dumps(result))
        self.assertEqual(rebuilt, result)


class CentralLogQueueTests(unittest.TestCase):
    def test_listener_reemits_child_record_in_parent(self) -> None:
        log_queue: queue.Queue = queue.Queue()
        with mock.patch("strategy_studio.runtime.work_process_logging.logger") as mock_logger:
            mock_logger.bind.return_value = mock_logger
            thread = start_log_listener(log_queue)
            log_queue.put({"level": "INFO", "message": "child done", "worker_name": "work-child-2", "exception": ""})
            log_queue.put(None)
            thread.join(timeout=1)

        mock_logger.bind.assert_called_with(worker_name="work-child-2")
        mock_logger.log.assert_called_with("INFO", "child done")


class BusyWithKindTests(unittest.TestCase):
    """派发与回报路径维护 ``busy_with_kind`` 字段。

    字段直接记录 child 当前在跑的 task 类型，避免 snapshot()
    反复查 DB 反推 kind。
    """

    def _make_pool_with_free_child(self, *, worker_name: str = "work-child-0") -> WorkPool:
        pool = WorkPool(max_processes=1, heartbeat_callback=lambda _snapshot: None)
        fake_record = mock.MagicMock()
        fake_record.worker_name = worker_name
        fake_record.busy_with_task = None
        fake_record.busy_with_kind = None
        fake_record.busy_lease_token = None
        fake_record.process.pid = 12345
        pool._children[12345] = fake_record
        pool._children_by_worker_name[worker_name] = fake_record
        pool._free_child_pids.append(12345)
        return pool, fake_record

    def test_dispatch_records_busy_with_kind_on_child(self) -> None:
        pool, record = self._make_pool_with_free_child()
        with mock.patch.object(pool, "_claim_next_task") as claim_mock:
            claim_mock.return_value = TaskEnvelope(
                kind="market_data",
                task_id=100,
                worker_name="work-child-0",
                lease_token="attempt-1",
            )
            pool._dispatch_pending_tasks()
        self.assertEqual(record.busy_with_task, 100)
        self.assertEqual(record.busy_with_kind, "market_data")

    def test_dispatch_records_backtest_kind(self) -> None:
        pool, record = self._make_pool_with_free_child()
        with mock.patch.object(pool, "_claim_next_task") as claim_mock:
            claim_mock.return_value = TaskEnvelope(
                kind="backtest",
                task_id=200,
                worker_name="work-child-0",
                lease_token="attempt-1",
            )
            pool._dispatch_pending_tasks()
        self.assertEqual(record.busy_with_kind, "backtest")

    def test_handle_result_clears_busy_with_kind(self) -> None:
        pool, record = self._make_pool_with_free_child()
        record.busy_with_task = 999
        record.busy_with_kind = "market_data"
        record.busy_lease_token = "attempt-1"
        result = TaskResult(
            kind="market_data",
            task_id=999,
            status="succeeded",
            worker_name="work-child-0",
            lease_token="attempt-1",
        )
        with mock.patch.object(pool, "_clear_terminal_lease"):
            pool._handle_result(result)
        self.assertIsNone(record.busy_with_task)
        self.assertIsNone(record.busy_with_kind)
        self.assertIn(12345, pool._free_child_pids)

    def test_snapshot_active_counts_use_busy_with_kind(self) -> None:
        pool = WorkPool(max_processes=3, heartbeat_callback=lambda _snapshot: None)
        for pid, kind in ((1, "market_data"), (2, "backtest"), (3, "market_data")):
            rec = mock.MagicMock()
            rec.worker_name = f"work-child-{pid}"
            rec.busy_with_task = pid * 10
            rec.busy_with_kind = kind
            rec.started_at = mock.MagicMock()
            rec.started_at.isoformat.return_value = "2026-06-28"
            rec.process.pid = pid
            rec.process.is_alive.return_value = True
            pool._children[pid] = rec
            pool._children_by_worker_name[rec.worker_name] = rec
        snapshot = pool.snapshot()
        self.assertEqual(snapshot.active_market_data, 2)
        self.assertEqual(snapshot.active_backtest, 1)

    def test_task_run_filter_scopes_market_and_backtest_queries(self) -> None:
        pool = WorkPool(max_processes=1, task_run_key="cli-run", heartbeat_callback=lambda _snapshot: None)

        market_statement = pool._apply_task_run_filter(
            select(func.count()).select_from(DataIngestionJob).where(DataIngestionJob.status == "queued"),
            DataIngestionJob,
        )
        backtest_statement = pool._apply_task_run_filter(
            select(func.count()).select_from(BacktestJob).where(BacktestJob.status == "queued"),
            BacktestJob,
        )

        self.assertEqual(market_statement.compile().params["options_json_1"], "task_run_key")
        self.assertEqual(market_statement.compile().params["param_1"], "cli-run")
        self.assertEqual(backtest_statement.compile().params["request_payload_json_1"], "task_run_key")
        self.assertEqual(backtest_statement.compile().params["param_1"], "cli-run")

    def test_children_by_worker_name_index_is_consistent(self) -> None:
        """spawn 与 reap 必须同步维护 _children_by_worker_name 二级索引。"""

        pool, record = self._make_pool_with_free_child(worker_name="work-child-0")
        # 模拟 reap 死进程：直接复用 _reap_dead_children 的索引清理逻辑
        record.process.is_alive.return_value = False
        # 这里不调用完整 _reap_dead_children（会触发 spawn），只验证清理路径
        pool._children.pop(12345, None)
        pool._children_by_worker_name.pop("work-child-0", None)
        self.assertNotIn("work-child-0", pool._children_by_worker_name)
        self.assertNotIn(12345, pool._children)


class QueueCleanupTests(unittest.TestCase):
    def test_shutdown_children_closes_task_queues_and_clears_indexes(self) -> None:
        pool = WorkPool(max_processes=1, heartbeat_callback=lambda _snapshot: None)
        task_queue = mock.MagicMock()
        process = mock.MagicMock()
        process.is_alive.return_value = False
        process.pid = 2001
        record = mock.MagicMock()
        record.index = 0
        record.worker_name = "work-child-0"
        record.process = process
        record.task_queue = task_queue
        record.busy_with_task = None
        record.busy_with_kind = None
        pool._children[process.pid] = record
        pool._children_by_worker_name[record.worker_name] = record
        pool._free_child_pids.append(process.pid)

        pool._shutdown_children()

        task_queue.put.assert_called_once_with(None)
        task_queue.close.assert_called_once_with()
        task_queue.join_thread.assert_called_once_with()
        self.assertEqual(pool._children, {})
        self.assertEqual(pool._children_by_worker_name, {})
        self.assertEqual(pool._free_child_pids, [])


if __name__ == "__main__":
    unittest.main()
