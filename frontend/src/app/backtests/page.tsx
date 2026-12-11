import { BacktestsView } from "@/components/backtests-view";
import { DeferredErrorBoundary } from "@/components/deferred-error-boundary";

export default function BacktestsPage() {
  return (
    <DeferredErrorBoundary>
      <BacktestsView />
    </DeferredErrorBoundary>
  );
}
