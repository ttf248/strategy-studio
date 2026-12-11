"use client";
import { useState } from "react";
import { DcaConfigComposer, type DcaConfigComposerProps } from "@/components/dca/dca-config-composer";
import { DEFAULT_DCA_PARAMETERS, type DcaParameters } from "@/lib/dca-config-rules";

export { DEFAULT_DCA_PARAMETERS, type DcaParameters };

type SettingsProps = Omit<DcaConfigComposerProps, "surface" | "value" | "onChange" | "onSubmit"> & {
  parameters: DcaParameters;
  onApply: (parameters: DcaParameters) => void;
  draftState?: { value: DcaParameters; onChange: (value: DcaParameters) => void };
  surface?: "kline-history" | "kline-rolling";
};

export function DcaSettingsForm({ parameters, onApply, draftState, surface = "kline-history", ...props }: SettingsProps) {
  const [draft, setDraft] = useState(() => ({ ...DEFAULT_DCA_PARAMETERS, ...parameters }));
  return <DcaConfigComposer {...props} surface={surface} value={draftState?.value ?? draft}
    onChange={draftState?.onChange ?? setDraft} onSubmit={onApply} />;
}
