"""统一日志路由配置。

后端进程（包括 work 子进程通过父进程转发）写入的日志会按内容分流到
4 个分类文件，每个文件按日期再切子目录，方便按自然日定位历史：

- ``logs/{YYYY-MM-DD}/http.log``：HTTP 中间件记录，含每次请求耗时/状态码
- ``logs/{YYYY-MM-DD}/business.log``：同步 / 回测 / 宏观 / 码表 /
  投资组合快照 等业务事件
- ``logs/{YYYY-MM-DD}/worker.log``：WorkPool 派发与子进程生命周期
- ``logs/{YYYY-MM-DD}/main.log``：启动 / 初始化 / 未分类兜底

日期目录使用本地时间（后端部署机器在 Asia/Shanghai），按天滚动；跨天
sink 关闭旧文件句柄、在新日期目录里开新文件。每个分类保留 N 个日期目录，
由 ``_SINK_SPECS`` 定义（http / main = 14 天，业务类 = 30 天）。子进程日志
仍通过 ``multiprocessing.Queue`` 转发回父进程统一写盘。

路由规则按 ``worker_name`` extra 与消息前缀联合判断（详见
:func:`_resolve_route`），与日期子目录布局正交：不匹配的兜底到 ``main`` 分类。
"""

from __future__ import annotations

import atexit
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from loguru import logger
from loguru._logger import Logger

# 默认 worker 标识，避免未绑定时日志格式报错
_DEFAULT_WORKER_NAME = "main"

# 日志目录：项目根目录下的 logs/
_LOG_DIR = Path(__file__).resolve().parent.parent / "logs"

# 主日志格式：时间 | 级别 | 线程名:线程ID | worker名 | 消息
_LOG_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | "
    "{thread.name}:{thread.id} | {extra[worker_name]} | {message}"
)

# 日期目录名格式：YYYY-MM-DD；用于识别合法的日期子目录
_DATE_DIR_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# 路由规则（与日期子目录布局正交）
# ---------------------------------------------------------------------------

# HTTP 中间件的所有消息都带这些前缀
_HTTP_PREFIXES = ("[HTTP]", "HTTP 请求异常")

# WorkPool 与子进程生命周期：worker_name 命中 work-main / work-child-*；
# 消息前缀冗余匹配，便于 worker_name 没设置时也走正确文件
_WORKER_PREFIXES = (
    "WorkPool ",
    "子进程",
    "WorkPool 收到信号",
)


# 默认 / 运行时 bootstrap 用的 worker_name，统一归 main.log
_MAIN_WORKER_NAMES = {"main", "backend"}

# WorkPool 与子进程的生命周期消息前缀：归 worker.log
# 仅当消息以下列前缀之一开头时，才归类为 worker.log，其它业务消息一律进 business.log
_WORKER_LIFECYCLE_PREFIXES = (
    # WorkPool 主循环
    "WorkPool 启动",
    "WorkPool spawn 子进程",
    "WorkPool 收到信号",
    "WorkPool 收尾统计",
    "WorkPool 心跳回调执行失败",
    # 子进程生命周期
    "子进程启动",
    "子进程退出",
    "子进程领取任务",
    "子进程完成任务",
    "子进程结果回写失败",
    "子进程被中断退出",
    "子进程超时未退出",
    "任务队列已关闭",
    "收到 shutdown 哨兵",
    # 任务派发与租约
    "任务下发失败",
    "任务执行失败",
    "任务租约已失效",
    "任务在排队阶段被取消",
    "任务按取消请求停止",
    "任务收到取消请求",
    # 租约回收 / 心跳
    "回收崩溃子进程的租约失败",
    "续租在途任务失败",
    "清理终态任务租约失败",
    "WorkPool 回收过期租约",
    "扫描过期租约失败",
    "心跳回调执行失败",
    "worker 心跳写入失败",
    "WorkPool 任务 lease_lost",
)


def _is_worker_event(message: str) -> bool:
    """判断消息是否属于 WorkerPool / 子进程的生命周期（worker.log）而非业务事件。

    生命周期消息的特征是它描述"谁活着、谁在派发"，而业务消息描述"现在在做什么业务"。
    """
    return message.startswith(_WORKER_LIFECYCLE_PREFIXES)


def _resolve_route(message: str, worker_name: str) -> str:
    """根据消息前缀 + worker_name 返回目标日志文件名（不含 .log 后缀）。

    返回 ``"http" | "business" | "worker" | "main"`` 之一。
    """
    # 1. HTTP 中间件所有消息走 http.log
    if message.startswith(_HTTP_PREFIXES):
        return "http"
    # 2. work-* worker 进程里的消息：先看是否生命周期，否则归业务
    if worker_name in {"work-main", "work-child"} or worker_name.startswith("work-child-"):
        if _is_worker_event(message):
            return "worker"
        # 业务事件（Pipeline/Yahoo/进度/回测等）即使发生在子进程里也归 business.log
        return "business"
    # 3. CLI / 平台运行时 bootstrap 走 main.log
    if worker_name in _MAIN_WORKER_NAMES:
        return "main"
    # 4. 消息前缀兜底：worker 生命周期归 worker，其它一律业务
    if _is_worker_event(message):
        return "worker"
    # 5. 其它一律归业务事件
    return "business"


def _make_filter(target: str) -> Callable[["Logger"], bool]:
    """构造一个 loguru filter：返回 True 表示写入目标文件。"""

    def _filter(record) -> bool:
        message = str(record.get("message") or "")
        worker_name = str(record.get("extra", {}).get("worker_name") or "")
        return _resolve_route(message, worker_name) == target

    return _filter


# 4 个分类文件的注册参数：category / 级别 / 保留天数（N 个文件夹）
_SINK_SPECS: tuple[tuple[str, str, int], ...] = (
    ("http", "DEBUG", 14),
    ("business", "INFO", 30),
    ("worker", "INFO", 30),
    ("main", "DEBUG", 14),
)


# ---------------------------------------------------------------------------
# 日期路由 sink：把每个分类的消息写到 logs/{YYYY-MM-DD}/{category}.log
# ---------------------------------------------------------------------------


class _DateRoutedSink:
    """loguru 自定义 sink：按 ``logs/{date}/{category}.log`` 写盘，跨天自动 rollover。

    实现要点：

    - 持 ``threading.Lock`` 保护文件句柄与当前日期字段；
      MainThread / ThreadPoolExecutor / work-log-listener 多线程并发写同一文件。
    - 每次 ``__call__`` 先比对当前日期与上次写入日期；不一致则关闭旧句柄、
      创建新日期目录、打开新句柄。
    - 跨天按分类清理超期日志；不同分类的保留期互不影响，只移除空日期目录。
    - 文件以追加模式 + 8KB 缓冲打开，避免每次写入都触发系统调用。
    - ``clock`` 参数允许测试时注入假时钟，避免 ``datetime`` 不可变带来的麻烦。
    """

    def __init__(
        self,
        category: str,
        log_dir: Path,
        retention_days: int,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.category = category
        self.log_dir = log_dir
        self.retention_days = max(1, int(retention_days))
        self._clock = clock or datetime.now
        self._lock = threading.Lock()
        self._current_date: str | None = None
        self._file = None
        self._closed = False

    # loguru 调 sink 时传入 Message 对象；str(message) 返回按 format= 格式化好的文本
    def __call__(self, message) -> None:
        if self._closed:
            return
        # 取本地日期（datetime.now 而非 datetime.now(UTC)），后端部署机在 Asia/Shanghai
        current_time = self._clock()
        today = current_time.strftime("%Y-%m-%d")
        with self._lock:
            if today != self._current_date:
                self._rollover(today, current_time)
            try:
                self._file.write(str(message))
            except Exception:
                # loguru 的 catch=True 会接住这里抛出的异常；不主动 raise 避免影响 sink 链
                pass

    def _rollover(self, new_date: str, current_time: datetime) -> None:
        if self._file is not None:
            try:
                self._file.flush()
                self._file.close()
            except OSError:
                pass
        date_dir = self.log_dir / new_date
        try:
            date_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            # 极端情况下创建失败（例如权限不足），先放弃，留待下条写入再尝试
            self._file = None
            self._current_date = new_date
            return
        try:
            self._file = open(
                date_dir / f"{self.category}.log",
                mode="a",
                encoding="utf-8",
                buffering=8192,
            )
        except OSError:
            self._file = None
        self._current_date = new_date
        self._cleanup_old_dates(current_time)

    def _cleanup_old_dates(self, current_time: datetime) -> None:
        """删除本分类超出 retention 的日志，再移除空日期目录。

        cut off 用 ``(now - retention_days).strftime("%Y-%m-%d")``，目录名字典序与
        日期序一致，所以 ``name < cutoff`` 即视为过期。注意 *当天目录本身永远保留*：
        例如 retention=14，今天 06-28，则 cutoff = 06-14，删 06-13 及更早的目录。
        """
        cutoff = (current_time - timedelta(days=self.retention_days)).strftime("%Y-%m-%d")
        try:
            children = list(self.log_dir.iterdir())
        except OSError:
            return
        for child in children:
            if child.is_symlink() or not child.is_dir():
                continue
            if not _DATE_DIR_PATTERN.match(child.name):
                continue
            if child.name < cutoff:
                try:
                    (child / f"{self.category}.log").unlink(missing_ok=True)
                    child.rmdir()
                except OSError:
                    # 其他分类仍在保留期，或文件暂时被其他进程占用。
                    continue

    def close(self) -> None:
        """主动释放文件句柄：进程退出或 sink 重建时调用。"""
        with self._lock:
            self._closed = True
            if self._file is not None:
                try:
                    self._file.flush()
                    self._file.close()
                except OSError:
                    pass
                self._file = None


# 持有所有活动 sink 的强引用，避免被 loguru 内部 GC 后句柄被关掉
_DATE_SINKS: list[_DateRoutedSink] = []
_ATEXIT_REGISTERED = False


def _cleanup_legacy_top_level_logs(log_dir: Path) -> None:
    """清理上一轮重构前遗留的 ``logs/{category}.log`` 顶层文件。"""

    logger = globals()["logger"]
    for category, _level, _retention in _SINK_SPECS:
        legacy = log_dir / f"{category}.log"
        if legacy.exists() and legacy.is_file():
            try:
                legacy.unlink()
                logger.bind(worker_name=_DEFAULT_WORKER_NAME).warning(
                    "清理遗留顶层日志: path={} (新布局已改为 logs/{{date}}/{}.log)",
                    legacy,
                    category,
                )
            except OSError as exc:
                logger.bind(worker_name=_DEFAULT_WORKER_NAME).warning(
                    "遗留顶层日志清理失败: path={} error={}", legacy, exc,
                )


def _close_all_sinks() -> None:
    """释放所有 _DATE_SINKS 持有的文件句柄。"""

    while _DATE_SINKS:
        sink = _DATE_SINKS.pop()
        sink.close()


def shutdown_logging() -> None:
    """主动关闭当前进程的日志 sink，并移除 loguru handlers。"""

    _close_all_sinks()
    logger.remove()


def configure_logging(log_dir_path: Path | None = None) -> None:
    """注册 4 类分类日志 sink；按天切目录，按分类保留 N 个日期目录。

    - ``logs/{YYYY-MM-DD}/http.log``：HTTP 中间件请求/异常（DEBUG+，14 天）
    - ``logs/{YYYY-MM-DD}/business.log``：业务事件（INFO+，30 天）
    - ``logs/{YYYY-MM-DD}/worker.log``：WorkPool 与子进程生命周期（INFO+，30 天）
    - ``logs/{YYYY-MM-DD}/main.log``：启动与兜底（DEBUG+，14 天）

    :param log_dir_path: 自定义日志目录；不传时使用项目根目录 ``logs/``。
    """
    # 先关闭旧 sink，释放上一轮的文件句柄
    _close_all_sinks()
    logger.remove()

    target_dir = log_dir_path or _LOG_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    for category, level, retention_days in _SINK_SPECS:
        sink = _DateRoutedSink(category, target_dir, retention_days)
        _DATE_SINKS.append(sink)
        logger.add(
            sink,
            level=level,
            format=_LOG_FORMAT,
            filter=_make_filter(category),
            catch=True,
        )

    # 进程退出时 flush 所有 sink 文件句柄
    global _ATEXIT_REGISTERED
    if not _ATEXIT_REGISTERED:
        atexit.register(_close_all_sinks)
        _ATEXIT_REGISTERED = True

    # 启动时清理遗留顶层 logs/{category}.log
    _cleanup_legacy_top_level_logs(target_dir)

    # 绑定默认 worker_name，避免首次日志调用时缺少 extra 字段
    logger.configure(extra={"worker_name": _DEFAULT_WORKER_NAME})


# 暴露路由常量供测试与外部引用
__all__ = [
    "configure_logging",
    "shutdown_logging",
    "_resolve_route",
    "_make_filter",
    "_LOG_FORMAT",
    "_LOG_DIR",
    "_SINK_SPECS",
    "_DateRoutedSink",
]
