from __future__ import annotations

"""CLI 任务执行进度展示。"""

import os
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ProgressTaskHandle:
    task_id: Any
    title: str
    last_description: str = ""


class CliTaskProgress:
    """统一 CLI 进度展示；TTY 使用 Rich 固定面板，其他场景退化为文本。"""

    def __init__(self, *, display_mode: str = "compact") -> None:
        normalized_display_mode = str(display_mode or "compact").strip().lower()
        if normalized_display_mode not in {"compact", "detailed", "plain"}:
            raise ValueError("display_mode 仅支持 compact、detailed 或 plain。")
        self.display_mode = normalized_display_mode
        self._rich_available = False
        self._progress = None
        self._console = None
        self._live = None
        self._handles: dict[Any, ProgressTaskHandle] = {}
        self._events: list[str] = []
        self._derivative_dashboard: dict[str, object] | None = None
        self._last_dashboard_refresh_at = 0.0
        # 日志重定向、CI 和 dumb terminal 必须保留可检索的逐行文本，不能输出 ANSI
        # 重绘控制码。现代 Windows Terminal / PowerShell 均可安全使用不带 spinner 的
        # Rich Live 面板；此前仅因 spinner 的 GBK 兼容问题而禁用 Rich。
        if (
            self.display_mode == "plain"
            or not sys.stdout.isatty()
            or os.environ.get("TERM", "").lower() == "dumb"
        ):
            return
        try:
            from rich.console import Console, Group
            from rich.live import Live
            from rich.panel import Panel
            from rich.progress_bar import ProgressBar
            from rich.progress import (
                BarColumn,
                Progress,
                TaskProgressColumn,
                TextColumn,
                TimeElapsedColumn,
            )
            from rich.table import Table

            self._console = Console()
            self._progress = Progress(
                TextColumn("[progress.description]{task.description}"),
                BarColumn(bar_width=28),
                TaskProgressColumn(),
                TimeElapsedColumn(),
                console=self._console,
                auto_refresh=False,
            )
            self._group_type = Group
            self._panel_type = Panel
            self._table_type = Table
            self._progress_bar_type = ProgressBar
            self._live = Live(
                self._build_live_renderable(),
                console=self._console,
                refresh_per_second=4,
                transient=False,
            )
            self._rich_available = True
        except Exception:
            self._rich_available = False

    def __enter__(self) -> "CliTaskProgress":
        if self._rich_available and self._live is not None:
            try:
                self._live.start(refresh=True)
            except Exception:
                # 控制台能力被宿主误报、或已有第三方 Live 占用时，任务本身仍必须
                # 可运行；切回文本而不是让展示层终止数据任务。
                self._rich_available = False
                self._live = None
        return self

    @property
    def is_interactive(self) -> bool:
        """当前是否正在使用 Rich TTY 展示。"""

        return self._rich_available

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._rich_available and self._live is not None:
            try:
                self._live.stop()
            except Exception:
                pass

    def print(self, message: str) -> None:
        if self._rich_available and self._console is not None:
            # Live 运行中不能把阶段消息直接写到 Console，否则仍会产生滚屏。
            # 保留最近事件供用户查看，完整可检索日志仍由 loguru 负责。
            self._events.append(str(message))
            self._events = self._events[-6:]
            self._refresh_live(force=True)
            return
        print(message)

    def add_task(self, title: str, *, total: float | None) -> ProgressTaskHandle:
        if self._rich_available and self._progress is not None:
            task_id = self._progress.add_task(title, total=total)
        else:
            task_id = len(self._handles) + 1
            print(f"[开始] {title}")
        handle = ProgressTaskHandle(task_id=task_id, title=title, last_description=title)
        self._handles[task_id] = handle
        self._refresh_live(force=True)
        return handle

    def update(
        self,
        handle: ProgressTaskHandle,
        *,
        advance: float = 0,
        completed: float | None = None,
        description: str | None = None,
    ) -> None:
        if self._rich_available and self._progress is not None:
            kwargs: dict[str, object] = {}
            if description is not None:
                kwargs["description"] = description
            if completed is not None:
                kwargs["completed"] = completed
            if advance:
                kwargs["advance"] = advance
            self._progress.update(handle.task_id, **kwargs)
            if description is not None:
                handle.last_description = description
            self._refresh_live()
            return
        if description and description != handle.last_description:
            print(description)
            handle.last_description = description

    def finish(self, handle: ProgressTaskHandle, *, message: str | None = None) -> None:
        if self._rich_available and self._progress is not None:
            task_total = self._progress.tasks[handle.task_id].total
            if task_total is not None:
                self._progress.update(handle.task_id, completed=task_total)
        if message and message != handle.last_description:
            self.print(message)
            handle.last_description = message
        self._refresh_live(force=True)

    @contextmanager
    def operation(self, title: str):
        """为没有细粒度回调的同步命令提供可见的运行生命周期。"""

        # 直接 CLI 命令的非交互输出是已有脚本契约；不要额外插入“开始/完成”行。
        if not self._rich_available:
            yield self
            return
        handle = self.add_task(title, total=None)
        try:
            yield self
        except BaseException:
            self.finish(handle, message=f"{title}：失败或已中断")
            raise
        else:
            self.finish(handle, message=f"{title}：完成")

    def update_derivative_dashboard(self, snapshot: dict[str, object], *, force: bool = False) -> bool:
        """更新全市场派生的固定面板；非交互终端返回 ``False`` 让调用方打印文本。"""

        if not self._rich_available or self._live is None:
            return False
        self._derivative_dashboard = dict(snapshot)
        self._refresh_live(force=force)
        return True

    def clear_derivative_dashboard(self) -> None:
        if self._derivative_dashboard is None:
            return
        self._derivative_dashboard = None
        self._refresh_live(force=True)

    def _refresh_live(self, *, force: bool = False) -> None:
        if not self._rich_available or self._live is None:
            return
        now = time.monotonic()
        # 业务回调可能在一个分片内连续完成数十个 Future；最多 4Hz 重绘即可，
        # 避免展示层反过来抢占计算线程。
        if not force and now - self._last_dashboard_refresh_at < 0.25:
            return
        self._last_dashboard_refresh_at = now
        self._live.update(self._build_live_renderable(), refresh=True)

    def _build_live_renderable(self):
        renderables: list[object] = []
        # 全市场派生已有专用 compact 仪表盘时，隐藏通用任务条，避免同一总量
        # 出现两次而分散注意力。
        if self._progress is not None and not (
            self.display_mode == "compact" and self._derivative_dashboard is not None
        ):
            renderables.append(self._progress)
        dashboard = self._build_derivative_dashboard()
        if dashboard is not None:
            renderables.append(dashboard)
        events = self._build_events_panel() if self.display_mode == "detailed" else None
        if events is not None:
            renderables.append(events)
        return self._group_type(*renderables) if renderables else ""

    def _build_events_panel(self):
        if not self._events:
            return None
        table = self._table_type.grid(expand=True)
        table.add_column()
        for message in self._events:
            table.add_row(message)
        return self._panel_type(table, title="最近事件", border_style="dim", expand=False)

    def _build_derivative_dashboard(self):
        if self._derivative_dashboard is None:
            return None
        if self.display_mode == "compact":
            return self._build_compact_derivative_dashboard()
        return self._build_detailed_derivative_dashboard()

    def _build_compact_derivative_dashboard(self):
        snapshot = self._derivative_dashboard or {}
        table = self._table_type.grid(expand=True, padding=(0, 1))
        table.add_column(style="bold cyan", no_wrap=True)
        table.add_column(ratio=1)
        table.add_column(no_wrap=True, justify="right")
        overall_completed = int(snapshot.get("overall_completed") or 0)
        overall_total = max(0, int(snapshot.get("overall_total") or 0))
        remaining_work = max(0, int(snapshot.get("remaining_work") or (overall_total - overall_completed)))
        percent = (overall_completed / overall_total * 100.0) if overall_total else 0.0
        eta = str(snapshot.get("overall_eta") or "正在校准 ETA")
        finish_time = str(snapshot.get("estimated_finish") or "-")
        table.add_row(
            "预计完成",
            eta,
            f"完成时刻 {finish_time}",
        )
        table.add_row(
            "总进度",
            self._progress_bar_type(total=max(1, overall_total), completed=overall_completed, width=36),
            f"{overall_completed}/{overall_total} · 剩余 {remaining_work} ({percent:.1f}%)",
        )
        calculation_total = int(snapshot.get("calculation_total") or 0)
        if calculation_total:
            table.add_row(
                "计算",
                self._progress_bar_type(
                    total=max(1, calculation_total),
                    completed=int(snapshot.get("calculated") or 0),
                    width=36,
                ),
                f"{int(snapshot.get('calculated') or 0)}/{calculation_total}",
            )
        persist_total = int(snapshot.get("persist_total") or 0)
        persist_completed = int(snapshot.get("persist_completed") or 0)
        persist_label = "等待当前分片" if not persist_completed else f"完成 {persist_completed}/{persist_total}"
        if persist_total:
            table.add_row(
                "写库",
                persist_label,
                f"成功 {int(snapshot.get('persisted') or 0)} · 事务 "
                f"{int(snapshot.get('persist_transactions_completed') or 0)}/"
                f"{int(snapshot.get('persist_transactions_total') or 0)}",
            )
        table.add_row(
            "当前工作",
            str(snapshot.get("compact_status") or snapshot.get("detail") or "正在准备"),
            f"跳过 {int(snapshot.get('skipped') or 0)} · 失败 {int(snapshot.get('failed') or 0)}",
        )
        resources = str(snapshot.get("compact_resources") or "")
        if resources:
            table.add_row("资源", resources, "")
        phase = str(snapshot.get("phase") or "派生")
        title = f"{snapshot.get('task_name') or '任务'} · {phase}"
        return self._panel_type(table, title=title, border_style="cyan", expand=False)

    def _build_detailed_derivative_dashboard(self):
        snapshot = self._derivative_dashboard
        table = self._table_type.grid(expand=True, padding=(0, 1))
        table.add_column(style="bold cyan", no_wrap=True)
        table.add_column()
        overall_completed = int(snapshot.get("overall_completed") or 0)
        overall_total = max(0, int(snapshot.get("overall_total") or 0))
        percent = (overall_completed / overall_total * 100.0) if overall_total else 0.0
        table.add_row(
            "总体",
            f"{overall_completed}/{overall_total} ({percent:.1f}%)  "
            f"跳过 {int(snapshot.get('skipped') or 0)}  失败 {int(snapshot.get('failed') or 0)}",
        )
        calculation_total = int(snapshot.get("calculation_total") or 0)
        if calculation_total:
            table.add_row(
                "计算",
                f"{int(snapshot.get('calculated') or 0)}/{calculation_total}  "
                f"{snapshot.get('calculation_eta') or 'ETA 采样中'}",
            )
        persist_total = int(snapshot.get("persist_total") or 0)
        if persist_total:
            table.add_row(
                "写库",
                f"完成 {int(snapshot.get('persist_completed') or 0)}/{persist_total}  "
                f"成功 {int(snapshot.get('persisted') or 0)}  "
                f"事务 {int(snapshot.get('persist_transactions_completed') or 0)}/"
                f"{int(snapshot.get('persist_transactions_total') or 0)}  "
                f"{snapshot.get('persist_eta') or 'ETA 采样中'}",
            )
        chunk_total = int(snapshot.get("chunks_total") or 0)
        if chunk_total:
            table.add_row(
                "分片",
                f"{int(snapshot.get('chunk_index') or 0)}/{chunk_total}  "
                f"当前 {int(snapshot.get('chunk_symbols') or 0)} 合约",
            )
        detail = str(snapshot.get("detail") or "")
        if detail:
            table.add_row("状态", detail)
        current_symbol = str(snapshot.get("current_symbol") or "")
        if current_symbol:
            table.add_row("当前", current_symbol)
        resources = str(snapshot.get("resources") or "")
        if resources:
            table.add_row("资源", resources)
        phase = str(snapshot.get("phase") or "派生")
        title = f"{snapshot.get('task_name') or '任务'} · {phase}"
        return self._panel_type(table, title=title, border_style="cyan", expand=False)
