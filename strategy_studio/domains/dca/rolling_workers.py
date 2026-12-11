"""滚动定投的有界计算队列；Windows spawn 子进程仅初始化一次只读行情。"""
from collections import deque
from concurrent.futures import CancelledError, ProcessPoolExecutor, TimeoutError
from dataclasses import dataclass
from datetime import date
from itertools import islice
import multiprocessing
import os

from strategy_studio.domains.dca.engine import DcaCheckpointEvaluator

MAX_WORKERS = 4
PARALLEL_MIN_WORK = 350_000
BATCH_SIZE = 4
_worker = None


@dataclass(frozen=True)
class RollingTask:
    index: int
    start: date
    checkpoints: frozenset[date]


def worker_count(work: int, task_count: int) -> int:
    cores = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    if work < PARALLEL_MIN_WORK or multiprocessing.current_process().daemon:
        return 1
    return min(MAX_WORKERS, max(1, cores // 2), max(1, task_count))


def _initialize(prices, settings, rule, stopped, opening_input):
    global _worker
    _worker = DcaCheckpointEvaluator(prices["target"], prices["reference"], settings, order_rule=rule,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], cancelled=stopped,
        opening_input=opening_input)


def _calculate(evaluator, task):
    if evaluator.cancelled is not None and evaluator.cancelled.is_set():
        raise CancelledError()
    result = evaluator.calculate(task.start, task.checkpoints)
    # 不跨进程重复传输每条路径的行情元数据、参数与交易规则。
    return task.index, {"strategies": result["strategies"], "curves": result["curves"]}


def _batch(tasks):
    return [_calculate(_worker, task) for task in tasks]


def iterate_calculations(tasks, evaluator, prices, settings, rule, workers, cancelled, opening_input=None):
    """按任务原顺序交付；最多 2 × workers 批在途，等待时交还控制权。"""
    if workers == 1:
        for task in tasks:
            if cancelled.is_set():
                raise CancelledError()
            yield _calculate(evaluator, task)
        return
    context = multiprocessing.get_context("spawn")
    stopped = context.Event()
    pool = ProcessPoolExecutor(max_workers=workers, mp_context=context, initializer=_initialize,
        initargs=(prices, settings, rule, stopped, opening_input))
    pending = deque()
    iterator = iter(tasks)
    batch_size = max(BATCH_SIZE, min(16, len(tasks) // max(1, workers * 4)))

    def submit():
        batch = tuple(islice(iterator, batch_size))
        if batch:
            pending.append(pool.submit(_batch, batch))

    try:
        for _ in range(workers * 2):
            submit()
        while pending:
            if cancelled.is_set():
                raise CancelledError()
            try:
                batch = pending[0].result(timeout=.1)
            except TimeoutError:
                yield None
                continue
            pending.popleft()
            submit()
            for result in batch:
                if cancelled.is_set():
                    raise CancelledError()
                yield result
    finally:
        stopped.set()
        for future in pending:
            future.cancel()
        # 保持调用方的计算槽位，直到子进程全部退出，取消后不留下后台计算。
        pool.shutdown(wait=True, cancel_futures=True)
