import { Skeleton } from "antd";
import { Suspense } from "react";
import { DashboardView } from "@/components/dashboard-view";
import "@/styles/page-dashboard.css";

function HomeLoadingFallback() {
  return (
    <div className="page-stack dashboard-workspace" aria-busy="true">
      <section className="page-hero page-hero--no-side is-dashboard" aria-label="工作台决策板">
        <div className="page-hero-main">
          <div className="wb-hero-copy">
            <span className="wb-kicker">策略研究</span>
            <h1 className="wb-page-title wb-hero-statement">工作台驾驶舱</h1>
            <p className="wb-hero-subtitle">一站式进入数据、模板、实验与运维，把所有功能入口和运行状态收束到顶层。</p>
          </div>
        </div>
      </section>
      <div className="dash-summary">
        <Skeleton active paragraph={{ rows: 4 }} />
      </div>
    </div>
  );
}

export default function Home() {
  return (
    <Suspense fallback={<HomeLoadingFallback />}>
      <DashboardView />
    </Suspense>
  );
}
