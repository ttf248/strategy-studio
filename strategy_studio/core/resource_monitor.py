from __future__ import annotations

"""Low-overhead process/system resource sampling for long-running CLI tasks."""

import os
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    process_cpu_percent: float | None = None
    process_cpu_cores: float | None = None
    system_cpu_percent: float | None = None
    rss_mb: float | None = None
    peak_rss_mb: float | None = None
    available_memory_mb: float | None = None
    system_memory_percent: float | None = None
    read_mb: float | None = None
    write_mb: float | None = None
    thread_count: int | None = None
    sample_count: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "process_cpu_percent": self.process_cpu_percent,
            "process_cpu_cores": self.process_cpu_cores,
            "system_cpu_percent": self.system_cpu_percent,
            "rss_mb": self.rss_mb,
            "peak_rss_mb": self.peak_rss_mb,
            "available_memory_mb": self.available_memory_mb,
            "system_memory_percent": self.system_memory_percent,
            "read_mb": self.read_mb,
            "write_mb": self.write_mb,
            "thread_count": self.thread_count,
            "sample_count": self.sample_count,
        }


class RuntimeResourceMonitor:
    """Sample the current process and descendants once per second via psutil."""

    def __init__(self, *, interval_seconds: float = 1.0) -> None:
        self.interval_seconds = max(0.25, float(interval_seconds))
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._snapshot = ResourceSnapshot()
        self._cpu_sum = 0.0
        self._system_cpu_sum = 0.0
        self._started_at = time.monotonic()
        self._available = False
        self._process = None
        self._psutil = None
        self._last_wall = time.monotonic()
        self._last_cpu_seconds = 0.0
        try:
            import psutil  # type: ignore[import-not-found]

            self._psutil = psutil
            self._process = psutil.Process(os.getpid())
            self._available = True
            self._last_cpu_seconds = self._process_cpu_seconds()
            self._last_wall = time.monotonic()
            psutil.cpu_percent(interval=None)
        except Exception:
            self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def start(self) -> "RuntimeResourceMonitor":
        if self._thread is not None:
            return self
        self._started_at = time.monotonic()
        self._sample()
        self._thread = threading.Thread(
            target=self._run,
            name="cli-resource-monitor",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> dict[str, object]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=max(1.0, self.interval_seconds * 2))
        self._sample()
        result = self.summary()
        self._thread = None
        return result

    def snapshot(self) -> ResourceSnapshot:
        with self._lock:
            return self._snapshot

    def summary(self) -> dict[str, object]:
        snapshot = self.snapshot()
        count = max(1, snapshot.sample_count)
        return {
            **snapshot.to_dict(),
            "average_process_cpu_percent": round(self._cpu_sum / count, 1) if snapshot.sample_count else None,
            "average_system_cpu_percent": round(self._system_cpu_sum / count, 1) if snapshot.sample_count else None,
            "elapsed_seconds": round(time.monotonic() - self._started_at, 3),
            "sampler_available": self.available,
        }

    def _run(self) -> None:
        while not self._stop.wait(self.interval_seconds):
            self._sample()

    def _related_processes(self):
        if not self._available or self._process is None:
            return []
        rows = [self._process]
        try:
            rows.extend(self._process.children(recursive=True))
        except Exception:
            pass
        return rows

    def _process_cpu_seconds(self) -> float:
        total = 0.0
        for process in self._related_processes():
            try:
                cpu_times = process.cpu_times()
                total += float(cpu_times.user) + float(cpu_times.system)
            except Exception:
                continue
        return total

    def _sample(self) -> None:
        if not self._available or self._psutil is None:
            return
        try:
            processes = self._related_processes()
            now = time.monotonic()
            cpu_seconds = self._process_cpu_seconds()
            wall_delta = max(now - self._last_wall, 0.001)
            process_cpu_percent = (
                max(0.0, (cpu_seconds - self._last_cpu_seconds) / wall_delta * 100.0)
                if wall_delta >= 0.1
                else 0.0
            )
            self._last_wall = now
            self._last_cpu_seconds = cpu_seconds
            rss = 0
            read_bytes = 0
            write_bytes = 0
            thread_count = 0
            for process in processes:
                try:
                    rss += int(process.memory_info().rss)
                    thread_count += int(process.num_threads())
                    io = process.io_counters()
                    read_bytes += int(getattr(io, "read_bytes", 0) or 0)
                    write_bytes += int(getattr(io, "write_bytes", 0) or 0)
                except Exception:
                    continue
            memory = self._psutil.virtual_memory()
            system_cpu = float(self._psutil.cpu_percent(interval=None))
            with self._lock:
                previous = self._snapshot
                sample_count = previous.sample_count + 1
                rss_mb = rss / 1024 / 1024
                self._snapshot = ResourceSnapshot(
                    process_cpu_percent=round(process_cpu_percent, 1),
                    process_cpu_cores=round(process_cpu_percent / 100.0, 2),
                    system_cpu_percent=round(system_cpu, 1),
                    rss_mb=round(rss_mb, 1),
                    peak_rss_mb=round(max(float(previous.peak_rss_mb or 0.0), rss_mb), 1),
                    available_memory_mb=round(float(memory.available) / 1024 / 1024, 1),
                    system_memory_percent=round(float(memory.percent), 1),
                    read_mb=round(read_bytes / 1024 / 1024, 1),
                    write_mb=round(write_bytes / 1024 / 1024, 1),
                    thread_count=thread_count,
                    sample_count=sample_count,
                )
                self._cpu_sum += process_cpu_percent
                self._system_cpu_sum += system_cpu
        except Exception:
            return


def format_resource_snapshot(snapshot: ResourceSnapshot | None) -> str:
    if snapshot is None or snapshot.sample_count <= 0:
        return "CPU -，RSS -，可用内存 -，I/O -"
    cpu = (
        f"CPU 系统 {snapshot.system_cpu_percent:.0f}% / "
        f"进程 {snapshot.process_cpu_percent:.0f}%({snapshot.process_cpu_cores:.1f}核)"
        if snapshot.system_cpu_percent is not None and snapshot.process_cpu_percent is not None
        else "CPU -"
    )
    memory = (
        f"RSS {snapshot.rss_mb:.0f}MiB/峰值 {snapshot.peak_rss_mb:.0f}MiB，"
        f"可用内存 {snapshot.available_memory_mb / 1024:.1f}GiB"
        if snapshot.rss_mb is not None
        and snapshot.peak_rss_mb is not None
        and snapshot.available_memory_mb is not None
        else "RSS -，可用内存 -"
    )
    io = (
        f"I/O 读 {snapshot.read_mb:.1f}MiB/写 {snapshot.write_mb:.1f}MiB，"
        f"线程 {snapshot.thread_count}"
        if snapshot.read_mb is not None
        and snapshot.write_mb is not None
        and snapshot.thread_count is not None
        else "I/O -"
    )
    return f"{cpu}，{memory}，{io}"


def format_compact_resource_snapshot(snapshot: ResourceSnapshot | None) -> str:
    """返回适合默认 CLI 仪表盘的一行资源摘要。"""

    if snapshot is None or snapshot.sample_count <= 0:
        return "CPU - · RSS - · 可用内存 -"
    if (
        snapshot.process_cpu_cores is None
        or snapshot.rss_mb is None
        or snapshot.available_memory_mb is None
    ):
        return "CPU - · RSS - · 可用内存 -"
    return (
        f"CPU {snapshot.process_cpu_cores:.1f} 核 · RSS {snapshot.rss_mb:.0f} MiB · "
        f"可用内存 {snapshot.available_memory_mb / 1024:.1f} GiB"
    )
