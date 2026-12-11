import { Skeleton } from "antd";
import dynamic from "next/dynamic";
import { Suspense } from "react";

import "@/styles/page-experiments.css";

// 实验记录页：拆 chunk，仅在用户实际进入该路由时下载。
const ExperimentsView = dynamic(
  () => import("@/components/experiments-view").then((m) => m.ExperimentsView),
);

export default function ExperimentsPage() {
  return (
    <Suspense fallback={<Skeleton active paragraph={{ rows: 10 }} />}>
      <ExperimentsView />
    </Suspense>
  );
}