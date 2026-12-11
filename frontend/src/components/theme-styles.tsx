"use client";

// Client Component 仍输出服务端 HTML；Antd 的公共 API 在该边界内可安全用于 SSR。
import { theme as antdTheme } from "antd";
import { DEFAULT_THEME, STUDIO_THEMES, getAntdTheme } from "@/lib/theme";

const kebab = (value: string) => value.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`);

export function buildThemeStyleSheet(): string {
  return Object.values(STUDIO_THEMES).map(theme => {
    const selector = `html[data-theme="${theme.id}"]`;
    const root = theme.id === DEFAULT_THEME ? `:root,${selector}` : selector;
    const variables = Object.entries(theme.tokens).map(([key, value]) => `--${key}:${value}`).join(";");
    const ant = Object.entries(antdTheme.getDesignToken(getAntdTheme(theme)))
      .filter(([key, value]) => typeof value === "string" && (key.startsWith("color") || key.startsWith("boxShadow")))
      .map(([key, value]) => `--ant-${kebab(key)}:${value}`).join(";");
    return `${root}{${variables}}${selector} .css-var-studio{${ant}}`;
  }).join("\n");
}

const styleSheet = buildThemeStyleSheet();
export function ThemeStyles() {
  return <style id="studio-theme-tokens" dangerouslySetInnerHTML={{ __html: styleSheet }} />;
}
