from __future__ import annotations

"""通用 TTL 内存缓存。

子任务 3：从 ``domains/backtests/service.py`` 抽出的线程安全 TTL 缓存原语，
供多个服务共享：dashboard / workbench / macro / strategy-capabilities 等
读多写少的接口在内存里命中，避免每个请求都打 DB。

设计原则：

- 线程安全：用 ``threading.Lock`` 保护读写，并允许调用方通过 ``lock``
  上下文管理器批量更新。
- 单进程内存：worker 进程各自持有自己的缓存；不跨进程同步，符合当前
  单机部署的设计。
- 显式失效：写操作（提交任务、删除报告、覆盖汇总等）通过
  ``invalidate`` 主动失效，避免内存与数据库漂移。
- TTL 秒级：默认 5 秒，足以吸收前端高频轮询；调用方可以按接口特性
  单独配置。
- 不缓存 None：避免对失败/空响应做无意义缓存。
"""

from collections.abc import Callable
from contextlib import contextmanager
import threading
import time
from typing import Any, TypeVar


T = TypeVar("T")


class TTLCache:
    """简单 TTL 缓存：单键单值，命中时不做递归失效。"""

    def __init__(self, default_ttl_seconds: float = 5.0, *, max_entries: int | None = None) -> None:
        self._default_ttl = max(0.0, float(default_ttl_seconds))
        self._max_entries = max(1, max_entries) if max_entries is not None else None
        self._entries: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        """返回缓存值；过期或缺失时返回 None。"""

        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= time.monotonic():
                self._entries.pop(key, None)
                return None
            return value

    def set(self, key: str, value: Any, ttl_seconds: float | None = None) -> None:
        """写入缓存；ttl_seconds 缺省沿用构造器配置。None 不入缓存。"""

        if value is None:
            return
        ttl = self._default_ttl if ttl_seconds is None else max(0.0, float(ttl_seconds))
        with self._lock:
            now = time.monotonic()
            for expired in [entry_key for entry_key, (expires, _) in self._entries.items() if expires <= now]:
                self._entries.pop(expired, None)
            self._entries.pop(key, None)
            self._entries[key] = (now + ttl, value)
            if self._max_entries is not None:
                while len(self._entries) > self._max_entries:
                    self._entries.pop(next(iter(self._entries)))

    def invalidate(self, *keys: str) -> None:
        """主动失效指定 key；省略参数时清空全部。"""

        with self._lock:
            if not keys:
                self._entries.clear()
                return
            for key in keys:
                self._entries.pop(key, None)

    @contextmanager
    def bulk_update(self):
        """批量更新场景：先清空再写入，期间不与读锁争抢。"""

        with self._lock:
            yield
            self._entries.clear()

    def cached(
        self,
        key: str,
        loader: Callable[[], T],
        ttl_seconds: float | None = None,
    ) -> T:
        """缓存装饰器：命中时直接返回，未命中时调用 ``loader`` 并写入。"""

        cached_value = self.get(key)
        if cached_value is not None:
            return cached_value  # type: ignore[return-value]
        loaded = loader()
        self.set(key, loaded, ttl_seconds=ttl_seconds)
        return loaded

    def __len__(self) -> int:  # pragma: no cover - 调试用
        with self._lock:
            return len(self._entries)


__all__ = ["TTLCache"]
