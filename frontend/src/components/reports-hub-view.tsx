"use client";

// ``/reports`` 主页的 Tab 容器：报告 / 报告批次。
// 设计稿采用横向 Tabs 切换，两个 Tab 各自负责一个"实验与结果"维度的入口。
//  - 报告：原 ReportsView（按合约 / 信号 / 收藏 / 排序的全量报告库）。
//  - 报告批次：拉取 ``/api/report-batches?limit=20`` 展示近期策略实验批次。
// 两个 Tab 通过 ``?tab=`` 共享 activeKey，刷新与后退都能保留当前位置。

import { IntentLink } from "@/components/intent-link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo } from "react";
import { Empty, Skeleton, Tabs } from "antd";
import { useApiResource } from "@/lib/api-resource";
import { useActivityRefresh } from "@/lib/use-activity-refresh";
import type { ReportBatch } from "@/lib/api-types/research";
import { PageHero } from "@/components/page-hero";
import { ReportsView } from "@/components/reports-view";
import { formatDateTime } from "@/lib/page-summary";

type TabKey = "reports" | "batches";

const TAB_KEYS: TabKey[] = ["reports", "batches"];

function parseTab(value: string | null | undefined): TabKey {
  if (value === "batches") return value;
  return "reports";
}

function ReportBatchesTab() {
  const resource = useApiResource<ReportBatch[]>(
    "report-batches:hub",
    "/api/report-batches?limit=20",
    {
      staleTimeMs: 10_000,
    },
  );
  useActivityRefresh({ enabled: true, active: !resource.data || resource.data.some(batch => ["queued", "running"].includes(batch.status)), intervalMs: 15000,
    resources: () => [{ key: "batches", refresh: resource.refresh, refreshOnStop: false }],
  });
  if (resource.loading) return <Skeleton active paragraph={{ rows: 10 }} />;
  if (resource.error && !resource.data) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={`报告批次列表暂时不可用：${resource.error}`}
      />
    );
  }
  const batches = resource.data ?? [];
  if (batches.length === 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description="还没有可显示的报告批次。CLI 跑出的合约池回测会自动入库并出现在这里。"
      />
    );
  }
  return (
    <div className="page-stack">
      <PageHero
        ariaLabel="报告批次"
        kicker="Report batches"
        title="报告批次"
        subtitle="按 StrategyExperiment 聚合的批量回测（合约池滚动 / 多窗口对比）。点击行进入批次详情。"
      />
      <section className="section-card">
        <div className="wb-table-wrap">
          <table className="table-clean">
            <thead>
              <tr>
                <th>名称</th>
                <th>合约池</th>
                <th>类型</th>
                <th>子报告</th>
                <th>平均收益</th>
                <th>状态</th>
                <th>更新</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {batches.map((batch) => (
                <tr key={batch.id}>
                  <td>
                    <strong>{batch.experiment_name}</strong>
                    <small>{batch.description || batch.experiment_key}</small>
                  </td>
                  <td>
                    <code>{batch.symbol_pool_key || "—"}</code>
                  </td>
                  <td>{batch.experiment_kind}</td>
                  <td>
                    <strong>
                      {batch.metrics.completed_count}/{batch.summary.run_count}
                    </strong>
                  </td>
                  <td
                    className={batch.metrics.average_return_pct >= 0 ? "value-up" : "value-down"}
                  >
                    {batch.metrics.average_return_pct.toFixed(2)}%
                  </td>
                  <td>
                    <span className="tag-pill">{batch.status}</span>
                  </td>
                  <td>
                    <span>{formatDateTime(batch.updated_at)}</span>
                  </td>
                  <td>
                    <IntentLink href={`/reports/batches/${batch.id}`}>详情</IntentLink>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

export function ReportsHubView() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const activeKey = parseTab(searchParams?.get("tab"));

  const items = useMemo(
    () => [
      {
        key: "reports",
        label: "报告",
        children: activeKey === "reports" ? <ReportsView /> : null,
      },
      {
        key: "batches",
        label: "报告批次",
        children: activeKey === "batches" ? <ReportBatchesTab /> : null,
      },
    ],
    [activeKey],
  );

  return (
    <div className="page-stack reports-hub">
      <Tabs
        activeKey={activeKey}
        items={items}
        onChange={(key) => {
          const next = parseTab(key);
          const params = new URLSearchParams(searchParams?.toString() || "");
          if (next === "reports") {
            params.delete("tab");
          } else {
            params.set("tab", next);
          }
          const query = params.toString();
          router.push(query ? `/reports?${query}` : "/reports");
        }}
      />
    </div>
  );
}

// 暴露给详情页跳转回来时定位 Tab。
export function resolveReportsHubTab(value: string | null | undefined): TabKey {
  return parseTab(value);
}

export function isReportsHubTab(value: string | null | undefined): value is TabKey {
  return typeof value === "string" && TAB_KEYS.includes(value as TabKey);
}
