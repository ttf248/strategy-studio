"use client";


import { processDisplayName, processRoleLabel, type AggregatedProcessGroup } from "@/components/platform/status-model";


import { formatDateTime } from "@/lib/page-summary";
import { formatUptime, formatMemory, formatProcessCpu, formatProcessSource, processStatusLabel, processStatusTone } from "@/lib/format-utils";

export const renderAggregatedProcessGroup = (group: AggregatedProcessGroup) => {
    const primary = group.primary;
    const cpuScale = typeof group.cpuMax === "number" ? Math.max(0, Math.min(100, group.cpuMax)) : 0;
    const memoryScale = typeof group.memorySumMb === "number"
      ? Math.max(0, Math.min(100, (group.memorySumMb / 4096) * 100))
      : 0;
    // CPU/内存阈值染色：>60% warning，>85% danger；空值不染色。
    const cpuTone = cpuScale >= 85 ? "is-danger" : cpuScale >= 60 ? "is-warning" : "";
    const memTone = memoryScale >= 85 ? "is-danger" : memoryScale >= 60 ? "is-warning" : "";
    const instanceCount = group.instances.length;
    const instanceLabel = instanceCount > 1 ? `× ${instanceCount}` : null;
    const statusTone = processStatusTone(primary.status || "");
    const statusText = processStatusLabel(primary.status || "unknown");
    // 命令行通过 title 悬浮提示，单实例时不展开子行，多实例时由子行展示全部 PID 与命令行。
    const primaryTooltip = primary.command_line
      ? [formatProcessSource(primary.process_source), primary.command_line].filter(Boolean).join(" · ")
      : formatProcessSource(primary.process_source) ?? undefined;
    return (
      <div key={`group:${group.serviceName}`} className="pf-process-group">
        <div className="pf-process-row pf-process-row-main">
          <div className="pf-process-primary">
            <strong title={primaryTooltip}>
              {processDisplayName(primary.service_name, primary.name)}
              {instanceLabel ? (
                <span
                  className="pf-process-instance-badge"
                  title={`${instanceCount} 个进程实例（主行 CPU 取 max、内存取 sum）`}
                >
                  {instanceLabel}
                </span>
              ) : null}
            </strong>
          </div>
          <div className="pf-process-primary">
            <strong>{processRoleLabel(primary.service_name, primary.role)}</strong>
            <span>{primary.pid ? `PID ${primary.pid}` : "—"}</span>
          </div>
          <div className={`pf-process-meter ${cpuTone}`.trim()}>
            <strong>{formatProcessCpu(group.cpuMax)}</strong>
            <span style={{ width: `${cpuScale}%` }} aria-hidden="true" />
          </div>
          <div className={`pf-process-meter ${memTone}`.trim()}>
            <strong>{formatMemory(group.memorySumMb)}</strong>
            <span style={{ width: `${memoryScale}%` }} aria-hidden="true" />
          </div>
          <div className="pf-process-metric">
            <strong>{formatUptime(primary.uptime_seconds)}</strong>
            <span>{formatDateTime(primary.last_seen_at)}</span>
          </div>
          <div className="pf-process-status">
            <span className={`pf-process-dot-status ${statusTone}`}>
              <i aria-hidden="true" />
              {statusText}
            </span>
          </div>
        </div>
        {instanceCount > 1
          ? group.instances
              .filter((instance) => instance.pid !== primary.pid)
              .map((instance) => (
                <div
                  key={`sub:${group.serviceName}:${instance.pid}:${instance.name}`}
                  className="pf-process-row pf-process-row-sub"
                >
                  <div className="pf-process-primary">
                    <strong>└ {instance.name || processDisplayName(instance.service_name, "")}</strong>
                  </div>
                  <div className="pf-process-primary">
                    <strong>—</strong>
                    <span>{instance.pid ? `PID ${instance.pid}` : "—"}</span>
                  </div>
                  <div className="pf-process-meter">
                    <strong>{formatProcessCpu(instance.cpu_percent)}</strong>
                  </div>
                  <div className="pf-process-meter">
                    <strong>{formatMemory(instance.memory_mb)}</strong>
                  </div>
                  <div className="pf-process-metric">
                    <strong>{formatUptime(instance.uptime_seconds)}</strong>
                    <span>{formatDateTime(instance.last_seen_at)}</span>
                  </div>
                  <div className="pf-process-status">
                    <span className={`pf-process-dot-status ${processStatusTone(instance.status || "")}`}>
                      <i aria-hidden="true" />
                      {processStatusLabel(instance.status || "unknown")}
                    </span>
                  </div>
                </div>
              ))
          : null}
      </div>
    );
  };
