"""任务执行的进度输出端口，由 CLI 或其他宿主提供实现。"""
from typing import Any, Protocol


class TaskProgress(Protocol):
    def print(self, message: str) -> None: ...

    def add_task(self, title: str, *, total: float | None) -> Any: ...

    def update(
        self, handle: Any, *, advance: float = 0,
        completed: float | None = None, description: str | None = None,
    ) -> None: ...

    def finish(self, handle: Any, *, message: str | None = None) -> None: ...

    def update_derivative_dashboard(
        self, snapshot: dict[str, object], *, force: bool = False,
    ) -> bool: ...

    def clear_derivative_dashboard(self) -> None: ...
