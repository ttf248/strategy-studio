import { ReportDetailView } from "@/components/report-detail";
import { DeferredErrorBoundary } from "@/components/deferred-error-boundary";

type ReportDetailPageProps = {
  params: Promise<{ id: string }>;
};

export default async function ReportDetailPage({ params }: ReportDetailPageProps) {
  const resolved = await params;
  return (
    <DeferredErrorBoundary>
      <ReportDetailView reportId={resolved.id} />
    </DeferredErrorBoundary>
  );
}
