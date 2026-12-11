"use client";

import { ArrowRightOutlined } from "@ant-design/icons";
import { Empty, Skeleton } from "antd";
import { IntentLink } from "@/components/intent-link";
import type { ReportBatch } from "@/lib/api-types/research";
import { useApiResource } from "@/lib/api-resource";
import { formatDateTime } from "@/lib/page-summary";

function signed(value: number): string {
  return `${value >= 0 ? "+" : ""}${value.toFixed(2)}%`;
}

export function ReportBatchStrip() {
  const resource = useApiResource<ReportBatch[]>("report-batches", "/api/report-batches?limit=6");
  if (resource.loading) return <section className="section-card rp-batch-strip"><Skeleton active paragraph={{ rows: 2 }} /></section>;
  if (resource.error) {
    return (
      <section className="section-card rp-batch-strip is-error">
        <strong>合约池汇总暂时不可用</strong>
        <span>{resource.error}，可稍后刷新。</span>
      </section>
    );
  }
  const batches = resource.data ?? [];
  if (batches.length === 0) {
    return (
      <section className="section-card rp-batch-strip">
        <header><div><span className="wb-kicker">Pool reports</span><h3>合约池汇总</h3></div></header>
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚无合约池回测；从回测页提交后会在这里汇总。" />
      </section>
    );
  }
  return (
    <section className="section-card rp-batch-strip" aria-label="合约池汇总报告">
      <header className="rp-batch-strip-head">
        <div><span className="wb-kicker">Pool reports</span><h3>合约池汇总</h3></div>
        <span>子报告按合约保留，但不占用普通报告列表。</span>
      </header>
      <div className="rp-batch-grid">
        {batches.map((batch) => {
          const progress = batch.summary.run_count > 0 ? batch.metrics.completed_count / batch.summary.run_count * 100 : 0;
          return (
            <IntentLink key={batch.id} href={`/reports/batches/${batch.id}`} className="rp-batch-card">
              <div className="rp-batch-card-head"><strong>{batch.experiment_name}</strong><span className="tag-pill">{batch.status}</span></div>
              <div className="rp-batch-metrics">
                <span><small>平均收益</small><strong className={batch.metrics.average_return_pct >= 0 ? "value-up" : "value-down"}>{signed(batch.metrics.average_return_pct)}</strong></span>
                <span><small>完成</small><strong>{batch.metrics.completed_count}/{batch.summary.run_count}</strong></span>
                <span><small>正收益</small><strong>{batch.metrics.positive_count}</strong></span>
              </div>
              <div className="dash-mini-progress"><span style={{ width: `${progress}%` }} /></div>
              <footer><span>{formatDateTime(batch.created_at)}</span><span>查看汇总 <ArrowRightOutlined /></span></footer>
            </IntentLink>
          );
        })}
      </div>
    </section>
  );
}
