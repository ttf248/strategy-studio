import { Skeleton } from "antd";
import dynamic from "next/dynamic";
import { Suspense } from "react";

// K 线工作台含重型图表与大量计算，单独拆 chunk；进入路由前不参与首屏 bundle。
// 注：next/dynamic 的 ssr:false 仅在 Client Component 中可用；page.tsx 是 Server Component，
// 这里保留默认 SSR 让代码分块生效（客户端 chunk 在首屏之后按需加载）。
const MarketDataKlineView = dynamic(
  () => import("@/components/market-data-kline-view").then((m) => m.MarketDataKlineView),
);

function KlineFallback() {
  return (
    <div className="page-stack">
      <div className="page-heading">
        <div className="page-heading-main">
          <h1 className="page-title">行情研究</h1>
        </div>
      </div>
      <section className="section-card route-fallback-card" aria-label="行情研究上下文">
        <h2>价格、宏观与指标</h2>
        <Skeleton active paragraph={{ rows: 6 }} />
      </section>
    </div>
  );
}

export default function MarketDataKlinePage() {
  return (
    <Suspense fallback={<KlineFallback />}>
      <MarketDataKlineView />
    </Suspense>
  );
}
