from __future__ import annotations
from strategy_studio.application.use_cases.dca_pools import history_calculation

'合约池定投后台执行，生命周期由应用宿主管理。'

from threading import Event, Thread
from uuid import uuid4
from loguru import logger
from strategy_studio.application.use_cases import dca_rolling
from strategy_studio.persistence.repositories import dca_pools as repo

class PoolWorker:
    """独立于 HTTP 连接；每个任务串行，租约每两秒续期。"""
    def __init__(self):
        self.stop = Event()
        self.thread = Thread(target=self.loop, name="dca-pool-worker", daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=10)

    def loop(self):
        while not self.stop.is_set():
            owner = str(uuid4())
            try:
                job_id = repo.claim(owner)
                if job_id:
                    self.run(job_id, owner)
                    continue
            except Exception:
                logger.exception("股票池定投队列读取失败，请确认数据库迁移已完成")
            self.stop.wait(2)

    def run(self, job_id, owner):
        cancelled, finished = Event(), Event()
        stream = [None]
        def keep_alive():
            while not finished.wait(2):
                try:
                    valid = not self.stop.is_set() and repo.heartbeat(job_id, owner)
                except Exception:
                    valid = False
                if not valid:
                    cancelled.set()
                    if stream[0] is not None:
                        stream[0].close()
                    return
        heartbeat = Thread(target=keep_alive, daemon=True)
        heartbeat.start()
        try:
            while not cancelled.is_set() and not self.stop.is_set():
                item = repo.next_item(job_id, owner)
                if item is None:
                    break
                try:
                    result, snapshot = None, None
                    if item["mode"] == "history":
                        result, snapshot = history_calculation(item["symbol"], item["parameters"])
                        state = "succeeded" if any(r["status"] == "ok" for r in result["strategies"]) else "insufficient"
                        reason = None if state == "succeeded" else "区间内没有可计算的行情或定投交易。"
                    else:
                        context = dca_rolling.get_dca_rolling_context(symbol=item["symbol"], **item["parameters"])
                        state, reason = "insufficient", context.get("reason")
                        if context["status"] == "ready" and not cancelled.is_set():
                            result = context.get("result")
                            if not result:
                                stream[0] = dca_rolling.stream_dca_rolling(symbol=item["symbol"], fingerprint=context["fingerprint"], wait_for_slot=True, **item["parameters"])
                                for event in stream[0]:
                                    if event["type"] == "error":
                                        raise ValueError(event["message"])
                                    if event["type"] == "result":
                                        result = event["data"]
                                    else:
                                        repo.save_item(job_id, owner, item["id"], progress=min(99, event.get("progress_pct", 0)))
                                if result is None and not cancelled.is_set():
                                    raise ValueError("计算结束但未返回完整结果。")
                            state, reason = "succeeded", None
                    if not cancelled.is_set():
                        repo.save_item(job_id, owner, item["id"], status=state, result=result, snapshot=snapshot, reason=reason, progress=100)
                except Exception as exc:
                    logger.exception("股票池定投计算失败: {}", item["symbol"])
                    missing = str(exc) in ("当前标的没有本地日线，请先同步行情。", "当前标的没有本地历史日线。")
                    repo.save_item(job_id, owner, item["id"], status="insufficient" if missing else "failed", reason=str(exc)[:1000], progress=100)
                finally:
                    if stream[0] is not None:
                        stream[0].close()
                        stream[0] = None
        finally:
            finished.set()
            heartbeat.join(timeout=5)
            repo.stop_job(job_id, owner)
