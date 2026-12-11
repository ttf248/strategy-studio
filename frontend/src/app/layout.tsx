import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { AntdRegistry } from "@ant-design/nextjs-registry";
import { ThemeProvider } from "@/components/theme-provider";
import { DEFAULT_THEME, THEME_BOOTSTRAP_SCRIPT } from "@/lib/theme";
import { ThemeStyles } from "@/components/theme-styles";
import "./globals.css";
import { RuntimeCapabilitiesProvider } from "@/components/runtime-capabilities-context";
import { readServerRuntimeCapabilities } from "@/lib/server-runtime-capabilities";
import { ConsoleShell } from "@/components/console-shell";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Strategy Studio · 策略工作台",
  description: "面向策略研究与回测复盘的 ETF 平台",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" data-theme={DEFAULT_THEME} className={`${geistSans.variable} ${geistMono.variable}`} suppressHydrationWarning>
      <head>
        <ThemeStyles />
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOTSTRAP_SCRIPT }} />
      </head>
      <body>
        <AntdRegistry>
          <ThemeProvider>
            <RuntimeCapabilitiesProvider initialCapabilities={readServerRuntimeCapabilities()}>
              <ConsoleShell>{children}</ConsoleShell>
            </RuntimeCapabilitiesProvider>
          </ThemeProvider>
        </AntdRegistry>
      </body>
    </html>
  );
}
