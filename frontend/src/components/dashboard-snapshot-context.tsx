"use client";

import { createContext, useContext } from "react";
import type { DashboardSnapshot } from "@/lib/api-types/platform";

export type DashboardSnapshotState = {
  snapshot: DashboardSnapshot | null;
  ready: boolean;
  error: string | null;
};

export type DashboardSnapshotContextValue = DashboardSnapshotState & {
  refresh: (showBusy?: boolean) => Promise<void>;
};

export const emptyDashboardSnapshotState: DashboardSnapshotState = {
  snapshot: null,
  ready: false,
  error: null,
};

const DashboardSnapshotContext = createContext<DashboardSnapshotContextValue | null>(null);

export function DashboardSnapshotProvider({
  value,
  children,
}: {
  value: DashboardSnapshotContextValue;
  children: React.ReactNode;
}) {
  return <DashboardSnapshotContext value={value}>{children}</DashboardSnapshotContext>;
}

export function useDashboardSnapshot(): DashboardSnapshotContextValue {
  const value = useContext(DashboardSnapshotContext);
  if (!value) {
    throw new Error("useDashboardSnapshot 必须在 DashboardSnapshotProvider 内使用。");
  }
  return value;
}
