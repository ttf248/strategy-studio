import { TemplatesView } from "@/components/templates-view";
import { DeferredErrorBoundary } from "@/components/deferred-error-boundary";

export default function TemplatesPage() {
  return (
    <DeferredErrorBoundary>
      <TemplatesView />
    </DeferredErrorBoundary>
  );
}
