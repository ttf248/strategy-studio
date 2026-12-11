import { Skeleton } from "antd";
import dynamic from "next/dynamic";

// 行情数据总览页：拆分 chunk，避免首屏加载覆盖度/指标/聚合组件。
const MarketDataView = dynamic(
  () => import("@/components/market-data-view").then((m) => m.MarketDataView),
  {
    loading: () => <Skeleton active paragraph={{ rows: 12 }} />,
  },
);

export default function MarketDataPage() {
  return <MarketDataView />;
}
