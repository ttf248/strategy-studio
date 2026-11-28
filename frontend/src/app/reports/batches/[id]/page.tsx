import { notFound } from "next/navigation";
import { ReportBatchDetailView } from "@/components/report-batch-detail-view";
import { DeferredErrorBoundary } from "@/components/deferred-error-boundary";

export default async function ReportBatchPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const batchId = Number(id);
  if (!Number.isInteger(batchId) || batchId <= 0) notFound();
  return (
    <DeferredErrorBoundary>
      <ReportBatchDetailView batchId={batchId} />
    </DeferredErrorBoundary>
  );
}
