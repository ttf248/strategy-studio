"""API 运行时指标聚合。

设计稿（ui/运行维护.png）要求平台维护页给出 RPS、P95 错误率等实时指标。
这里在进程内维护一个简易滑动窗口聚合器：
- HTTP 中间件每完成一个请求就调用 record_request()
- /api/platform/status 接口从 fetch_runtime_metrics() 读取，得到最近 60 秒
  请求计数、平均/最大延时、错误率
进程重启会清空，对本地开发已经足够。生产部署可替换成 Prometheus 等外部聚合。
"""

from __future__ import annotations

from collections import deque
from threading import Lock
from time import monotonic
from typing import Deque

# 60 秒滑动窗口在本地夜间空载也能持续累计若干请求，足够给 hero 摘要带做 RPS 估算。
_WINDOW_SECONDS = 60.0
_MAX_SAMPLES = 4096

_lock = Lock()
_samples: Deque[tuple[float, float, int]] = deque()  # (timestamp, duration_ms, status_code)
_total_requests = 0
_total_errors = 0
_started_at = monotonic()


def record_request(duration_ms: float, status_code: int) -> None:
    """中间件完成响应后调用，把这一条请求挤入滑动窗口。"""
    global _total_requests, _total_errors
    now = monotonic()
    with _lock:
        _total_requests += 1
        if status_code >= 500:
            _total_errors += 1
        _samples.append((now, duration_ms, status_code))
        cutoff = now - _WINDOW_SECONDS
        while _samples and _samples[0][0] < cutoff:
            _samples.popleft()
        # 防止异常请求洪峰把进程内存挤爆。
        while len(_samples) > _MAX_SAMPLES:
            _samples.popleft()


def fetch_runtime_metrics() -> dict[str, float | int | None]:
    """返回 hero 摘要带需要的运行时指标字典。"""
    now = monotonic()
    with _lock:
        cutoff = now - _WINDOW_SECONDS
        recent = [item for item in _samples if item[0] >= cutoff]
        total_requests = _total_requests
        total_errors = _total_errors
        uptime_seconds = max(0.0, now - _started_at)

    sample_count = len(recent)
    if sample_count == 0:
        return {
            "rps": 0.0,
            "avg_duration_ms": None,
            "p95_duration_ms": None,
            "error_rate_pct": 0.0,
            "recent_request_count": 0,
            "recent_error_count": 0,
            "total_requests": total_requests,
            "total_errors": total_errors,
            "uptime_seconds": round(uptime_seconds, 1),
            "window_seconds": _WINDOW_SECONDS,
        }
    durations = sorted(item[1] for item in recent)
    error_count = sum(1 for item in recent if item[2] >= 500)
    avg_duration = sum(durations) / sample_count
    # 用最简单的"按位次取"近似 P95，无需引入 numpy。
    p95_index = max(0, min(sample_count - 1, int(round(0.95 * (sample_count - 1)))))
    p95_duration = durations[p95_index]
    return {
        "rps": round(sample_count / _WINDOW_SECONDS, 2),
        "avg_duration_ms": round(avg_duration, 2),
        "p95_duration_ms": round(p95_duration, 2),
        "error_rate_pct": round(error_count * 100.0 / sample_count, 2),
        "recent_request_count": sample_count,
        "recent_error_count": error_count,
        "total_requests": total_requests,
        "total_errors": total_errors,
        "uptime_seconds": round(uptime_seconds, 1),
        "window_seconds": _WINDOW_SECONDS,
    }
