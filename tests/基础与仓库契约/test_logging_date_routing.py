"""日志日期路由 sink 的行为测试。

覆盖以下场景，防止后续修改 _DateRoutedSink 时破坏日志按自然日切目录的契约：

- 首次写入创建 ``logs/{date}/{category}.log``
- 跨天后 sink 自动 rollover 到新日期目录，旧文件保留
- 超出 retention 的日期目录被清理（cutoff = today - N 天）
- ``configure_logging()`` 启动时清理遗留顶层 ``logs/{category}.log`` 文件
- 进程退出 / sink 重建时关闭文件句柄，避免资源泄漏
"""

from __future__ import annotations

import shutil
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from strategy_studio.core.logging import (
    _DateRoutedSink,
    _cleanup_legacy_top_level_logs,
    configure_logging,
)


def _make_message(text: str) -> "_FakeMessage":
    """构造一个长得像 loguru Message 的对象。"""

    class _FakeMessage:
        def __str__(self) -> str:
            return text

    return _FakeMessage()


class _ClockStub:
    """可步进的假时钟，用于跨天测试。"""

    def __init__(self, *timestamps: datetime) -> None:
        self._timestamps = list(timestamps)
        self._idx = 0
        self._lock = threading.Lock()

    def __call__(self) -> datetime:
        with self._lock:
            value = self._timestamps[min(self._idx, len(self._timestamps) - 1)]
            if self._idx < len(self._timestamps) - 1:
                self._idx += 1
            return value

    def jump_to(self, index: int) -> None:
        with self._lock:
            self._idx = index


class _CountingClockStub:
    """记录调用次数的假时钟，确保每次写入只读取一次时间。"""

    def __init__(self, timestamp: datetime) -> None:
        self._timestamp = timestamp
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return self._timestamp


class DateRoutedSinkTests(unittest.TestCase):
    """_DateRoutedSink 的核心行为契约。"""

    def setUp(self) -> None:
        self.tmp_root = Path(".tmp_date_routing_test")
        if self.tmp_root.exists():
            shutil.rmtree(self.tmp_root)
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.log_dir = self.tmp_root / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    # ---- 首次写入创建日期目录 ----
    def test_first_write_creates_dated_subdirectory(self) -> None:
        clock = _ClockStub(datetime(2026, 6, 28, 10, 0, 0))
        sink = _DateRoutedSink("business", self.log_dir, retention_days=14, clock=clock)
        sink(_make_message("hello"))
        sink.close()

        expected = self.log_dir / "2026-06-28" / "business.log"
        self.assertTrue(expected.exists(), "应创建 logs/2026-06-28/business.log")
        content = expected.read_text(encoding="utf-8").strip()
        self.assertEqual(content, "hello")

    # ---- 跨天自动 rollover ----
    def test_sink_rolls_over_at_midnight(self) -> None:
        clock = _ClockStub(
            datetime(2026, 6, 27, 23, 59, 59),
            datetime(2026, 6, 28, 0, 0, 1),
            datetime(2026, 6, 28, 12, 0, 0),
        )
        sink = _DateRoutedSink("business", self.log_dir, retention_days=14, clock=clock)
        sink(_make_message("before midnight"))
        sink(_make_message("after midnight"))
        sink(_make_message("noon"))
        sink.close()

        day1 = (self.log_dir / "2026-06-27" / "business.log").read_text(encoding="utf-8")
        day2 = (self.log_dir / "2026-06-28" / "business.log").read_text(encoding="utf-8")
        self.assertIn("before midnight", day1)
        self.assertNotIn("after midnight", day1)
        self.assertIn("after midnight", day2)
        self.assertIn("noon", day2)

    # ---- 超出 retention 的日期目录被清理 ----
    def test_sink_cleans_up_dates_beyond_retention(self) -> None:
        """today - N 天 之前的日期目录应在首次跨天时被清理。

        例如今天 2026-06-28、retention=14，cutoff = 06-14；任何名字 < '2026-06-14' 的
        日期目录都应被删除。06-14 本身保留（与 cutoff 相等不删）。
        """
        # 预先铺 20 天的目录
        for offset in range(20):
            date = (datetime(2026, 6, 28) - timedelta(days=offset)).strftime("%Y-%m-%d")
            ddir = self.log_dir / date
            ddir.mkdir(parents=True, exist_ok=True)
            (ddir / "business.log").write_text("legacy", encoding="utf-8")

        clock = _ClockStub(datetime(2026, 6, 28, 12, 0, 0))
        sink = _DateRoutedSink("business", self.log_dir, retention_days=14, clock=clock)
        sink(_make_message("trigger"))
        sink.close()

        remaining = sorted(p.name for p in self.log_dir.iterdir() if p.is_dir())
        # 14 天前的（06-14）保留，更早的全部清掉；今天（06-28）保留；共 15 个
        self.assertEqual(len(remaining), 15, f"应保留 15 个日期目录，实际 {remaining}")
        self.assertIn("2026-06-14", remaining)
        self.assertIn("2026-06-28", remaining)
        self.assertNotIn("2026-06-13", remaining)
        self.assertNotIn("2026-06-08", remaining)

    def test_sink_cleanup_uses_injected_clock_instead_of_host_now(self) -> None:
        """cleanup cutoff 必须跟随注入时钟，不能退回宿主机当前时间。"""

        for offset in range(20):
            date = (datetime(2026, 6, 28) - timedelta(days=offset)).strftime("%Y-%m-%d")
            ddir = self.log_dir / date
            ddir.mkdir(parents=True, exist_ok=True)
            (ddir / "business.log").write_text("legacy", encoding="utf-8")

        class _HostClockStub:
            @staticmethod
            def now() -> datetime:
                return datetime(2030, 1, 15, 8, 0, 0)

        with patch("strategy_studio.core.logging.datetime", _HostClockStub):
            sink = _DateRoutedSink(
                "business",
                self.log_dir,
                retention_days=14,
                clock=_ClockStub(datetime(2026, 6, 28, 12, 0, 0)),
            )
            sink(_make_message("trigger"))
            sink.close()

        remaining = sorted(p.name for p in self.log_dir.iterdir() if p.is_dir())
        self.assertIn("2026-06-14", remaining)
        self.assertNotIn("2026-06-13", remaining)

    def test_sink_reads_clock_once_per_write(self) -> None:
        """单次写入的 rollover 与 cleanup 应共享同一个时间快照。"""

        clock = _CountingClockStub(datetime(2026, 6, 28, 12, 0, 0))
        sink = _DateRoutedSink("business", self.log_dir, retention_days=14, clock=clock)
        sink(_make_message("once"))
        sink.close()

        self.assertEqual(clock.calls, 1, "每次写入只应读取一次注入时钟")

    # ---- 非日期目录不被清理 ----
    def test_non_date_directories_are_not_removed(self) -> None:
        """清理逻辑必须只识别 ``YYYY-MM-DD`` 形式的目录，避免误删其它内容。"""

        keep_dirs = ["archive", "external-tool-output", "2026-06-28-extra"]
        for name in keep_dirs:
            (self.log_dir / name).mkdir(parents=True, exist_ok=True)
            (self.log_dir / name / "marker.txt").write_text("keep", encoding="utf-8")
        # 一个过期日期目录，应该被删
        (self.log_dir / "2020-01-01").mkdir(parents=True, exist_ok=True)
        (self.log_dir / "2020-01-01" / "business.log").write_text("old", encoding="utf-8")

        clock = _ClockStub(datetime(2026, 6, 28, 12, 0, 0))
        sink = _DateRoutedSink("business", self.log_dir, retention_days=14, clock=clock)
        sink(_make_message("now"))
        sink.close()

        for name in keep_dirs:
            self.assertTrue((self.log_dir / name).exists(), f"{name} 应保留")
        self.assertFalse((self.log_dir / "2020-01-01").exists(), "超期日期目录应被清理")
        self.assertTrue((self.log_dir / "2026-06-28").exists())

    # ---- sink close 不抛异常且可重复调用 ----
    def test_close_is_idempotent_and_safe(self) -> None:
        clock = _ClockStub(datetime(2026, 6, 28, 10, 0, 0))
        sink = _DateRoutedSink("business", self.log_dir, retention_days=14, clock=clock)
        sink(_make_message("msg"))
        sink.close()
        sink.close()  # 第二次不应抛异常
        # close 后写入应被忽略（_closed 标志），不应抛
        sink(_make_message("after close"))
        self.assertEqual(
            (self.log_dir / "2026-06-28" / "business.log").read_text(encoding="utf-8").strip(),
            "msg",
        )

    # ---- retention_days <= 0 被规整为 1 ----
    def test_retention_days_is_clamped_to_minimum_one(self) -> None:
        sink = _DateRoutedSink("business", self.log_dir, retention_days=0)
        self.assertEqual(sink.retention_days, 1)
        sink = _DateRoutedSink("business", self.log_dir, retention_days=-5)
        self.assertEqual(sink.retention_days, 1)


class CleanupLegacyTopLevelLogsTests(unittest.TestCase):
    """遗留顶层 logs/{category}.log 清理。"""

    CATEGORIES = ("http", "business", "worker", "main")

    def setUp(self) -> None:
        self.tmp_root = Path(".tmp_legacy_cleanup_test")
        if self.tmp_root.exists():
            shutil.rmtree(self.tmp_root)
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.log_dir = self.tmp_root / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    def test_legacy_top_level_files_are_removed(self) -> None:
        # 上一轮重构留下的 5 个顶层文件
        for category in self.CATEGORIES:
            (self.log_dir / f"{category}.log").write_text("legacy", encoding="utf-8")

        _cleanup_legacy_top_level_logs(self.log_dir)

        for category in self.CATEGORIES:
            legacy = self.log_dir / f"{category}.log"
            self.assertFalse(legacy.exists(), f"{category}.log 应被清理")

    def test_legacy_cleanup_preserves_dated_subdirectory_files(self) -> None:
        """只能删顶层 .log，日期子目录里的同名文件绝对不能动。"""

        # 顶层遗留文件
        (self.log_dir / "business.log").write_text("legacy", encoding="utf-8")
        # 日期子目录里的同名文件
        date_dir = self.log_dir / "2026-06-28"
        date_dir.mkdir()
        (date_dir / "business.log").write_text("current", encoding="utf-8")

        _cleanup_legacy_top_level_logs(self.log_dir)

        self.assertFalse((self.log_dir / "business.log").exists())
        self.assertEqual((date_dir / "business.log").read_text(encoding="utf-8"), "current")

    def test_legacy_cleanup_is_safe_when_nothing_to_clean(self) -> None:
        """没有遗留文件时不应抛异常。"""

        # 调用前没有任何文件
        _cleanup_legacy_top_level_logs(self.log_dir)
        # 调用后再调用一次也不应抛
        _cleanup_legacy_top_level_logs(self.log_dir)


class ConfigureLoggingIntegrationTests(unittest.TestCase):
    """configure_logging() 端到端行为。"""

    def setUp(self) -> None:
        # 每个测试用独立子目录，避免 Windows 上一个测试的 sink 文件锁残留到下一个测试
        import uuid

        unique = uuid.uuid4().hex[:8]
        self.tmp_root = Path(f".tmp_configure_logging_test_{unique}")
        self.tmp_root.mkdir(parents=True, exist_ok=True)
        self.log_dir = self.tmp_root / "logs"

    def tearDown(self) -> None:
        # configure_logging 会注册 sink，需要在 tearDown 中关闭句柄，否则 Windows 下 rmtree 失败
        from strategy_studio.core.logging import _close_all_sinks

        _close_all_sinks()
        from loguru import logger

        logger.remove()
        shutil.rmtree(self.tmp_root, ignore_errors=True)

    def test_configure_logging_creates_dated_subdirs_on_first_write(self) -> None:
        """每个分类在首次写入对应消息时应创建 logs/{today}/{category}.log。"""

        from loguru import logger

        configure_logging(log_dir_path=self.log_dir)

        # 每条消息路由到不同分类，确保所有 4 个文件都被创建
        logger.bind(worker_name="main").info("[HTTP] http event")
        logger.bind(worker_name="work-main").info("WorkPool 启动 lifecycle")
        logger.bind(worker_name="work-child-0").info("Worker 领取行情任务 biz")
        logger.bind(worker_name="backend").info("统一后端运行时已启动")

        today = datetime.now().strftime("%Y-%m-%d")
        date_dir = self.log_dir / today
        self.assertTrue(date_dir.exists(), f"{date_dir} 应被创建")
        for category in ("http", "business", "worker", "main"):
            self.assertTrue(
                (date_dir / f"{category}.log").exists(),
                f"{category}.log 应在 {date_dir} 里",
            )

    def test_configure_logging_removes_legacy_top_level_files(self) -> None:
        from loguru import logger

        # logs/ 目录需要预先存在
        self.log_dir.mkdir(parents=True, exist_ok=True)
        # 模拟遗留文件
        for category in ("http", "business", "worker", "main"):
            (self.log_dir / f"{category}.log").write_text("legacy", encoding="utf-8")

        configure_logging(log_dir_path=self.log_dir)
        # configure_logging 末尾应已删除
        for category in ("http", "business", "worker", "main"):
            self.assertFalse(
                (self.log_dir / f"{category}.log").exists(),
                f"{category}.log 应被清理",
            )

    def test_routes_match_dated_subdirectory_layout(self) -> None:
        """4 类分类的消息应分别落到对应日期文件，不串味。"""

        from strategy_studio.core.logging import _close_all_sinks
        from loguru import logger

        configure_logging(log_dir_path=self.log_dir)
        # worker_name=work-child-0 让业务事件路由到 business.log（work-* worker
        # 的非生命周期消息默认归 business.log）。
        logger.bind(worker_name="work-child-0").info("Worker 领取行情任务 biz")
        logger.bind(worker_name="main").info("[HTTP] http event")
        logger.bind(worker_name="work-main").info("WorkPool 启动 lifecycle")
        logger.bind(worker_name="backend").info("统一后端运行时已启动")

        # 关闭所有 sink 强制 flush，再读文件；不关闭的话 Windows 下文件句柄仍
        # 持有、缓冲未刷出，read_text 会拿到空字符串。
        _close_all_sinks()

        today = datetime.now().strftime("%Y-%m-%d")
        business = (self.log_dir / today / "business.log").read_text(encoding="utf-8")
        http = (self.log_dir / today / "http.log").read_text(encoding="utf-8")
        worker = (self.log_dir / today / "worker.log").read_text(encoding="utf-8")
        main = (self.log_dir / today / "main.log").read_text(encoding="utf-8")

        self.assertIn("Worker 领取行情任务 biz", business)
        self.assertNotIn("[HTTP]", business)
        self.assertNotIn("WorkPool 启动", business)
        self.assertNotIn("统一后端运行时已启动", business)
        self.assertIn("[HTTP] http event", http)
        self.assertNotIn("Worker 领取行情任务", http)
        self.assertIn("WorkPool 启动 lifecycle", worker)
        self.assertNotIn("Worker 领取行情任务", worker)
        self.assertNotIn("统一后端运行时已启动", worker)
        self.assertIn("统一后端运行时已启动", main)
        self.assertNotIn("[HTTP]", main)
        self.assertNotIn("Worker 领取行情任务", main)
        self.assertNotIn("WorkPool 启动", main)


if __name__ == "__main__":
    unittest.main()
