"use client";

import { ConfigProvider } from "antd";
import { useMemo, type ReactNode } from "react";
import { useStudioTheme } from "@/hooks/use-studio-theme";
import { getAntdTheme } from "@/lib/theme";

export function ThemeProvider({ children }: { children: ReactNode }) {
  const theme = useStudioTheme();
  const config = useMemo(() => getAntdTheme(theme), [theme]);
  return <ConfigProvider theme={config}>{children}</ConfigProvider>;
}
