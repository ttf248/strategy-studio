import { ReportsHubView } from "@/components/reports-hub-view";
import { DeferredErrorBoundary } from "@/components/deferred-error-boundary";

export default function ReportsPage() {
  return (
    <DeferredErrorBoundary>
      <ReportsHubView />
    </DeferredErrorBoundary>
  );
}
