from __future__ import annotations

"""多进程日志桥接：子进程只发消息，后端父进程唯一写文件。

子进程日志通过 :mod:`strategy_studio.logging_utils` 的 4 类分类路由
（http / business / worker / main）写入对应文件，本模块只负责
把子进程事件转成 loguru 记录，由父进程的 sink 统一落盘，避免子进程持有
独立的文件句柄（loguru 的 Queue sink 限制）。
"""

import threading
from pathlib import Path

from loguru import logger

from strategy_studio.core.logging import configure_logging


def configure_parent_logging(log_dir_path: Path | None = None) -> None:
    """复用 :func:`strategy_studio.logging_utils.configure_logging` 的 4 类路由配置。

    WorkPool 父进程与平台运行时启动时都会调用此入口，确保父子进程共用
    同一套文件 sink，避免重复注册或漏配。"""

    target_dir = Path(log_dir_path) if log_dir_path else None
    configure_logging(log_dir_path=target_dir)


def configure_child_logging(process_index: int, log_queue) -> None:
    """把日志转换成可 pickle 的字典后送到父进程。"""

    worker_name = f"work-child-{process_index}"
    logger.remove()

    def queue_sink(message) -> None:
        record = message.record
        log_queue.put(
            {
                "level": record["level"].name,
                "message": record["message"],
                "worker_name": str(record["extra"].get("worker_name") or worker_name),
                "exception": str(record["exception"] or ""),
            }
        )

    logger.add(queue_sink, level="DEBUG", catch=True)
    logger.configure(extra={"worker_name": worker_name})


def start_log_listener(log_queue) -> threading.Thread:
    """消费子进程日志；所有记录最终经过父进程现有 Loguru sink。"""

    def consume() -> None:
        while True:
            payload = log_queue.get()
            if payload is None:
                return
            message = str(payload.get("message") or "")
            exception = str(payload.get("exception") or "")
            if exception:
                message = f"{message}\n{exception}"
            logger.bind(worker_name=payload.get("worker_name") or "work-child").log(
                str(payload.get("level") or "INFO"), message
            )

    thread = threading.Thread(target=consume, name="work-log-listener", daemon=True)
    thread.start()
    return thread


__all__ = ["configure_parent_logging", "configure_child_logging", "start_log_listener"]