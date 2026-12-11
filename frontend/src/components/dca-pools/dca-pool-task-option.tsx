import { formatDcaNaturalSummary } from "@/lib/dca-config-rules";
import { POOL_STATUS, type PoolJob } from "@/lib/dca-pools";

export function DcaPoolTaskOption({ job }: { job: PoolJob }) {
  return <span className="dca-pool-task-option">
    <strong>{job.pool_name} · {POOL_STATUS[job.status]}</strong>
    <small>{formatDcaNaturalSummary(job.parameters, { dateRangeLabel: job.mode === "history"
      ? `${job.parameters.start_date ?? "—"} 至 ${job.parameters.end_date ?? "—"}` : "全历史", currency: "原币", startStep: job.mode === "rolling" ? job.parameters.start_step : undefined })}
      {" · "}{new Date(job.created_at * 1000).toLocaleString("zh-CN")}</small>
  </span>;
}
