import type { MarketCoverage, MarketDataHeaderSummary, MarketDataIndicatorDefinition, MarketDataIngestionJob, MarketDataPageSummary, MarketDataSignalDefinition } from "./market-data";
import type { BacktestJob, BacktestJobSummary, ReportLibrarySummary, ReportSummary, StrategyCapability, StrategyTemplate } from "./research";

export type PlatformStatus = {
  api: {
    status: string;
    host: string;
    port: number;
    base_url: string;
    // 进程内滑动窗口聚合（platform_metrics.fetch_runtime_metrics()）：
    runtime?: {
      rps: number;
      avg_duration_ms: number | null;
      p95_duration_ms: number | null;
      error_rate_pct: number;
      recent_request_count: number;
      recent_error_count: number;
      total_requests: number;
      total_errors: number;
      uptime_seconds: number;
      window_seconds: number;
      availability_pct?: number;
    };
  };
  frontend: {
    status: string;
    host: string;
    port: number;
    base_url: string;
    runtime?: {
      response_time_ms: number | null;
      error_rate_pct: number;
      availability_pct: number;
      cdn_hit_rate_pct: number | null;
      status_code?: number | null;
      probe_count?: number;
      recent_error_count?: number;
      window_seconds?: number;
      cache_sample_count?: number;
      last_probe_at?: string;
    };
  };
  database: {
    status: string;
    url: string;
    error?: string;
    // 后端 /api/platform/status 实际返回的扩展字段；前端按需消费。
    url_source?: string;
    configured_database?: string;
    admin_database?: string;
    pool?: {
      pool_size?: number;
      max_overflow?: number;
      pool_timeout?: number;
      pool_recycle?: number;
    };
    database_exists?: boolean;
    alembic_head?: string;
    current_database?: string;
    table_count?: number;
    table_preview?: string[];
    alembic_revision?: string;
    migration_state?: string;
    // 后端通过 pg_stat_activity 查询的活跃连接数，以及 PostgreSQL 服务端的 max_connections。
    // 用于运维页"连接数"显示，提供比 pool_size 更真实的运行时口径。
    active_connections?: number | null;
    server_max_connections?: number | null;
    runtime?: {
      slow_queries?: number | null;
      replication_lag_seconds?: number | null;
      availability_pct?: number | null;
    };
  };
  market_data_runtime: {
    yahoo: {
      status: string;
      proxy_configured: boolean;
      proxy_source: string;
      default_proxy_env?: string;
      system_proxy_candidate?: string;
      system_proxy_enabled?: boolean;
      system_proxy_source?: string;
      warning_message?: string;
      default_symbol_set: string;
      workflow_intervals: string[];
      runtime?: {
        latest_sync_at?: string;
        latest_sync_age_seconds?: number | null;
        today_processed_symbols?: number;
        success_rate_pct?: number | null;
        current_sync_target?: string;
        recent_job_count?: number;
        recent_failed_jobs?: number;
      };
    };
  };
  heartbeats: Array<{
    service_name: string;
    status: string;
    pid: number;
    started_at: string;
    last_seen_at: string;
    age_seconds: number;
    details: Record<string, unknown>;
  }>;
  queue: Record<string, number>;
  queue_runtime?: {
    throughput_per_minute?: number | null;
    avg_wait_seconds?: number | null;
    latency_seconds?: number | null;
    window_minutes?: number;
    completed_today?: number;
    failed_today?: number;
    today_start_at?: string;
  };
  process_control_enabled: boolean;
};

export type PlatformProcess = {
  pid: number;
  name: string;
  service_name: string;
  role?: string;
  status?: string;
  created_at: string;
  last_seen_at?: string;
  cpu_percent?: number | null;
  cpu_seconds?: number | null;
  memory_mb?: number | null;
  uptime_seconds?: number | null;
  command_line: string;
  process_source?: string;
};

export type PlatformLogs = {
  service: string;
  source?: string;
  lines: string[];
  level?: string;
  q?: string;
  source_files?: Array<{
    service: string;
    path: string;
    updated_at: string;
    size_bytes?: number | null;
    tail_start_byte?: number | null;
    tail_end_byte?: number | null;
    tail_line_count?: number;
    tail_truncated_head?: boolean;
  }>;
  window?: {
    requested_limit: number;
    limit: number;
    max_limit: number;
    returned_count: number;
    source_count: number;
    generated_at: string;
    empty_reason?: string;
    tail?: boolean;
    tail_window_bytes?: number;
    source_bytes?: number;
    truncated_head?: boolean;
  };
  entries?: Array<{
    timestamp?: string;
    level: string;
    service: string;
    component?: string;
    message: string;
    raw: string;
  }>;
};

export type PlatformQueueDetail = {
  summary: Record<string, number>;
  runtime: {
    throughput_per_minute?: number | null;
    avg_wait_seconds?: number | null;
    latency_seconds?: number | null;
    completed_today?: number;
    failed_today?: number;
  };
  items: Array<{
    id: number;
    kind: "backtest" | "ingestion" | string;
    label: string;
    target: string;
    status: string;
    progress_percent: number;
    requested_at: string;
    started_at?: string;
    completed_at?: string;
    elapsed_seconds?: number | null;
    error_message?: string;
    source: string;
    targets_total?: number;
    targets_completed?: number;
    rows_inserted?: number;
    rows_updated?: number;
    error_count?: number;
  }>;
  window: {
    limit: number;
    returned_count: number;
    generated_at: string;
    error?: string;
  };
};

export type PlatformHealthCheck = {
  status: string;
  checked_at: string;
  summary: {
    total: number;
    ok: number;
    warning: number;
    error: number;
  };
  checks: Array<{
    key: string;
    label: string;
    status: string;
    detail: string;
  }>;
};

export type PlatformMetadata = {
  market_data: {
    providers: Array<{ key: string; label: string }>;
    sync_modes: Array<{ key: string; label: string; description: string }>;
  };
};

export type DashboardHeaderSummary = {
  data: MarketDataHeaderSummary;
  backtests: BacktestJobSummary;
  reports: ReportLibrarySummary;
  generated_at: string;
};

export type DashboardSnapshot = {
  stats: MarketDataPageSummary & {
    coverages: MarketCoverage[];
    backtest_coverages: MarketCoverage[];
  };
  jobs: BacktestJob[];
  ingestion_jobs: MarketDataIngestionJob[];
  reports: ReportSummary[];
  header_summary: DashboardHeaderSummary;
};

export type WorkbenchSnapshot = {
  stats: MarketDataPageSummary & {
    coverages: MarketCoverage[];
    backtest_coverages: MarketCoverage[];
  };
  coverages: MarketCoverage[];
  backtest_coverages: MarketCoverage[];
  ingestion_jobs: MarketDataIngestionJob[];
  jobs: BacktestJob[];
  backtest_summary: BacktestJobSummary;
  reports: ReportSummary[];
  report_summary: ReportLibrarySummary;
  templates: StrategyTemplate[];
  strategy_capabilities: StrategyCapability[];
  header_summary: DashboardHeaderSummary;
};

export type ResearchCatalogResponse = {
  indicators: MarketDataIndicatorDefinition[];
  signals: MarketDataSignalDefinition[];
};
