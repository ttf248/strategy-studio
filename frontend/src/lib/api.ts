const API_BASE_PATH = "";
const DEFAULT_TIMEOUT_MS = 60_000;

export class ApiError extends Error {
  readonly moduleId?: string;
  readonly moduleName?: string;
  readonly enableHint?: string;
  readonly status: number | null;
  readonly path: string;
  readonly detail: unknown;
  readonly code: "HTTP_ERROR" | "MODULE_DISABLED" | "NETWORK_ERROR" | "TIMEOUT" | "ABORTED";

  constructor(params: {
    message: string;
    path: string;
    code: ApiError["code"];
    status?: number | null;
    detail?: unknown;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status ?? null;
    this.path = params.path;
    this.detail = params.detail;
    this.code = params.code;
    if (params.code === "MODULE_DISABLED" && params.detail && typeof params.detail === "object") {
      const detail = params.detail as Record<string, unknown>;
      this.moduleId = typeof detail.module_id === "string" ? detail.module_id : undefined;
      this.moduleName = typeof detail.module_name === "string" ? detail.module_name : undefined;
      this.enableHint = typeof detail.enable_hint === "string" ? detail.enable_hint : undefined;
    }
  }
}

export type ApiRequestInit = RequestInit & {
  timeoutMs?: number;
  retries?: number;
};

export type ApiRequestMetric = {
  path: string;
  method: string;
  status: number | null;
  ok: boolean;
  durationMs: number;
  startedAt: number;
};

type ApiRequestStats = {
  requests: ApiRequestMetric[];
  totalCount: number;
  slowCount: number;
  byPath: Record<string, { count: number; slowCount: number; maxDurationMs: number }>;
};

declare global {
  interface Window {
    __STRATEGY_STUDIO_API_STATS__?: ApiRequestStats;
    __STRATEGY_STUDIO_RESET_API_STATS__?: () => void;
  }
}

const API_STATS_SLOW_THRESHOLD_MS = 500;
const API_STATS_MAX_RECORDS = 300;

function isBrowserRuntime(): boolean {
  return typeof window !== "undefined";
}

function createEmptyApiStats(): ApiRequestStats {
  return {
    requests: [],
    totalCount: 0,
    slowCount: 0,
    byPath: {},
  };
}

function ensureApiStats(): ApiRequestStats | null {
  if (!isBrowserRuntime()) return null;
  if (!window.__STRATEGY_STUDIO_API_STATS__) {
    window.__STRATEGY_STUDIO_API_STATS__ = createEmptyApiStats();
  }
  if (!window.__STRATEGY_STUDIO_RESET_API_STATS__) {
    window.__STRATEGY_STUDIO_RESET_API_STATS__ = () => {
      window.__STRATEGY_STUDIO_API_STATS__ = createEmptyApiStats();
    };
  }
  return window.__STRATEGY_STUDIO_API_STATS__;
}

function normalizeStatsPath(path: string): string {
  const [pathname] = path.split("?");
  return pathname || path;
}

function recordApiRequest(metric: ApiRequestMetric): void {
  const stats = ensureApiStats();
  if (!stats) return;
  stats.requests.push(metric);
  if (stats.requests.length > API_STATS_MAX_RECORDS) {
    stats.requests.splice(0, stats.requests.length - API_STATS_MAX_RECORDS);
  }
  stats.totalCount += 1;
  const isSlow = metric.durationMs >= API_STATS_SLOW_THRESHOLD_MS;
  if (isSlow) stats.slowCount += 1;
  const pathKey = normalizeStatsPath(metric.path);
  const pathStats = stats.byPath[pathKey] ?? { count: 0, slowCount: 0, maxDurationMs: 0 };
  pathStats.count += 1;
  pathStats.slowCount += isSlow ? 1 : 0;
  pathStats.maxDurationMs = Math.max(pathStats.maxDurationMs, metric.durationMs);
  stats.byPath[pathKey] = pathStats;
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function isApiAbortError(error: unknown): boolean {
  return isApiError(error) && error.code === "ABORTED";
}

export function buildApiPath(path: string, parameters: Record<string, string | number | null | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(parameters)) {
    if (value !== null && value !== undefined) query.set(key, String(value));
  }
  return query.size ? `${path}?${query.toString()}` : path;
}

type ApiFetchSafeResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: ApiError };

function resolveApiUrl(path: string): string {
  if (!path.startsWith("/")) {
    throw new Error(`API 路径必须以 "/" 开头，收到：${path}`);
  }
  return `${API_BASE_PATH}${path}`;
}

function shouldAttachJsonContentType(body: BodyInit | null | undefined): boolean {
  if (!body) {
    return false;
  }
  return !(body instanceof FormData) && !(body instanceof URLSearchParams);
}

function mergeRequestHeaders(init: RequestInit): Headers {
  const headers = new Headers(init.headers ?? undefined);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (shouldAttachJsonContentType(init.body) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return headers;
}

// FastAPI 校验失败 (HTTP 422) 时 detail 形如
// [{type, loc:[...], msg, input}]，需要把字段路径和说明拼成可读文本。
function formatValidationIssues(detail: unknown): string | null {
  if (!Array.isArray(detail) || detail.length === 0) return null;
  const issues = detail
    .map((item) => {
      if (!item || typeof item !== "object") return null;
      const record = item as { loc?: unknown; msg?: unknown };
      const loc = Array.isArray(record.loc)
        ? record.loc
            .filter((part) => part !== "body" && part !== "query" && part !== "path")
            .map((part) => String(part))
            .join(".")
        : "";
      const msg = typeof record.msg === "string" ? record.msg.trim() : "";
      if (!msg) return null;
      return loc ? `${loc}: ${msg}` : msg;
    })
    .filter((line): line is string => Boolean(line));
  if (issues.length === 0) return null;
  return `请求参数不合法：${issues.join("；")}`;
}

function buildApiErrorMessage(status: number, detail: unknown): string {
  // FastAPI 校验错误：detail 是数组
  const validationMessage = formatValidationIssues(detail);
  if (validationMessage) return validationMessage;

  // 单字符串 detail
  if (typeof detail === "string" && detail.trim()) {
    return detail;
  }
  // 嵌套 detail 字段（FastAPI HTTPException 风格）
  if (detail && typeof detail === "object" && "detail" in detail) {
    const nestedDetail = (detail as { detail?: unknown }).detail;
    if (typeof nestedDetail === "string" && nestedDetail.trim()) {
      return nestedDetail;
    }
    const nestedValidation = formatValidationIssues(nestedDetail);
    if (nestedValidation) return nestedValidation;
  }
  if (status === 404) {
    return "请求的资源不存在。";
  }
  if (status === 401 || status === 403) {
    return "当前没有访问权限，请检查登录状态或联系管理员。";
  }
  if (status === 429) {
    return "请求过于频繁，请稍后再试。";
  }
  if (status >= 500) {
    return "后端服务暂时不可用，请稍后重试。";
  }
  return `请求失败（${status}）`;
}

async function parseErrorDetail(response: Response): Promise<unknown> {
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      return await response.json();
    } catch {
      return null;
    }
  }
  try {
    const text = await response.text();
    return text || null;
  } catch {
    return null;
  }
}

function createHttpApiError(status: number, path: string, detail: unknown): ApiError {
  const disabled = status === 503 && !!detail && typeof detail === "object" &&
    (detail as Record<string, unknown>).code === "MODULE_DISABLED";
  if (disabled && isBrowserRuntime()) {
    window.dispatchEvent(new Event("strategy-studio:module-disabled"));
  }
  return new ApiError({
    message: buildApiErrorMessage(status, detail),
    path, status, detail,
    code: disabled ? "MODULE_DISABLED" : "HTTP_ERROR",
  });
}

function createNetworkApiError(path: string, error: unknown): ApiError {
  if (error instanceof DOMException && error.name === "AbortError") {
    return new ApiError({
      message: "请求已取消。",
      path,
      code: "ABORTED",
      detail: error,
    });
  }
  return new ApiError({
    message: "无法连接后端服务，请确认本机 API 已启动。",
    path,
    code: "NETWORK_ERROR",
    detail: error,
  });
}

function createTimeoutApiError(path: string): ApiError {
  return new ApiError({
    message: "请求超时，请确认本机 API 服务状态或稍后重试。",
    path,
    code: "TIMEOUT",
  });
}

async function runApiRequest<T>(url: string, init: ApiRequestInit, consume: (response: Response, signal: AbortSignal) => Promise<T>): Promise<T> {
  const controller = new AbortController();
  const timeoutMs = init.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  let timedOut = false;
  const timeout = globalThis.setTimeout(() => {
    if (controller.signal.aborted) return;
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const headers = mergeRequestHeaders(init);
  const upstreamSignal = init.signal;

  const abortFromUpstream = () => controller.abort(upstreamSignal?.reason);
  if (upstreamSignal) {
    if (upstreamSignal.aborted) {
      controller.abort(upstreamSignal.reason);
    } else {
      upstreamSignal.addEventListener("abort", abortFromUpstream, { once: true });
    }
  }

  try {
    controller.signal.throwIfAborted();
    const response = await fetch(url, {
      ...init,
      headers,
      cache: init.cache ?? "no-store",
      signal: controller.signal,
    });
    const result = await consume(response, controller.signal);
    controller.signal.throwIfAborted();
    return result;
  } catch (error) {
    if (controller.signal.aborted) {
      if (timedOut) throw createTimeoutApiError(url);
      throw new ApiError({ message: "请求已取消。", path: url, code: "ABORTED", detail: controller.signal.reason });
    }
    if (isApiError(error)) throw error;
    throw createNetworkApiError(url, error);
  } finally {
    globalThis.clearTimeout(timeout);
    if (upstreamSignal) {
      upstreamSignal.removeEventListener("abort", abortFromUpstream);
    }
  }
}

export async function apiStream<T>(path: string, init: ApiRequestInit, onEvent: (event: T) => void): Promise<void> {
  const { readJsonLines } = await import("./json-stream");
  await runApiRequest(resolveApiUrl(path), { ...init, cache: "no-store", timeoutMs: init.timeoutMs ?? 180000 }, async (response, signal) => {
    if (!response.ok) {
      const detail = await parseErrorDetail(response);
      throw createHttpApiError(response.status, path, detail);
    }
    if (!response.body) throw new Error("服务器未返回计算进度流。");
    await readJsonLines(response.body, onEvent, signal);
  });
}

export async function apiFetch<T>(path: string, init: ApiRequestInit = {}): Promise<T> {
  const url = resolveApiUrl(path);
  const method = (init.method ?? "GET").toUpperCase();
  // 默认不自动重试：冷启动 / 首屏加载时双倍重试会把最坏延迟从 1×timeoutMs 推到 2×timeoutMs。
  // 行为变更：调用方显式传 retries 时仍按原行为生效；只在缺省时不再隐式重试 GET。
  const retries = init.retries ?? 0;

  let lastError: ApiError | null = null;
  for (let attempt = 0; attempt <= retries; attempt += 1) {
    const startedAt = typeof performance !== "undefined" ? performance.now() : Date.now();
    let status: number | null = null;
    try {
      const data = await runApiRequest(url, init, async (response) => {
        status = response.status;
        if (!response.ok) {
          const detail = await parseErrorDetail(response);
          throw createHttpApiError(response.status, path, detail);
        }
        return (await response.json()) as T;
      });
      const durationMs = Math.round((typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt);
      recordApiRequest({
        path,
        method,
        status,
        ok: true,
        durationMs,
        startedAt: Date.now() - durationMs,
      });
      return data;
    } catch (error) {
      const normalizedError = isApiError(error)
        ? error
        : new ApiError({
            message: "请求失败，请稍后重试。",
            path,
            code: "NETWORK_ERROR",
            detail: error,
          });
      const durationMs = Math.round((typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAt);
      recordApiRequest({ path, method, status: normalizedError.status ?? status, ok: false, durationMs, startedAt: Date.now() - durationMs });
      lastError = normalizedError;
      const shouldRetry =
        attempt < retries &&
        !init.signal?.aborted &&
        method === "GET" &&
        (normalizedError.code === "NETWORK_ERROR" || normalizedError.code === "TIMEOUT" || normalizedError.status === 502 || normalizedError.status === 503 || normalizedError.status === 504);
      if (!shouldRetry) {
        throw normalizedError;
      }
    }
  }

  throw lastError ?? new ApiError({
    message: "请求失败，请稍后重试。",
    path,
    code: "NETWORK_ERROR",
  });
}

export async function apiFetchSafe<T>(path: string, init?: ApiRequestInit): Promise<ApiFetchSafeResult<T>> {
  try {
    const data = await apiFetch<T>(path, init);
    return { ok: true, data };
  } catch (error) {
    const normalizedError = isApiError(error)
      ? error
      : new ApiError({
          message: "请求失败，请稍后重试。",
          path,
          code: "NETWORK_ERROR",
          detail: error,
        });
    return { ok: false, error: normalizedError };
  }
}

// 实验批次（POST /api/experiments）的载荷与返回类型：
// 与后端 strategy_studio/web/schemas.py 中的 StrategyExperimentCreateModel
// / StrategyExperimentRunRequestModel 一一对应（runs 继承 BacktestRequestModel
// 的全部字段，并可选 run_label）。
export type StrategyExperimentRunPayload = {
  symbol: string;
  interval: string;
  strategy_kind: string;
  run_label?: string;
  template_id?: number;
  start_date?: string;
  end_date?: string;
  initial_capital?: number;
  parameter_space?: Record<string, unknown>;
  benchmark?: string;
  force_exit_loss_pct?: number;
  jobs?: number;
};

export type StrategyExperimentCreatePayload = {
  experiment_name: string;
  description?: string;
  requested_by?: string;
  tags?: string[];
  config?: Record<string, unknown>;
  runs: StrategyExperimentRunPayload[];
};

export type StrategyExperimentCreateResult = {
  id: number;
};

