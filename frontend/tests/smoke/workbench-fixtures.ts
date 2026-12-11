import type { Page } from "@playwright/test";

/** 回测任务对象形状，供 snapshot fixture 使用。 */
export interface WorkbenchJob {
  id: number;
  status: string;
  job_type: string;
  request_payload: Record<string, unknown>;
  progress_pct: number;
  runtime_details: Record<string, unknown>;
  submitted_at: string;
  started_at: string;
  completed_at: string;
  error_message: string;
  reports: Array<Record<string, unknown>>;
}

/** 导入任务对象形状。 */
interface IngestionJob {
  id: number;
  parent_job_id?: number | null;
  provider_key: string;
  provider_name: string;
  job_type: string;
  status: string;
  targets_total: number;
  targets_completed: number;
  rows_inserted: number;
  rows_updated: number;
  error_count: number;
  requested_at: string;
  completed_at: string;
  error_message: string;
  target_symbol: string;
  target_symbol_set: string;
  interval: string;
  requested_via: string;
  workflow_type: string;
  summary_json: Record<string, unknown>;
}

/** 键值对计数项。 */
interface KeyCount {
  key: string;
  count: number;
}

interface IntervalHealth {
  interval: string;
  symbol_count: number;
  bar_count: number;
  oldest_bar_date: string;
  latest_bar_date: string;
  freshness_floor_date: string;
  stale_after_days: number;
  is_stale: boolean;
  health: string;
  health_label: string;
}

interface MarketBreakdown {
  market: string;
  total_symbols: number;
  market_universe_symbol_count: number;
  with_kline_symbol_count: number;
  without_kline_symbol_count: number;
  daily_bar_count: number;
  minute_bar_counts: KeyCount[];
  oldest_bar_date: string;
  latest_bar_date: string;
  freshness_floor_date: string;
  stale_interval_count: number;
  health: string;
  health_label: string;
  interval_health: IntervalHealth[];
}

interface ManagementOverview {
  price_summary: {
    total_symbols: number;
    market_universe_symbol_count: number;
    with_kline_symbol_count: number;
    without_kline_symbol_count: number;
    daily_bar_count: number;
    minute_bar_counts: KeyCount[];
    oldest_bar_date: string;
    latest_bar_date: string;
    freshness_floor_date: string;
    stale_interval_count: number;
    health: string;
    health_label: string;
    interval_health: IntervalHealth[];
    market_breakdown: MarketBreakdown[];
  };
  macro_summary: {
    series_count: number;
    point_count: number;
    fx_series_count: number;
    yield_series_count: number;
    latest_data_date: string;
    latest_ingested_at: string;
    missing_count: number;
    stale_count: number;
    status: string;
    health_label: string;
    category_counts: KeyCount[];
    source_counts: KeyCount[];
  };
  freshness_policy: {
    interval_stale_thresholds: Array<{ interval: string; stale_after_days: number }>;
    default_intraday_stale_after_days: number;
  };
}

/** 行情覆盖条目。 */
interface Coverage {
  symbol: string;
  name: string;
  exchange: string;
  interval: string;
  bar_count: number;
  start_time: string;
  end_time: string;
  last_ingested_at: string;
  market_data_provider: string;
  market_data_adjustment_kind: string;
  backtest_source_kind: string;
}

/** K 线条目，覆盖行情主页面和完整 K 线页的 bars API。 */
interface PriceBar {
  symbol: string;
  interval: string;
  bar_time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  adj_close: number;
  volume: number;
  source: string;
}

/** 模板块对象。 */
interface Template {
  id: number;
  template_key: string;
  template_name: string;
  strategy_kind: string;
  interval: string;
  execution_profile: string;
  validation_start: string;
  lookback_days: number | null;
  validation_ratio: number | null;
  jobs: number;
  execution_overrides_json: Record<string, unknown>;
  parameter_space_json: Record<string, unknown>;
  description: string;
  is_active: boolean;
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

/** 策略能力条目。 */
interface StrategyCapability {
  strategy_kind: string;
  display_name: string;
  supported_intervals: string[];
  default_interval: string;
  interval_mode: string;
}

/** 完整 workbench snapshot 结构，所有数组字段使用宽类型避免 never[] 推断。 */
export interface WorkbenchSnapshot {
  stats: {
    instrument_count: number;
    total_bars: number;
    by_interval: Array<{ interval: string; bar_count: number }>;
    backtest_instrument_count: number;
    backtest_total_bars: number;
    backtest_by_interval: Array<{ interval: string; bar_count: number }>;
    provider_summaries: Record<string, unknown>[];
    recent_ingestion_jobs: IngestionJob[];
    recent_sync_runs: Record<string, unknown>[];
    coverages: Coverage[];
    backtest_coverages: Coverage[];
    header_summary: Record<string, unknown>;
    management_overview: ManagementOverview;
  };
  coverages: Coverage[];
  backtest_coverages: Coverage[];
  ingestion_jobs: IngestionJob[];
  jobs: WorkbenchJob[];
  backtest_summary: {
    total_count: number;
    active_count: number;
    completed_count: number;
    failed_count: number;
    status_counts: KeyCount[];
    type_counts: KeyCount[];
    market_counts: KeyCount[];
    interval_counts: KeyCount[];
    strategy_counts: KeyCount[];
    data_profile_counts: Record<string, unknown>[];
    latest_submitted_at: string;
    latest_completed_at: string;
    latest_failed_at: string;
  };
  reports: Array<Record<string, unknown>>;
  report_summary: {
    total_count: number;
    positive_count: number;
    market_counts: KeyCount[];
    asset_type_counts: KeyCount[];
    interval_counts: KeyCount[];
    strategy_counts: KeyCount[];
    data_profile_counts: Record<string, unknown>[];
    latest_created_at: string;
  };
  templates: Template[];
  strategy_capabilities: StrategyCapability[];
  header_summary: {
    data: Record<string, unknown>;
    backtests: Record<string, unknown>;
    reports: Record<string, unknown>;
    generated_at: string;
  };
}

function mockDailyBars(symbol: string): PriceBar[] {
  const normalizedSymbol = symbol || "SPY";
  return [
    { symbol: normalizedSymbol, interval: "1d", bar_time: "2025-12-29 00:00:00", open: 420.8, high: 424.3, low: 418.9, close: 423.1, adj_close: 423.1, volume: 52100000, source: "yahoo" },
    { symbol: normalizedSymbol, interval: "1d", bar_time: "2025-12-30 00:00:00", open: 423.4, high: 428.2, low: 422.7, close: 426.9, adj_close: 426.9, volume: 49800000, source: "yahoo" },
    { symbol: normalizedSymbol, interval: "1d", bar_time: "2025-12-31 00:00:00", open: 427.2, high: 430.8, low: 424.6, close: 429.5, adj_close: 429.5, volume: 55200000, source: "yahoo" },
    { symbol: normalizedSymbol, interval: "1d", bar_time: "2026-01-02 00:00:00", open: 428.6, high: 431.1, low: 425.3, close: 426.4, adj_close: 426.4, volume: 61100000, source: "yahoo" },
    { symbol: normalizedSymbol, interval: "1d", bar_time: "2026-01-05 00:00:00", open: 427.0, high: 434.6, low: 426.2, close: 433.8, adj_close: 433.8, volume: 58400000, source: "yahoo" },
    { symbol: normalizedSymbol, interval: "1d", bar_time: "2026-01-06 00:00:00", open: 434.1, high: 438.4, low: 431.7, close: 436.2, adj_close: 436.2, volume: 63900000, source: "yahoo" },
  ];
}

export function mockDashboardSnapshot() {
  const workbench = mockWorkbenchSnapshot();
  return {
    stats: workbench.stats,
    jobs: workbench.jobs,
    ingestion_jobs: workbench.ingestion_jobs,
    reports: workbench.reports,
    header_summary: workbench.header_summary,
  };
}

export function mockWorkbenchSnapshot(overrides: Partial<WorkbenchSnapshot> = {}): WorkbenchSnapshot {
  return {
    ...baseWorkbenchSnapshot(),
    ...overrides,
  };
}

function buildManagementOverview(
  coverages: Coverage[],
  macroSummary: {
    series_count: number;
    point_count: number;
    fx_series_count: number;
    yield_series_count: number;
    latest_data_date: string;
    latest_ingested_at: string;
    missing_count: number;
    stale_count: number;
    status: string;
    category_counts: KeyCount[];
    source_counts: KeyCount[];
  },
): ManagementOverview {
  const dailyCoverage = coverages.find((item) => item.interval === "1d");
  const minuteCoverage = coverages.find((item) => item.interval === "15m");
  return {
    price_summary: {
      total_symbols: 2,
      market_universe_symbol_count: 6,
      with_kline_symbol_count: 1,
      without_kline_symbol_count: 5,
      daily_bar_count: dailyCoverage?.bar_count ?? 0,
      minute_bar_counts: minuteCoverage ? [{ key: "15m", count: minuteCoverage.bar_count }] : [],
      oldest_bar_date: "2025-01-01",
      latest_bar_date: "2026-02-01",
      freshness_floor_date: "2026-02-01",
      stale_interval_count: 2,
      health: "attention",
      health_label: "待关注",
      interval_health: [
        {
          interval: "15m",
          symbol_count: 1,
          bar_count: minuteCoverage?.bar_count ?? 0,
          oldest_bar_date: "2026-01-01",
          latest_bar_date: "2026-02-01",
          freshness_floor_date: "2026-02-01",
          stale_after_days: 2,
          is_stale: true,
          health: "attention",
          health_label: "待关注",
        },
        {
          interval: "1d",
          symbol_count: 1,
          bar_count: dailyCoverage?.bar_count ?? 0,
          oldest_bar_date: "2025-01-01",
          latest_bar_date: "2026-02-01",
          freshness_floor_date: "2026-02-01",
          stale_after_days: 7,
          is_stale: true,
          health: "attention",
          health_label: "待关注",
        },
      ],
      market_breakdown: [
        {
          market: "HK",
          total_symbols: 1,
          market_universe_symbol_count: 3,
          with_kline_symbol_count: 0,
          without_kline_symbol_count: 3,
          daily_bar_count: 0,
          minute_bar_counts: minuteCoverage ? [{ key: "15m", count: minuteCoverage.bar_count }] : [],
          oldest_bar_date: "2026-01-01",
          latest_bar_date: "2026-02-01",
          freshness_floor_date: "2026-02-01",
          stale_interval_count: 1,
          health: "attention",
          health_label: "待关注",
          interval_health: [
            {
              interval: "15m",
              symbol_count: 1,
              bar_count: minuteCoverage?.bar_count ?? 0,
              oldest_bar_date: "2026-01-01",
              latest_bar_date: "2026-02-01",
              freshness_floor_date: "2026-02-01",
              stale_after_days: 2,
              is_stale: true,
              health: "attention",
              health_label: "待关注",
            },
          ],
        },
        {
          market: "US",
          total_symbols: 1,
          market_universe_symbol_count: 3,
          with_kline_symbol_count: 1,
          without_kline_symbol_count: 2,
          daily_bar_count: dailyCoverage?.bar_count ?? 0,
          minute_bar_counts: [],
          oldest_bar_date: "2025-01-01",
          latest_bar_date: "2026-02-01",
          freshness_floor_date: "2026-02-01",
          stale_interval_count: 1,
          health: "attention",
          health_label: "待关注",
          interval_health: [
            {
              interval: "1d",
              symbol_count: 1,
              bar_count: dailyCoverage?.bar_count ?? 0,
              oldest_bar_date: "2025-01-01",
              latest_bar_date: "2026-02-01",
              freshness_floor_date: "2026-02-01",
              stale_after_days: 7,
              is_stale: true,
              health: "attention",
              health_label: "待关注",
            },
          ],
        },
      ],
    },
    macro_summary: {
      ...macroSummary,
      health_label: macroSummary.status === "ok" ? "健康" : "待关注",
    },
    freshness_policy: {
      interval_stale_thresholds: [
        { interval: "1m", stale_after_days: 1 },
        { interval: "15m", stale_after_days: 2 },
        { interval: "1d", stale_after_days: 7 },
      ],
      default_intraday_stale_after_days: 2,
    },
  };
}

function baseWorkbenchSnapshot(): WorkbenchSnapshot {
  const coverages: Coverage[] = [
    {
      symbol: "1810.HK",
      name: "Xiaomi",
      exchange: "HK",
      interval: "15m",
      bar_count: 1800,
      start_time: "2026-01-01 09:30:00",
      end_time: "2026-02-01 15:45:00",
      last_ingested_at: "2026-06-12 01:00:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      backtest_source_kind: "market_data_series",
    },
    {
      symbol: "SPY",
      name: "SPDR S&P 500 ETF",
      exchange: "US",
      interval: "1d",
      bar_count: 800,
      start_time: "2025-01-01 00:00:00",
      end_time: "2026-02-01 00:00:00",
      last_ingested_at: "2026-06-12 01:00:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      backtest_source_kind: "market_data_series",
    },
  ];
  const reports = [
    {
      id: 7,
      job_id: 3,
      symbol: "1810.HK",
      name: "Xiaomi",
      exchange: "HK",
      asset_type: "equity",
      interval: "15m",
      strategy_kind: "grid",
      report_name: "grid-report",
      dataset_start: "2026-01-01 00:00:00",
      dataset_end: "2026-02-01 00:00:00",
      created_at: "2026-06-12 01:15:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      data_source_kind: "market_data_series",
      data_source_label: "database://market_data_series/yahoo/1810.HK/15m/raw",
      summary_metrics: {
        validation: { NetReturnPct: 8.2, MaxDrawdownPct: 3.8, ClosedTrades: 6 },
        explainability: {
          indicator_specs: ["macd(12,26,9)", "ema20"],
          uses_fx: true,
          uses_rates: true,
          macro_series_used: ["USD_CNY", "US_10Y_YIELD"],
          sample_split: { validation_start: "2026-01-15" },
        },
      },
    },
  ];
  const headerSummary = {
    data: {
      total_symbols: 2,
      active_job_count: 0,
      market_counts: [{ key: "HK", count: 1 }, { key: "US", count: 1 }],
      provider_counts: [{ key: "yahoo", count: 2 }],
      job_status_counts: [] as KeyCount[],
      job_type_counts: [] as KeyCount[],
      data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 2 }],
      latest_completed_at: "2026-06-12 01:00:00+08:00",
      macro_summary: {
        series_count: 6,
        point_count: 2400,
        fx_series_count: 2,
        yield_series_count: 4,
        latest_data_date: "2026-06-12 00:00:00",
        latest_ingested_at: "2026-06-12 18:40:00+08:00",
        missing_count: 0,
        stale_count: 0,
        status: "ok",
        category_counts: [{ key: "yield", count: 4 }, { key: "fx", count: 2 }],
        source_counts: [{ key: "fred", count: 2 }, { key: "yahoo", count: 2 }, { key: "chinamoney", count: 2 }],
      },
    },
    backtests: {
      total_count: 0,
      active_count: 0,
      completed_count: 0,
      failed_count: 0,
      status_counts: [] as KeyCount[],
      type_counts: [] as KeyCount[],
      market_counts: [] as KeyCount[],
      interval_counts: [] as KeyCount[],
      strategy_counts: [] as KeyCount[],
      data_profile_counts: [] as Record<string, unknown>[],
      latest_submitted_at: "",
      latest_completed_at: "",
      latest_failed_at: "",
    },
    reports: {
      total_count: reports.length,
      positive_count: 1,
      market_counts: [{ key: "HK", count: 1 }] as KeyCount[],
      asset_type_counts: [{ key: "equity", count: 1 }] as KeyCount[],
      interval_counts: [{ key: "15m", count: 1 }] as KeyCount[],
      strategy_counts: [{ key: "grid", count: 1 }] as KeyCount[],
      data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 1 }] as Record<string, unknown>[],
      latest_created_at: "2026-06-12 01:15:00+08:00",
    },
    generated_at: "2026-06-12 01:20:00+08:00",
  };
  return {
    stats: {
      instrument_count: 2,
      total_bars: 2600,
      by_interval: [{ interval: "15m", bar_count: 1800 }, { interval: "1d", bar_count: 800 }],
      backtest_instrument_count: 2,
      backtest_total_bars: 2600,
      backtest_by_interval: [{ interval: "15m", bar_count: 1800 }, { interval: "1d", bar_count: 800 }],
      provider_summaries: [],
      recent_ingestion_jobs: [],
      recent_sync_runs: [],
      coverages,
      backtest_coverages: coverages,
      header_summary: headerSummary.data,
      management_overview: buildManagementOverview(coverages, headerSummary.data.macro_summary),
    },
    coverages,
    backtest_coverages: coverages,
    ingestion_jobs: [],
    jobs: [],
    backtest_summary: headerSummary.backtests,
    reports,
    report_summary: headerSummary.reports,
    templates: [
      {
        id: 3,
        template_key: "grid-hk-15m",
        template_name: "港股 15m 网格默认模板",
        strategy_kind: "grid",
        interval: "15m",
        execution_profile: "realistic",
        validation_start: "",
        lookback_days: null,
        validation_ratio: 0.25,
        jobs: 1,
        execution_overrides_json: { commission_bps: 2, slippage_bps: 1, max_position_ratio: 0.5 },
        parameter_space_json: { grid_spacing_pct: [0.01, 0.015], take_profit_pct: [0.03, 0.05] },
        description: "适合港股 15m 的默认研究模板",
        is_active: true,
        is_default: true,
        created_at: "2026-06-01 00:00:00+08:00",
        updated_at: "2026-06-10 00:00:00+08:00",
      },
      {
        id: 8,
        template_key: "dca-us-1d",
        template_name: "美股日线定投默认模板",
        strategy_kind: "dca",
        interval: "1d",
        execution_profile: "realistic",
        validation_start: "2024-01-01",
        lookback_days: 365,
        validation_ratio: null,
        jobs: 1,
        execution_overrides_json: { commission_bps: 1, slippage_bps: 0.5, max_position_ratio: 0.9 },
        parameter_space_json: {
          investment_amount: [5000, 10000],
          frequency: ["weekly"],
          day_rule: ["first_trading_day"],
          max_position_ratio: [0.9],
        },
        description: "适合美股 ETF 日线的定投模板",
        is_active: true,
        is_default: true,
        created_at: "2026-06-01 00:00:00+08:00",
        updated_at: "2026-06-10 00:00:00+08:00",
      },
    ],
    strategy_capabilities: [
      { strategy_kind: "grid", display_name: "网格", supported_intervals: ["1d", "15m", "1m"], default_interval: "15m", interval_mode: "multi" },
      { strategy_kind: "dca", display_name: "定投", supported_intervals: ["1d"], default_interval: "1d", interval_mode: "single" },
    ],
    header_summary: headerSummary,
  };
}

export function mockPlatformStatus() {
  return {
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
      };
}

export function mockReportDetail(snapshot: WorkbenchSnapshot = mockWorkbenchSnapshot()) {
  const summary = snapshot.reports[0] ?? {};
  return {
    ...summary,
    id: 7,
    job_id: 3,
    symbol: "1810.HK",
    name: "Xiaomi",
    exchange: "HK",
    asset_type: "equity",
    interval: "15m",
    strategy_kind: "grid",
    report_name: "grid-report",
    dataset_start: "2026-01-01 00:00:00",
    dataset_end: "2026-02-01 00:00:00",
    validation_start: "2026-01-15 00:00:00",
    validation_end: "2026-02-01 00:00:00",
    created_at: "2026-06-12 01:15:00+08:00",
    market_data_provider: "yahoo",
    market_data_adjustment_kind: "raw",
    data_source_kind: "market_data_series",
    data_source_label: "database://market_data_series/yahoo/1810.HK/15m/raw",
    parameters: {
      total_capital: 100000,
      max_position_ratio: 0.5,
      commission_bps: 2,
      slippage_bps: 1,
      take_profit_pct: 0.05,
      stop_loss_pct: 0.03,
      template_id: 5,
    },
    artifacts: {
      template_snapshot: {
        id: 5,
        template_name: "港股 15m 网格默认模板",
        description: "适合港股 15m 的默认研究模板",
      },
    },
    summary_metrics: {
      validation: {
        NetReturnPct: 8.2,
        MaxDrawdownPct: 3.8,
        ClosedTrades: 6,
        FinalEquity: 108200,
        StrategyVsBuyHold: 1.5,
        BuyHoldReturnPct: 6.7,
        WinRatePct: 66.7,
        SharpeRatio: 1.2,
      },
      explainability: {
        indicator_specs: ["macd(12,26,9)", "ema20"],
        uses_fx: true,
        uses_rates: true,
        macro_series_used: ["USD_CNY", "US_10Y_YIELD"],
        sample_split: { validation_start: "2026-01-15" },
      },
    },
    equity_curve: [
      { curve_time: "2026-01-02 09:45:00", equity: 100000, drawdown_pct: 0, return_pct: 0 },
      { curve_time: "2026-01-15 14:30:00", equity: 104500, drawdown_pct: -1.2, return_pct: 4.5 },
      { curve_time: "2026-02-01 15:45:00", equity: 108200, drawdown_pct: -0.8, return_pct: 8.2 },
    ],
    trades: [
      {
        trade_time: "2026-01-05 10:00:00",
        TradeTime: "2026-01-05 10:00:00",
        side: "buy",
        Side: "buy",
        price: 31.2,
        Price: 31.2,
        quantity: 1000,
        Units: 1000,
        amount: 31200,
        fee: 6.24,
        slippage_cost: 3.12,
        trade_type: "entry",
        note: "",
        pnl: null,
        cumulative_pnl: null,
        cumulative_return_pct: null,
      },
    ],
    events: [
      { EventTime: "2026-01-05 09:45:00", EventType: "grid_sell", Price: 31.2 },
    ],
    windows: [],
    experiment_id: null,
  };
}

export async function registerWorkbenchMocks(
  page: Pick<Page, "route">,
  snapshotFactory: () => WorkbenchSnapshot = () => mockWorkbenchSnapshot(),
) {
  await page.route("**/api/dashboard/snapshot?job_limit=12&report_limit=12", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({
      json: {
        stats: snapshot.stats,
        jobs: snapshot.jobs,
        ingestion_jobs: snapshot.ingestion_jobs,
        reports: snapshot.reports,
        header_summary: snapshot.header_summary,
      },
    });
  });
  await page.route("**/api/workbench/snapshot**", async (route) => {
    await route.fulfill({ json: snapshotFactory() });
  });
  await page.route("**/api/market-data/page-summary", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({
      json: {
        ...snapshot.stats,
        recent_ingestion_jobs:
          snapshot.ingestion_jobs.length > 0 ? snapshot.ingestion_jobs : snapshot.stats.recent_ingestion_jobs,
      },
    });
  });
  await page.route("**/api/market-data/overview", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({
      json: {
        instrument_count: snapshot.stats.instrument_count,
        total_bars: snapshot.stats.total_bars,
        by_interval: snapshot.stats.by_interval,
        backtest_instrument_count: snapshot.stats.backtest_instrument_count,
        backtest_total_bars: snapshot.stats.backtest_total_bars,
        backtest_by_interval: snapshot.stats.backtest_by_interval,
        recent_sync_runs: snapshot.stats.recent_sync_runs,
      },
    });
  });
  await page.route("**/api/market-data/coverages", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.coverages });
  });
  await page.route("**/api/market-data/market-tickers**", async (route) => {
    const snapshot = snapshotFactory();
    const url = new URL(route.request().url());
    const market = (url.searchParams.get("market") || "US").toUpperCase();
    const pageIndex = Math.max(1, Number(url.searchParams.get("page") || "1"));
    const pageSize = Math.max(1, Number(url.searchParams.get("page_size") || "10"));
    const rows = snapshot.coverages
      .filter((item) => item.interval === "1d")
      .filter((item) => (item.exchange || "US").toUpperCase() === market)
      .map((item, index) => ({
        symbol: item.symbol,
        name: item.name,
        exchange: item.exchange,
        market: item.exchange,
        interval: item.interval,
        latest_bar_time: item.end_time,
        open: 100 + index,
        high: 102 + index,
        low: 99 + index,
        close: 101 + index,
        previous_close: 100 + index,
        change_pct: 1,
        latest_volume: 8000000 - index * 100000,
        avg_volume_20d: 12000000 - index * 150000,
        avg_turnover_20d: null,
        sample_size: 20,
        lookback: 20,
        last_ingested_at: item.last_ingested_at,
        intervals: ["1d", "15m", "1m"],
      }));
    const start = (pageIndex - 1) * pageSize;
    await route.fulfill({
      json: {
        items: rows.slice(start, start + pageSize),
        total_count: rows.length,
        page: pageIndex,
        page_size: pageSize,
      },
    });
  });
  await page.route("**/api/market-data/sync-options", async (route) => {
    await route.fulfill({
      json: {
        default_symbol_set: "nasdaq_100",
        default_interval: "all",
        workflow_mode: "pipeline",
        runtime_config: {
          source: { label: "config/strategy-studio.local.yaml", node: "market_data_runtime", is_default: false },
          download_intervals: ["1d"],
          indicators: [
            { key: "ema", display_name: "EMA" },
            { key: "macd", display_name: "MACD" },
          ],
          signals: [
            { key: "ema_cross_20_100", display_name: "EMA20/EMA100 金叉死叉", parameters: {} },
          ],
          include_short_segments: false,
        },
        available_markets: [
          { code: "US", label: "美股", symbol_count: 35, with_kline_symbol_count: 12, without_kline_symbol_count: 23 },
          { code: "HK", label: "港股", symbol_count: 30, with_kline_symbol_count: 8, without_kline_symbol_count: 22 },
          { code: "CN", label: "A股", symbol_count: 20, with_kline_symbol_count: 6, without_kline_symbol_count: 14 },
          { code: "JP", label: "日股", symbol_count: 15, with_kline_symbol_count: 5, without_kline_symbol_count: 10 },
        ],
        available_symbol_sets: [
          { key: "nasdaq_100", label: "nasdaq_100", symbol_count: 101, description: "101 个数据库标的", is_default: true },
          { key: "hstech", label: "hstech", symbol_count: 30, description: "30 个数据库标的", is_default: false },
        ],
      },
    });
  });
  await page.route("**/api/principal/portfolio/snapshot", async (route) => {
    await route.fulfill({
      json: {
        principal_key: "smoke",
        source: "focus_report",
        has_data: true,
        focus_report_id: 7,
        symbol: "1810.HK",
        currency: "HKD",
        total_capital: 200000,
        final_equity: 216400,
        today_pnl: 1200,
        today_pnl_pct: 0.56,
        holding_pnl: 16400,
        holding_pnl_pct: 8.2,
        display_message: "smoke 资金快照",
        generated_at: "2026-06-12 01:20:00+08:00",
      },
    });
  });
  await page.route("**/api/symbol-pools**", async (route) => {
    await route.fulfill({
      json: {
        default_symbol_set: "nasdaq_100",
        items: [
          {
            key: "nasdaq_100",
            label: "纳斯达克 100 指数成分股",
            market_code: "US",
            symbol_count: 101,
            description: "Nasdaq-100 Index 成分证券快照",
            source_date: "2026-06-26",
            is_default: true,
          },
          {
            key: "hstech",
            label: "恒生科技指数成分股",
            market_code: "HK",
            symbol_count: 30,
            description: "Hang Seng TECH Index 成分股快照",
            source_date: "2026-04-30",
            is_default: false,
          },
        ],
      },
    });
  });
  await page.route("**/api/symbol-pools/*", async (route) => {
    const poolKey = decodeURIComponent(new URL(route.request().url()).pathname.split("/").pop() ?? "nasdaq_100");
    await route.fulfill({
      json: {
        key: poolKey,
        pool_key: poolKey,
        label: "纳斯达克 100 指数成分股",
        name: "纳斯达克 100 指数成分股",
        description: "Nasdaq-100 Index 成分证券快照",
        market_code: "US",
        index_provider: "Nasdaq",
        source_name: "Nasdaq-100",
        source_url: "https://www.nasdaq.com/",
        source_date: "2026-06-26",
        symbol_count: 2,
        is_default: poolKey === "nasdaq_100",
        is_active: true,
        is_managed: true,
        created_at: "2026-06-01 00:00:00+00:00",
        updated_at: "2026-06-26 00:00:00+00:00",
        members: [
          { id: 1, symbol: "SPY", source_symbol: "SPY", name: "SPDR S&P 500 ETF", market_code: "US", exchange: "PCX", rank: 1, created_at: "", updated_at: "" },
          { id: 2, symbol: "QQQ", source_symbol: "QQQ", name: "Invesco QQQ", market_code: "US", exchange: "NMS", rank: 2, created_at: "", updated_at: "" },
        ],
      },
    });
  });
  // 按市场同步的 Yahoo screener 缓存：默认四个市场都"已就绪"，避免
  // 前端首屏自动触发 /refresh 阻塞同步提交链路。
  await page.route("**/api/market-data/market-universe/freshness?market=all", async (route) => {
    await route.fulfill({
      json: {
        items: [
          { market_code: "US", count: 1024, refreshed_at: "2026-06-25T10:00:00+00:00", age_days: 0.2, is_stale: false },
          { market_code: "HK", count: 512, refreshed_at: "2026-06-25T10:00:00+00:00", age_days: 0.2, is_stale: false },
          { market_code: "CN", count: 800, refreshed_at: "2026-06-25T10:00:00+00:00", age_days: 0.2, is_stale: false },
          { market_code: "JP", count: 300, refreshed_at: "2026-06-25T10:00:00+00:00", age_days: 0.2, is_stale: false },
        ],
      },
    });
  });
  await page.route("**/api/market-data/market-universe?**", async (route) => {
    await route.fulfill({
      json: {
        market: "US",
        freshness: { market_code: "US", count: 1024, refreshed_at: "2026-06-25T10:00:00+00:00", age_days: 0.2, is_stale: false },
        entries: [],
      },
    });
  });
  await page.route("**/api/market-data/instruments", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({
      json: snapshot.coverages.map((item) => ({
        symbol: item.symbol,
        name: item.name,
        exchange: item.exchange,
        asset_type: "equity",
      })),
    });
  });
  await page.route("**/api/market-data/chart-summary?**", async (route) => {
    const url = new URL(route.request().url());
    const symbol = url.searchParams.get("symbol") || "SPY";
    await route.fulfill({
      json: {
        symbol,
        name: symbol === "1810.HK" ? "Xiaomi" : "SPDR S&P 500 ETF",
        exchange: symbol.endsWith(".HK") ? "HK" : "US",
        asset_type: "equity",
        intervals: ["1d", "15m"],
        latest_bar_time: "2026-02-01 00:00:00",
        latest_close: symbol === "1810.HK" ? 35 : 433.8,
        bar_count: 6,
        report_count: 1,
      },
    });
  });
  await page.route("**/api/macro-data/series", async (route) => {
    await route.fulfill({
      json: [
        { series_key: "USD_CNY", series_code: "USD_CNY", key: "USD_CNY", code: "USD_CNY", name: "美元兑人民币", region: "global", category: "fx", unit: "CNY per USD", source: "yahoo" },
        { series_key: "US_10Y_YIELD", series_code: "US_10Y_YIELD", key: "US_10Y_YIELD", code: "US_10Y_YIELD", name: "美国 10 年期国债收益率", region: "US", category: "yield", unit: "percent", source: "fred" },
      ],
    });
  });
  await page.route("**/api/macro-data/chart-summary", async (route) => {
    await route.fulfill({
      json: {
        series_count: 2,
        point_count: 120,
        latest_data_date: "2026-02-01",
        latest_ingested_at: "2026-06-12 08:00:00+08:00",
      },
    });
  });
  await page.route("**/api/market-data/indicators/batch", async (route) => {
    await route.fulfill({
      json: {
        symbol: "1810.HK",
        interval: "1d",
        provider: "yahoo",
        adjustment_kind: "raw",
        series: [],
      },
    });
  });
  await page.route("**/api/market-data/signals/batch", async (route) => {
    await route.fulfill({
      json: {
        symbol: "1810.HK",
        interval: "1d",
        provider: "yahoo",
        adjustment_kind: "raw",
        series: [],
      },
    });
  });
  await page.route("**/api/macro-data/points/batch", async (route) => {
    await route.fulfill({
      json: {
        series_count: 2,
        series: [
          {
            key: "USD_CNY",
            code: "USD_CNY",
            name: "美元兑人民币",
            points: [
              { data_time: "2026-01-01 00:00:00", value: 7.1 },
              { data_time: "2026-02-01 00:00:00", value: 7.2 },
            ],
          },
        ],
      },
    });
  });
  await page.route("**/api/market-data/bars**", async (route) => {
    const url = new URL(route.request().url());
    await route.fulfill({ json: mockDailyBars(url.searchParams.get("symbol") ?? "SPY") });
  });
  await page.route("**/api/templates?active_only=true", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.templates.filter((item) => item.is_active) });
  });
  await page.route("**/api/templates", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.templates });
  });
  await page.route("**/api/strategies/capabilities", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.strategy_capabilities });
  });
  await page.route("**/api/backtests/summary", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.backtest_summary });
  });
  await page.route("**/api/backtests?limit=100", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.jobs });
  });
  await page.route("**/api/reports/summary", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.report_summary });
  });
  await page.route("**/api/reports/7", async route => {
    await route.fulfill({ json: mockReportDetail(snapshotFactory()) });
  });
  await page.route("**/api/reports/7/note", async (route) => {
    await route.fulfill({ json: { report_id: 7, note: "", updated_at: "" } });
  });
  await page.route("**/api/templates/report-context", async (route) => {
    await route.fulfill({ json: snapshotFactory().reports.map(report => {
      const metrics = report.summary_metrics as Record<string, Record<string, unknown> | null> | undefined;
      return { id: report.id, symbol: report.symbol, interval: report.interval,
        strategy_kind: report.strategy_kind, report_name: report.report_name, created_at: report.created_at,
        validation_net_return_pct: metrics?.validation?.NetReturnPct ?? null };
    }) });
  });
  await page.route("**/api/reports?limit=200", async (route) => {
    const snapshot = snapshotFactory();
    await route.fulfill({ json: snapshot.reports });
  });
  await page.route("**/api/market-data/indicators/catalog", async (route) => {
    await route.fulfill({
      json: [
        { key: "sma", display_name: "SMA", category: "trend", layer: "price_overlay", default_parameters: { window: 20 }, output_fields: ["sma"], warmup_bars: 20, formula_version: "v1", description: "简单移动平均线" },
        { key: "ema", display_name: "EMA", category: "trend", layer: "price_overlay", default_parameters: { span: 20 }, output_fields: ["ema"], warmup_bars: 40, formula_version: "v1", description: "指数移动平均线" },
        { key: "macd", display_name: "MACD", category: "trend", layer: "sub_chart", default_parameters: { fast: 12, slow: 26, signal: 9 }, output_fields: ["dif", "dea", "hist"], warmup_bars: 35, formula_version: "v1", description: "MACD" },
      ],
    });
  });
  await page.route("**/api/market-data/signals/catalog", async (route) => {
    await route.fulfill({
      json: [
        {
          key: "ema_cross_20_100",
          display_name: "EMA 20/100 金叉死叉",
          category: "trend",
          supported_intervals: ["1d", "15m"],
          default_parameters: { fast_span: 20, slow_span: 100 },
          output_series: ["fast", "slow", "signal"],
          event_types: ["golden_cross", "death_cross"],
          description: "用于趋势切换复盘的均线交叉信号。",
          logic_summary: "快线向上穿越慢线看多，向下穿越看空。",
          algorithm_basis: "EMA crossover",
          usage_notes: "适合趋势过滤。",
          risk_notes: "震荡阶段可能频繁反复。",
          reference_notes: "smoke fixture",
        },
      ],
    });
  });
  await page.route("**/api/signals/recent-buys?**", async (route) => {
    await route.fulfill({
      json: {
        days: 20,
        count: 1,
        items: [
          {
            event_id: 1,
            symbol: "SPY",
            name: "SPDR S&P 500 ETF",
            market: "US",
            market_label: "美股",
            interval: "1d",
            signal_key: "ema_cross_20_100",
            signal_label: "EMA 20/100 金叉死叉",
            event_type: "golden_cross",
            event_label: "金叉",
            signal_date: "2026-02-01",
            price: 433.8,
            latest_date: "2026-02-01",
            latest_close: 433.8,
            return_pct: 2.4,
            direction_return_pct: 2.4,
            is_direction_win: true,
            direction: "buy",
            direction_label: "看多",
            report_id: 7,
          },
        ],
        summary: { total_count: 1, positive_count: 1 },
      },
    });
  });
  await page.route("**/api/signals/segments/options", async (route) => {
    await route.fulfill({
      json: {
        signal_options: [
          { key: "merla_trend_sma_6_13", label: "Merla SMA6/SMA13 趋势" },
          { key: "ema_cross_20_100", label: "EMA 20/100 金叉死叉" },
        ],
        market_options: [{ key: "US", label: "美股" }],
        symbol_pool_options: [],
        presets: [],
        event_type_options: [{ key: "golden_cross", label: "金叉" }],
        sector_options: [{ key: "Technology", label: "Technology", count: 1 }],
        market_cap_options: [{ key: "large", label: "大市值" }],
        pe_bucket_options: [{ key: "mid", label: "中估值" }],
        data_version: 1,
      },
    });
  });
  await page.route("**/api/signals/segments/search", async (route) => {
    await route.fulfill({
      json: {
        days: 60,
        count: 1,
        total: 1,
        page: 1,
        page_size: 16,
        pages: 1,
        query_key: "smoke-query",
        data_version: 1,
        summary: {
          segment_count: 1,
          open_count: 1,
          closed_count: 0,
          evaluable_count: 1,
          win_count: 1,
          win_rate_pct: 100,
          avg_direction_return: 0.0309,
          best_direction_return: 0.0309,
          worst_direction_return: 0.0309,
          sum_positive_return: 0.0309,
          sum_negative_return: 0,
          expectancy: 0.0309,
          profit_factor: null,
          avg_holding_days: 22,
          by_signal_key: {},
          by_market: {},
        },
        top_symbols: [],
        window_mode: "recent_days",
        start_year: null,
        end_year: null,
        items: [
          {
            segment_id: 1,
            series_id: 1,
            symbol: "SPY",
            name: "SPDR S&P 500 ETF",
            market: "US",
            market_label: "美股",
            interval: "1d",
            signal_key: "merla_trend_sma_6_13",
            signal_label: "Merla SMA6/SMA13 趋势",
            parameter_hash: "smoke",
            signal_status: 1,
            status_label: "持仓中",
            direction: "buy",
            direction_label: "看多",
            signal: 1,
            start_time: "2026-01-10 00:00:00",
            end_time: "2026-02-01 00:00:00",
            start_price: 420.8,
            end_price: 433.8,
            latest_date: "2026-02-01",
            latest_close: 433.8,
            holding_days: 22,
            direction_return: 0.0309,
            max_gain: 0.042,
            max_time: "2026-01-28 00:00:00",
            max_drawdown: -0.011,
            max_drawdown_time: "2026-01-18 00:00:00",
            calculation_details: {
              price_basis: "AdjClose（分红及拆股复权收盘价）",
              intraday_price_basis: "按 AdjClose / Close 比例复权的 High/Low",
              direction_multiplier: 1,
              interval_return: {
                start_time: "2026-01-10 00:00:00",
                end_time: "2026-02-01 00:00:00",
                start_price: 420.8,
                end_price: 433.8,
                result: 0.0309,
              },
              max_gain: {
                start_time: "2026-01-10 00:00:00",
                extreme_time: "2026-01-28 00:00:00",
                start_price: 420.8,
                extreme_price: 438.47,
                result: 0.042,
              },
              max_drawdown: {
                start_time: "2026-01-10 00:00:00",
                extreme_time: "2026-01-18 00:00:00",
                start_price: 420.8,
                extreme_price: 416.17,
                result: -0.011,
              },
            },
            is_win: true,
            entry_event_type: "golden_cross",
            report_id: 7,
            values: { sma6: 430.2, sma13: 426.1 },
          },
        ],
        signal_options: [
          { key: "merla_trend_sma_6_13", label: "Merla SMA6/SMA13 趋势" },
          { key: "ema_cross_20_100", label: "EMA 20/100 金叉死叉" },
        ],
        market_options: [{ key: "US", label: "美股", count: 1 }],
        symbol_pool_options: [{ key: "nasdaq_100", label: "纳斯达克 100 指数成分股", count: 1 }],
        event_type_options: [{ key: "golden_cross", label: "金叉" }],
        sector_options: [{ key: "Technology", label: "Technology", count: 1 }],
        market_cap_options: [{ key: "large", label: "大市值", count: 1 }],
        pe_bucket_options: [{ key: "mid", label: "中估值", count: 1 }],
        presets: [],
        page_symbol_summaries: {
          SPY: {
            symbol: "SPY",
            name: "SPDR S&P 500 ETF",
            market: "US",
            market_label: "美股",
            segment_count: 1,
            closed_count: 0,
            open_count: 1,
            evaluable_count: 1,
            win_count: 1,
            loss_count: 0,
            win_rate_pct: 100,
            avg_direction_return: 0.0309,
            best_direction_return: 0.0309,
            worst_direction_return: 0.0309,
            sum_positive_return: 0.0309,
            sum_negative_return: 0,
            expectancy: 0.0309,
            profit_factor: null,
            avg_holding_days: 22,
            latest_signal_status: 1,
            latest_direction: "buy",
            latest_direction_label: "看多",
            latest_entry_event_type: "golden_cross",
            latest_segment_start_time: "2026-01-10 00:00:00",
            latest_segment_end_time: "2026-02-01 00:00:00",
            best_segment: null,
            worst_segment: null,
          },
        },
      },
    });
  });
  await page.route("**/api/signals/segments/equity-curve/query", async (route) => {
    await route.fulfill({
      json: {
        days: 60,
        count: 1,
        points: [
          {
            time: "2026-01-10 00:00:00",
            equity_returns: { USD: 0 },
            equity_amounts: { USD: 0 },
            entries_here: [{
              segment_id: 1,
              symbol: "SPY",
              name: "SPDR S&P 500 ETF",
              direction: "buy",
              direction_label: "看多",
              start_time: "2026-01-10 00:00:00",
              start_price: 500,
              holding_days: 22,
              since_ret: 0.0309,
              currency: "USD",
            }],
            exits_here: [],
          },
          {
            time: "2026-02-01 00:00:00",
            equity_returns: { USD: 3.09 },
            equity_amounts: { USD: 309 },
            entries_here: [],
            exits_here: [{
              segment_id: 1,
              symbol: "SPY",
              name: "SPDR S&P 500 ETF",
              direction: "buy",
              direction_label: "看多",
              start_time: "2026-01-10 00:00:00",
              end_time: "2026-02-01 00:00:00",
              start_price: 500,
              end_price: 515.45,
              holding_days: 22,
              since_ret: 0.0309,
              direction_return: 0.0309,
              delta_amount: 309,
              currency: "USD",
            }],
          },
        ],
      },
    });
  });
  await page.route("**/api/signals/segments/trade-records/query", async (route) => {
    await route.fulfill({
      json: {
        days: 60,
        count: 1,
        total: 1,
        page: 1,
        page_size: 10,
        pages: 1,
        items: [
          {
            entry_time: "2026-01-10 00:00:00",
            exit_time: "2026-02-01 00:00:00",
            symbol: "SPY",
            name: "SPDR S&P 500 ETF",
            direction: "buy",
            direction_label: "看多",
            direction_return: 0.0309,
            delta_amount: 309,
            currency: "USD",
          },
        ],
      },
    });
  });
  await page.route("**/api/report-batches?**", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/report-batches/1", async (route) => {
    await route.fulfill({
      json: {
        id: 1,
        experiment_key: "smoke-batch",
        experiment_name: "合约池滚动回测样例",
        experiment_kind: "symbol_pool_signal_backtest",
        symbol_pool_key: "nasdaq_100",
        is_library_visible: true,
        status: "succeeded",
        description: "用于 smoke 性能测试的合约池汇总。",
        tags: ["smoke"],
        config: { signal_key: "ema_cross_20_100", interval: "1d" },
        summary: { run_count: 1, status_counts: { succeeded: 1 }, report_ids: [7] },
        metrics: {
          completed_count: 1,
          average_return_pct: 8.2,
          positive_count: 1,
          best_return_pct: 8.2,
          worst_return_pct: 8.2,
          average_drawdown_pct: 3.8,
        },
        created_at: "2026-06-12 01:00:00+08:00",
        updated_at: "2026-06-12 01:20:00+08:00",
        runs: [
          {
            id: 1,
            run_order: 1,
            run_label: "SPY 1d",
            status: "succeeded",
            symbol: "SPY",
            interval: "1d",
            strategy_kind: "dca",
            backtest_job_id: 3,
            report_id: 7,
            request_payload: { symbol: "SPY", interval: "1d" },
            result_summary: {
              performance: { net_return_pct: 8.2 },
              risk: { max_drawdown_pct: 3.8 },
            },
            error_message: "",
            created_at: "2026-06-12 01:00:00+08:00",
            updated_at: "2026-06-12 01:20:00+08:00",
          },
        ],
      },
    });
  });
  await page.route("**/api/platform/status", async (route) => {
    await route.fulfill({
      json: mockPlatformStatus(),
    });
  });
  await page.route("**/api/principal/favorites", async (route) => {
    await route.fulfill({ json: { principal_key: "smoke", favorite_report_ids: [] } });
  });
  await page.route("**/api/experiments?**", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/market-data/instruments/*/profile", async (route) => {
    const encodedSymbol = route.request().url().split("/api/market-data/instruments/")[1]?.split("/profile")[0] ?? "SPY";
    const symbol = decodeURIComponent(encodedSymbol);
    await route.fulfill({
      json: {
        symbol,
        name: symbol,
        exchange: symbol.endsWith(".HK") ? "HK" : "US",
        asset_type: "equity",
        profile: {
          display_name: symbol,
          short_name: symbol,
          long_name: symbol,
          quote_type: "EQUITY",
          exchange: symbol.endsWith(".HK") ? "HK" : "US",
          full_exchange_name: "",
          currency: symbol.endsWith(".HK") ? "HKD" : "USD",
          country: "",
          sector: "Technology",
          industry: "Software",
          website: "",
          business_summary: "smoke profile",
          fetched_at: "2026-06-12 08:00:00+08:00",
        },
        quote_metrics: null,
        financial_summary: [],
        events: [],
        holders: [],
      },
    });
  });
  await page.route("**/api/market-data/instruments/*/reports?**", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/market-data/symbol-lookup**", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/macro-data/sync-batch", async (route) => {
    const body = route.request().postDataJSON() as { category?: string };
    const category = body.category === "yield" ? "yield" : "fx";
    await route.fulfill({
      json: {
        category,
        series_keys: category === "yield"
          ? ["us_treasury_1y", "us_treasury_10y", "cn_treasury_1y", "cn_treasury_10y"]
          : ["usd_cny", "hkd_cny"],
        status: "succeeded",
        series_count: category === "yield" ? 4 : 2,
        failed_count: 0,
        results: [],
      },
    });
  });
}
