import { Skeleton } from "antd";
import dynamic from "next/dynamic";

// 运行维护页：聚合 platform/processes/queue/logs/health-check 等多个 endpoint，
// 单独拆 chunk；其他路由首屏无需加载。
const PlatformStatusView = dynamic(
  () => import("@/components/platform-status-view").then((m) => m.PlatformStatusView),
  {
    loading: () => <Skeleton active paragraph={{ rows: 12 }} />,
  },
);

export default function PlatformPage() {
  return <PlatformStatusView />;
}
