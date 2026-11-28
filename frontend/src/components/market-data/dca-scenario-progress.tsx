import { Progress } from "antd";
import type { ScenarioState } from "@/lib/dca-scenarios";

export function DcaScenarioProgress({ state }: { state: ScenarioState }) {
  if (!state.loading && !state.progress) return null;
  const progress = state.progress;
  const complete = !state.loading && progress?.stage === "计算完成";
  const percent = complete ? 100 : Math.min(99, Math.floor((progress?.completed ?? 0) / (progress?.total || 800) * 100));
  return <div className="dca-scenario-progress" aria-label="情景模拟计算进度" role="progressbar"
    aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-valuetext={`${percent}%，${progress?.stage ?? "读取行情与校验资金"}`}>
    <div className="dca-scenario-progress-heading"><strong>{complete ? "计算完成" : state.loading ? progress?.stage ?? "读取行情与校验资金" : state.error ? "计算失败" : "计算已取消"}</strong>
      <span className="dca-scenario-progress-percent">{percent}<small>%</small></span></div>
    <Progress percent={percent} size="small" showInfo={false} strokeColor={state.error ? "var(--danger)" : "var(--series-blue)"} railColor="var(--line-soft)"
      status={state.error ? "exception" : state.loading ? "active" : complete ? "success" : "normal"} />
    <div className="dca-scenario-progress-meta"><span>已完成 {progress?.completed ?? 0} / {progress?.total ?? 800} 条路径</span></div>
  </div>;
}
