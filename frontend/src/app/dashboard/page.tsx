import { Skeleton } from "antd";
import { Suspense } from "react";
import { DashboardView } from "@/components/dashboard-view";
import "@/styles/page-dashboard.css";

// `/dashboard` 作为首页工作台的兼容别名保留，便于旧链接继续可用。
export default function DashboardPage() {
  return (
    <Suspense fallback={<Skeleton active paragraph={{ rows: 10 }} />}>
      <DashboardView />
    </Suspense>
  );
}
