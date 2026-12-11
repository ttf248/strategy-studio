import { Skeleton } from "antd";
import dynamic from "next/dynamic";
import { Suspense } from "react";
import { PageHero } from "@/components/page-hero";

// 信号预览页：拆 chunk，进入该路由前不参与首屏 bundle。
const SignalsPreviewView = dynamic(
  () => import("@/components/signals-preview-view").then((m) => m.SignalsPreviewView),
);

function SignalsPreviewFallback() {
  return (
    <div className="page-stack">
      <PageHero
        ariaLabel="信号预览"
        kicker="Signal Preview"
        title="信号预览"
        subtitle="正在加载闭环交易段、分组统计和筛选工具。"
      />
      <Skeleton active paragraph={{ rows: 8 }} />
    </div>
  );
}

export default function SignalsPreviewPage() {
  return (
    <Suspense fallback={<SignalsPreviewFallback />}>
      <SignalsPreviewView />
    </Suspense>
  );
}
