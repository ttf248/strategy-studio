import { expect, test } from "@playwright/test";

test("维护页按模式 Tabs 展示概览、进程、日志与诊断工具", async ({ page }) => {
  let cleanupCalled = false;
  let integrityReportCalled = false;
  let logExportCalled = false;
  let healthCheckCalled = false;
  let databaseCheckCalled = false;
  let metadataCalled = false;

  await page.route("**/api/platform/status", async (route) => {
    await route.fulfill({
      json: {
        api: {
          status: "ok",
          host: "127.0.0.1",
          port: 8000,
          base_url: "http://127.0.0.1:8000",
          runtime: {
            rps: 42.6,
            avg_duration_ms: 96,
            p95_duration_ms: 128,
            error_rate_pct: 0.03,
            recent_request_count: 2556,
            recent_error_count: 1,
            total_requests: 8642,
            total_errors: 2,
            uptime_seconds: 420000,
            window_seconds: 60,
            availability_pct: 99.97,
          },
        },
        frontend: {
          status: "ok",
          host: "127.0.0.1",
          port: 3000,
          base_url: "http://127.0.0.1:3000",
          runtime: {
            response_time_ms: 186,
            error_rate_pct: 0.02,
            availability_pct: 99.99,
            cdn_hit_rate_pct: 96.1,
            status_code: 200,
            probe_count: 12,
            recent_error_count: 0,
            window_seconds: 60,
            cache_sample_count: 12,
            last_probe_at: "2026-06-12 08:00:00+08:00",
          },
        },
        database: {
          status: "ok",
          url: "postgresql://local/strategy_studio",
          active_connections: 42,
          server_max_connections: 200,
          alembic_revision: "20260614_0014",
          runtime: { slow_queries: 2, replication_lag_seconds: 0.3, availability_pct: 100 },
        },
        market_data_runtime: {
          yahoo: {
            status: "ok",
            proxy_configured: true,
            proxy_source: "env:HTTPS_PROXY",
            default_symbol_set: "nasdaq_100",
            workflow_intervals: ["1d"],
            runtime: {
              latest_sync_at: "2026-06-12 08:00:00+08:00",
              latest_sync_age_seconds: 120,
              today_processed_symbols: 8642,
              success_rate_pct: 99.74,
              current_sync_target: "US Equities (1D)",
              recent_job_count: 12,
              recent_failed_jobs: 1,
            },
          },
        },
        heartbeats: [
          { service_name: "worker", status: "ok", pid: 1201, started_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:00+08:00", age_seconds: 3, details: { max_concurrent_jobs: 2 } },
        ],
        queue: { queued: 1, running: 1, cancel_requested: 0, failed: 0 },
        queue_runtime: {
          throughput_per_minute: 128,
          avg_wait_seconds: 2.1,
          latency_seconds: 2.1,
          window_minutes: 60,
          completed_today: 1842,
          failed_today: 12,
          today_start_at: "2026-06-12 00:00:00+08:00",
        },
        process_control_enabled: false,
      },
    });
  });
  await page.route("**/api/platform/processes", async (route) => {
    await route.fulfill({
      json: [
        // 同服务多实例：API Service 模拟 3 个进程实例，CPU 跨度从 12.3 到 73%，
        // 验证主行 CPU 取 max（73%）、内存取 sum（512+640+768 = 1920 MB）、徽章显示 × 3。
        { pid: 1200, name: "API Service", service_name: "api", role: "API", status: "ok", created_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:00+08:00", cpu_percent: 12.3, memory_mb: 512, uptime_seconds: 452000, command_line: "python main.py api", process_source: "listening_port:8000" },
        { pid: 1300, name: "API Service", service_name: "api", role: "API", status: "ok", created_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:30+08:00", cpu_percent: 73.0, memory_mb: 640, uptime_seconds: 452100, command_line: "python main.py api --worker=ingest", process_source: "listening_port:8001" },
        { pid: 1400, name: "API Service", service_name: "api", role: "API", status: "ok", created_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:00+08:00", cpu_percent: 24.5, memory_mb: 768, uptime_seconds: 452000, command_line: "python main.py api --worker=report", process_source: "listening_port:8002" },
        { pid: 1201, name: "Worker Service", service_name: "worker", role: "Worker", status: "ok", created_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:00+08:00", cpu_percent: 28.7, memory_mb: 1238, uptime_seconds: 451680, command_line: "python main.py worker" },
        { pid: 1203, name: "Frontend Proxy", service_name: "frontend", role: "Proxy", status: "ok", created_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:00+08:00", cpu_percent: 9.1, memory_mb: 384, uptime_seconds: 452180, command_line: "next dev", process_source: "listening_port:3000" },
        { pid: 1204, name: "Database (PostgreSQL)", service_name: "database", role: "Database", status: "ok", created_at: "2026-06-12 08:00:00+08:00", last_seen_at: "2026-06-12 08:01:00+08:00", cpu_percent: 16.6, memory_mb: 2509, uptime_seconds: 451860, command_line: "postgres", process_source: "listening_port:5432" },
        { pid: 1205, name: "Report Exporter", service_name: "report_exporter", role: "Exporter", status: "stale", created_at: "2026-06-12 07:55:00+08:00", last_seen_at: "2026-06-12 08:00:10+08:00", cpu_percent: 1.2, memory_mb: 96, uptime_seconds: 451500, command_line: "python main.py report-export-worker", process_source: "heartbeat" },
      ],
    });
  });
  await page.route("**/api/platform/logs?**", async (route) => {
    await route.fulfill({
      json: {
        service: "all",
        source: "logs/2026-06-12/http.log",
        source_files: [
          {
            service: "api",
            path: "logs/2026-06-12/http.log",
            updated_at: "2026-06-12 08:00:00+08:00",
            size_bytes: 40,
            tail_start_byte: 12,
            tail_end_byte: 40,
            tail_line_count: 1,
            tail_truncated_head: true,
          },
        ],
        window: {
          requested_limit: 200,
          limit: 200,
          max_limit: 500,
          returned_count: 1,
          source_count: 1,
          generated_at: "2026-06-12 08:00:01+08:00",
          empty_reason: "",
          tail: true,
          tail_window_bytes: 28,
          source_bytes: 40,
          truncated_head: true,
        },
        lines: ["2026-06-12 08:00:00 INFO api ready"],
        entries: [
          // 时间戳字段故意留空，验证前端会从 source_files[0].updated_at 反推一个近似时间
          // （日志接口原始 payload 缺失 timestamp 时给出 fallback）。
          {
            level: "INFO",
            service: "api",
            component: "API",
            message: "api ready",
            raw: "2026-06-12 08:00:00 INFO api ready",
          },
        ],
      },
    });
  });
  await page.route("**/api/platform/logs/export?**", async (route) => {
    logExportCalled = true;
    await route.fulfill({
      headers: {
        "content-type": "text/plain; charset=utf-8",
        "content-disposition": 'attachment; filename="platform-all-all-20260612-080000.log"',
        "x-log-line-count": "1",
        "x-log-tail-window-bytes": "28",
        "x-log-source-bytes": "40",
      },
      body: "# service=all\n# tail_window_bytes=28\n2026-06-12 08:00:00 INFO api ready\n",
    });
  });
  await page.route("**/api/platform/metadata", async (route) => {
    metadataCalled = true;
    await route.fulfill({
      json: {
        market_data: {
          providers: [{ key: "yahoo", label: "Yahoo" }],
          sync_modes: [
            { key: "single", label: "Yahoo 单周期同步", description: "按选定周期单次拉取并入库。" },
            { key: "pipeline", label: "Yahoo 工作流同步", description: "按运行时配置串行执行多个周期同步；未配置时默认只同步日 K。" },
          ],
          sources: [
            {
              key: "yahoo",
              label: "Yahoo",
              kind: "market_data",
              status: "enabled",
              intervals: ["1d"],
              schedule_ids: ["daily_bars_sync"],
              description: "Yahoo Finance 行情数据源，覆盖日线同步链路。",
            },
          ],
        },
        macro_data: {
          sources: [
            {
              key: "yahoo",
              label: "yahoo",
              kind: "macro_data",
              status: "enabled",
              series: [
                { key: "usd_cny", code: "USD_CNY", name: "美元兑人民币", region: "global", category: "fx", unit: "CNY per USD" },
              ],
            },
            {
              key: "ustreasury",
              label: "ustreasury",
              kind: "macro_data",
              status: "enabled",
              series: [
                { key: "us_treasury_10y", code: "US_10Y_YIELD", name: "美国 10 年期国债收益率", region: "US", category: "yield", unit: "percent" },
              ],
            },
          ],
        },
        services: [
          { key: "api", label: "API Service", role: "API", description: "FastAPI 控制面和业务接口。" },
          { key: "worker", label: "Worker Service", role: "Worker", description: "回测任务和行情导入任务执行进程。" },
        ],
      },
    });
  });
  await page.route("**/api/platform/database-check", async (route) => {
    databaseCheckCalled = true;
    await route.fulfill({
      json: {
        status: "ok",
        url: "postgresql://local/strategy_studio",
        url_source: "env",
        configured_database: "strategy_studio",
        current_database: "strategy_studio",
        table_count: 42,
        table_preview: ["backtest_jobs", "data_ingestion_jobs"],
        alembic_revision: "20260614_0014",
        alembic_head: "20260614_0014",
        migration_state: "head",
        active_connections: 11,
        server_max_connections: 100,
        runtime: { slow_queries: 0, replication_lag_seconds: 0, availability_pct: 100 },
        summary: { total: 5, ok: 5, warning: 0, error: 0, unknown: 0 },
        checks: [
          { key: "target_connectivity", label: "目标库连接", status: "ok", detail: "strategy_studio" },
          { key: "database_exists", label: "业务库存在", status: "ok", detail: "业务库 strategy_studio 已存在。" },
          { key: "migration_state", label: "迁移版本", status: "ok", detail: "当前版本 20260614_0014 已到代码头。" },
          { key: "runtime_metrics", label: "运行指标", status: "ok", detail: "慢查询 0，复制延迟 0s。" },
          { key: "configuration", label: "连接配置", status: "ok", detail: "连接串来源：env。" },
        ],
      },
    });
  });
  await page.route("**/api/platform/health-check", async (route) => {
    healthCheckCalled = true;
    await route.fulfill({
      json: {
        status: "ok",
        checked_at: "2026-06-12 08:00:00+08:00",
        summary: { total: 7, ok: 7, warning: 0, error: 0 },
        checks: [
          { key: "api", label: "API 服务", status: "ok", detail: "可达；RPS 42.60，错误率 0.03%。" },
          { key: "frontend", label: "前端页面", status: "ok", detail: "可达；响应 186 ms。" },
          { key: "database", label: "数据库", status: "ok", detail: "连接 42 / 200，慢查询 0，复制延迟 0.3s。" },
          { key: "queue", label: "数据刷新", status: "ok", detail: "等待 1 / 运行 1 / 失败 0。" },
          { key: "yahoo_proxy", label: "Yahoo 代理", status: "ok", detail: "代理已就绪；成功率 99.74%。" },
        ],
      },
    });
  });
  await page.route("**/api/platform/integrity-report/export?**", async (route) => {
    integrityReportCalled = true;
    await route.fulfill({
      headers: {
        "content-type": "application/json; charset=utf-8",
        "content-disposition": 'attachment; filename="platform-integrity-report-20260612-080000.json"',
        "x-integrity-section-count": "5",
        "x-integrity-range-preset": "6h",
      },
      body: JSON.stringify({
        generated_at: "2026-06-12 08:00:00+08:00",
        range_preset: "6h",
        summary: { process_count: 6, queue_items: 2, log_lines: 1 },
        status: {},
        processes: [],
        queue_timeseries: {},
        queue_detail: {},
        logs: {},
      }),
    });
  });
  await page.route("**/api/platform/jobs/cleanup", async (route) => {
    cleanupCalled = true;
    await route.fulfill({
      json: {
        older_than_days: 90,
        cutoff_at: "2026-03-17 00:00:00+08:00",
        deleted_backtest_jobs: 2,
        deleted_ingestion_jobs: 1,
        deleted_export_records: 1,
        deleted_files: ["reports/old.json"],
        summary: { deleted_jobs: 3, deleted_records: 1, deleted_files: 1, total_deleted: 5 },
        scope: {
          retention_days: 90,
          terminal_backtest_statuses: ["succeeded", "failed", "cancelled"],
          terminal_ingestion_statuses: ["completed", "failed", "cancelled"],
          includes_report_exports: true,
        },
      },
    });
  });

  await page.goto("/platform");

  // 概览模式：PageHero + 4 张系统概览卡片
  await expect(page.getByRole("heading", { name: "运行维护" })).toBeVisible();
  await expect(page.getByLabel("维护状态总览")).toBeVisible();
  await expect(page.getByRole("tablist", { name: "运维模式" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "概览" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("link", { name: "新建任务" })).toBeVisible();
  await expect(page.getByRole("button", { name: "刷新任务状态" })).toBeVisible();
  await expect(page.getByRole("button", { name: "系统自检" })).toBeVisible();
  await expect(page.getByText("服务摘要")).toBeVisible();
  await expect(page.getByText("数据刷新", { exact: true })).toBeVisible();
  await expect(page.getByText("API 服务", { exact: true })).toBeVisible();
  await expect(page.getByText("数据库", { exact: true })).toBeVisible();
  await expect(page.getByText("前端状态", { exact: true })).toBeVisible();
  await expect(page.getByText("CDN 命中率 96.1%")).toBeVisible();
  await expect(page.locator("img[src='/platform/card-queue.svg']")).toBeVisible();

  // 服务进程模式
  await page.getByRole("tab", { name: "服务进程" }).click();
  await expect(page.getByRole("tab", { name: "服务进程" })).toHaveAttribute("aria-selected", "true");
  const processSection = page.locator("section[aria-label='服务进程']");
  await expect(processSection).toBeVisible();
  await expect(processSection.getByLabel("全部服务进程列表")).toBeVisible();
  await expect(processSection.getByText("Report Exporter")).toBeVisible();
  await expect(processSection.getByText("PID 1205")).toBeVisible();
  await expect(processSection.getByText("心跳过期")).toBeVisible();
  // 命令行在新布局里通过 title 悬浮提示，对单实例服务不再占用主行空间。
  const reportExporterTooltip = processSection
    .locator(".pf-process-row-main")
    .filter({ hasText: "Report Exporter" })
    .locator("strong[title]")
    .first();
  await expect(reportExporterTooltip).toHaveAttribute("title", /python main\.py report-export-worker/);

  // 进程按 service_name 聚合：API Service 模拟 3 个实例（PIDs 1200/1300/1400），
  // 验证主行 CPU 取 max（73%）、内存取 sum（512+640+768 = 1920 MB）、徽章 × 3。
  // 主行展示最新一次心跳（PID 1300），子行折叠展示其余两个 PID。
  const apiMainRow = processSection.locator(".pf-process-row-main").filter({ hasText: "API Service" });
  await expect(apiMainRow).toBeVisible();
  await expect(apiMainRow.locator(".pf-process-instance-badge")).toHaveText("× 3");
  await expect(apiMainRow).toContainText("PID 1300");
  await expect(apiMainRow).toContainText("73.0%");
  // 内存合计 512+640+768 = 1920 MB，formatMemory 会自动转 GB。
  await expect(apiMainRow).toContainText(/1\.88 GB|1920 MB/);
  // 同一 service 主行只渲染 1 个，避免出现截图里的列宽塌陷。
  const apiMainRowCount = await processSection.locator(".pf-process-row-main").filter({ hasText: "API Service" }).count();
  expect(apiMainRowCount).toBe(1);
  // 子行展开另外 2 个 PID：1200 与 1400。
  const apiSubRows = processSection.locator(".pf-process-row-sub");
  await expect(apiSubRows.filter({ hasText: "PID 1200" })).toBeVisible();
  await expect(apiSubRows.filter({ hasText: "PID 1400" })).toBeVisible();

  // 运行日志模式
  await page.getByRole("tab", { name: "运行日志" }).click();
  await expect(page.getByRole("tab", { name: "运行日志" })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator("article[aria-label='运行日志面板']")).toBeVisible();
  await expect(page.getByPlaceholder("搜索日志内容...")).toBeVisible();
  const logViewport = page.locator(".pf-log-viewport");
  await expect(logViewport.getByText("[API]")).toBeVisible();
  await expect(logViewport.getByText("api ready")).toBeVisible();
  // 日志接口未填 timestamp 时，前端用 source_files[0].updated_at 反推一个近似时间，
  // 不再显示 "—" 占位符；toISOString 会把 +08:00 转成 UTC 字符串，匹配 2026-06-12 00:00:00 前缀。
  const firstLogTime = logViewport.locator(".pf-log-time").first();
  await expect(firstLogTime).not.toHaveText("—");
  await expect(firstLogTime).toContainText("2026-06-12");
  await page.getByLabel("展开日志").click();
  const logDialog = page.getByRole("dialog", { name: /运行日志 · 最新 200 条 · 1 行/ });
  await expect(logDialog).toBeVisible();
  await expect(logDialog.getByText("导出当前视图")).toBeVisible();
  await logDialog.getByRole("button", { name: "Close" }).click();
  await expect(logDialog).toBeHidden();

  // 诊断工具模式
  await page.getByRole("tab", { name: "诊断工具" }).click();
  await expect(page.getByRole("tab", { name: "诊断工具" })).toHaveAttribute("aria-selected", "true");
  const diagnosticsSection = page.locator("section[aria-label='诊断工具']");
  await expect(diagnosticsSection).toBeVisible();
  await expect(diagnosticsSection.getByText("数据库诊断")).toBeVisible();
  await expect(diagnosticsSection.getByText("系统自检")).toBeVisible();
  await expect(diagnosticsSection.getByText("清理过期任务")).toBeVisible();
  await expect(diagnosticsSection.getByText("数据源元数据")).toBeVisible();
  await expect(diagnosticsSection.getByText("数据完整报告")).toBeVisible();

  // 诊断工具：运行数据库诊断并查看详情弹窗
  await diagnosticsSection.getByRole("button", { name: "运行诊断" }).click();
  await expect.poll(() => databaseCheckCalled).toBe(true);
  const databaseDialog = page.getByRole("dialog", { name: "数据库诊断" });
  await expect(databaseDialog).toBeVisible();
  await expect(databaseDialog.getByText("目标库连接")).toBeVisible();
  await expect(databaseDialog.getByText("业务库存在")).toBeVisible();
  await expect(databaseDialog.getByText("11 / 100")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(databaseDialog).toBeHidden();

  // 诊断工具：运行系统自检
  await diagnosticsSection.getByRole("button", { name: "运行自检" }).click();
  await expect.poll(() => healthCheckCalled).toBe(true);
  const healthDialog = page.getByRole("dialog", { name: "系统自检" });
  await expect(healthDialog).toBeVisible();
  await expect(healthDialog.getByText("API 服务")).toBeVisible();
  await expect(healthDialog.getByText("7 / 7")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(healthDialog).toBeHidden();

  // 诊断工具：清理过期任务
  await diagnosticsSection.getByRole("button", { name: "立即清理" }).click();
  await expect.poll(() => cleanupCalled).toBe(true);
  const cleanupDialog = page.getByRole("dialog", { name: "清理过期任务" });
  await expect(cleanupDialog).toBeVisible();
  await expect(cleanupDialog.getByText("任务记录")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(cleanupDialog).toBeHidden();

  // 诊断工具：数据源元数据
  await diagnosticsSection.getByRole("button", { name: "查看数据源" }).click();
  await expect.poll(() => metadataCalled).toBe(true);
  const metadataDialog = page.getByRole("dialog", { name: "平台数据源" });
  await expect(metadataDialog).toBeVisible();
  await expect(page.getByText("Yahoo Finance 行情数据源，覆盖日线同步链路。")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(metadataDialog).toBeHidden();

  // 诊断工具：数据完整报告生成（按钮文案由 "下载报告" 改为 "生成报告"，与其它卡主操作动词统一）
  await diagnosticsSection.getByRole("button", { name: "生成报告" }).click();
  await expect.poll(() => integrityReportCalled).toBe(true);
  await expect(page.getByText("数据完整报告已下载（5 段）")).toBeVisible();

  // 概览模式下仍可导出日志
  await page.getByRole("tab", { name: "概览" }).click();
  await expect(page.getByRole("tab", { name: "概览" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "导出日志" }).click();
  await expect.poll(() => logExportCalled).toBe(true);
  await expect(page.getByText("已导出 1 行日志")).toBeVisible();
});
