"use client";

import { BgColorsOutlined } from "@ant-design/icons";
import { Dropdown } from "antd";
import { useStudioTheme } from "@/hooks/use-studio-theme";
import { STUDIO_THEMES, type ThemeId } from "@/lib/theme";
import { setStudioTheme } from "@/lib/theme-store";

export function ThemeSwitcher() {
  const theme = useStudioTheme();
  return <Dropdown trigger={["click"]} menu={{
    selectable: true, selectedKeys: [theme.id],
    items: Object.values(STUDIO_THEMES).map(item => ({ key: item.id, label: item.id === "cool-blue" ? `${item.label}（默认）` : item.label })),
    onClick: ({ key }) => setStudioTheme(key as ThemeId),
  }}>
    <button type="button" className="topbar-v2-icon-btn" aria-label="切换主题" title={`主题：${theme.label}`}><BgColorsOutlined /></button>
  </Dropdown>;
}
