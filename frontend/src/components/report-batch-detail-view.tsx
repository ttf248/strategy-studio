"use client";

import { ArrowLeftOutlined, ArrowRightOutlined, ReloadOutlined } from "@ant-design/icons";
import { Button, Empty } from "antd";
import { IntentLink } from "@/components/intent-link";
import { PageErrorState } from "@/components/platform-ui";
import type { ReportBatch } from "@/lib/api-types/research";
import { useApiResource } from "@/lib/api-resource";
import { formatDateTime } from "@/lib/page-summary";

function metric(run: ReportBatch["runs"][number], group: string, key: string): number {
  return Number(run.result_summary[group]?.[key] ?? 0);
}

export function ReportBatchDetailView({ batchId }: { batchId: number }) {
  const resource = useApiResource<ReportBatch>(`report-batch:${batchId}`, `/api/report-batches/${batchId}`);

  if (resource.loading) return null;
  if (resource.error || !resource.data) {
    return <PageErrorState title="合约池汇总暂时不可用" description={resource.error ?? "汇总报告不存在"} onRetry={() => void resource.refresh()} />;
  }
  const batch = resource.data;
  const ranked = [...batch.runs].sort((a, b) => metric(b, "performance", "net_return_pct") - metric(a, "performance", "net_return_pct"));
  return (
    <div className="page-stack report-batch-detail">
      <section className="section-card rb-hero" aria-label="合约池汇总概览">
        <div><IntentLink href="/reports"><ArrowLeftOutlined /> 返回报告库</IntentLink><span className="wb-kicker">合约池汇总 #{batch.id}</span><h1>{batch.experiment_name}</h1><p>{batch.description}</p></div>
        <div className="rb-hero-status"><span className="tag-pill tone-info">{batch.symbol_pool_key || batch.experiment_kind}</span><strong>{batch.status}</strong><span>{formatDateTime(batch.updated_at)}</span><Button icon={<ReloadOutlined />} onClick={() => void resource.refresh()}>刷新</Button></div>
      </section>
      <section className="rb-summary-grid">
        <article><span>子运行</span><strong>{batch.metrics.completed_count}/{batch.summary.run_count}</strong><small>独立合约报告</small></article>
        <article><span>平均收益</span><strong className={batch.metrics.average_return_pct >= 0 ? "value-up" : "value-down"}>{batch.metrics.average_return_pct.toFixed(2)}%</strong><small>成功子报告算术平均</small></article>
        <article><span>最佳 / 最弱</span><strong>{batch.metrics.best_return_pct.toFixed(2)}% / {batch.metrics.worst_return_pct.toFixed(2)}%</strong><small>横截面范围</small></article>
        <article><span>平均最大回撤</span><strong className="value-down">{batch.metrics.average_drawdown_pct.toFixed(2)}%</strong><small>不代表组合回撤</small></article>
      </section>
      <section className="section-card rb-ranking">
        <header><div><span className="wb-kicker">Cross section</span><h2>合约表现排行</h2></div><p>仅比较独立报告，不合成未经权重定义的组合曲线。</p></header>
        {ranked.length === 0 ? <Empty description="子任务尚未产生报告" /> : (
          <div className="wb-table-wrap"><table className="table-clean"><thead><tr><th>排名</th><th>合约</th><th>状态</th><th>净收益</th><th>最大回撤</th><th>报告</th></tr></thead><tbody>
            {ranked.map((run, index) => {
              const net = metric(run, "performance", "net_return_pct");
              const drawdown = metric(run, "risk", "max_drawdown_pct");
              return <tr key={run.id}><td className="table-cell-numeric">#{index + 1}</td><td><strong>{run.symbol}</strong><small>{run.run_label}</small></td><td><span className="tag-pill">{run.status}</span></td><td className={net >= 0 ? "value-up" : "value-down"}>{net.toFixed(2)}%</td><td className="value-down">{drawdown.toFixed(2)}%</td><td>{run.report_id ? <IntentLink href={`/reports/${run.report_id}`}>单份报告 <ArrowRightOutlined /></IntentLink> : <span>等待生成</span>}</td></tr>;
            })}
          </tbody></table></div>
        )}
      </section>
    </div>
  );
}
