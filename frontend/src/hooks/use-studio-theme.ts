"use client";

import { useSyncExternalStore } from "react";
import { STUDIO_THEMES } from "@/lib/theme";
import { getServerThemeSnapshot, getThemeSnapshot, subscribeTheme } from "@/lib/theme-store";

export function useStudioTheme() {
  const id = useSyncExternalStore(subscribeTheme, getThemeSnapshot, getServerThemeSnapshot);
  return STUDIO_THEMES[id];
}
