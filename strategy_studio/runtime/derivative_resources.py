from __future__ import annotations
import os
from strategy_studio.core.resource_monitor import RuntimeResourceMonitor


def _resolve_derivative_runtime_limits(
    *,
    compute_workers: int,
    batch_symbols: int | None,
    memory_limit_mb: int | None,
    resource_monitor: RuntimeResourceMonitor | None,
) -> tuple[int, int, int]:
    """Treat YAML values as upper bounds and derive conservative local limits."""

    physical_cores = max(1, (os.cpu_count() or 2) // 2)
    try:
        import psutil  # type: ignore[import-not-found]

        physical_cores = int(psutil.cpu_count(logical=False) or physical_cores)
    except Exception:
        pass
    effective_workers = max(1, min(int(compute_workers or 1), physical_cores))
    snapshot = resource_monitor.snapshot() if resource_monitor is not None else None
    available_mb = float(snapshot.available_memory_mb or 0.0) if snapshot is not None else 0.0
    if memory_limit_mb is None:
        effective_memory_mb = int(min(2048.0, max(512.0, available_mb * 0.20 if available_mb else 1024.0)))
    else:
        effective_memory_mb = max(256, int(memory_limit_mb))
    if batch_symbols is None:
        worker_batch = min(64, max(16, effective_workers * 4))
        # A full-history symbol can temporarily own multiple pandas frames and
        # persistence payloads; reserve 32 MiB per symbol until live samples
        # allow the batch executor to reduce the next chunk further.
        memory_batch = max(8, effective_memory_mb // 32)
        effective_batch = min(worker_batch, memory_batch)
    else:
        effective_batch = int(batch_symbols)
    return effective_workers, max(8, min(128, effective_batch)), effective_memory_mb
