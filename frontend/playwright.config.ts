import { defineConfig } from "@playwright/test";

const frontendPort = process.env.PLAYWRIGHT_FRONTEND_PORT ?? "3000";
const backendOrigin =
  process.env.STRATEGY_STUDIO_API_ORIGIN ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "http://127.0.0.1:8000";
const localNoProxyHosts = ["127.0.0.1", "localhost", "::1"];

function mergeNoProxy(value: string | undefined): string {
  const entries = new Set(
    (value ?? "")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean),
  );
  for (const host of localNoProxyHosts) entries.add(host);
  return Array.from(entries).join(",");
}

// 本地冒烟测试可能在系统代理环境下运行；Playwright 的 webServer 探测必须直连本机服务。
const noProxy = mergeNoProxy(process.env.NO_PROXY ?? process.env.no_proxy);
process.env.NO_PROXY = noProxy;
process.env.no_proxy = noProxy;

export default defineConfig({
  testDir: "./tests/smoke",
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${frontendPort}`,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  webServer: {
    command: `node scripts/start-playwright-server.cjs`,
    url: `http://127.0.0.1:${frontendPort}`,
    reuseExistingServer: true,
    timeout: 120_000,
    env: {
      ...process.env,
      HOSTNAME: "127.0.0.1",
      PORT: frontendPort,
      STRATEGY_STUDIO_API_ORIGIN: backendOrigin,
      NEXT_PUBLIC_API_BASE_URL: backendOrigin,
      NO_PROXY: noProxy,
      no_proxy: noProxy,
    },
  },
});
