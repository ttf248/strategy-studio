from __future__ import annotations

"""长耗时任务的协作式取消工具。"""

from collections.abc import Callable


CancelCallback = Callable[[], bool]
ProgressCallback = Callable[[float], None]


class BacktestCancelled(RuntimeError):
    """回测任务收到取消请求时，用受控异常提前中断后续流程。"""


def raise_if_cancelled(should_cancel: CancelCallback | None) -> None:
    if should_cancel is not None and should_cancel():
        raise BacktestCancelled("任务已按取消请求停止。")


def emit_progress(on_progress: ProgressCallback | None, fraction: float) -> None:
    if on_progress is not None:
        on_progress(max(0.0, min(1.0, float(fraction))))
