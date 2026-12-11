export const MODULE_NAMES = {
  symbols: "合约池与标的基座",
  market_data: "行情管理与 K 线",
  macro_data: "宏观数据",
  indicators: "技术指标计算",
  signals: "信号计算与预览",
  dca: "智能定投计算",
  strategies: "策略库与模板",
  backtests: "策略回测与实验",
  reports: "策略回报与报告中心",
  dashboard: "工作台驾驶舱",
  platform_ops: "平台运行维护",
} as const;

export type ModuleId = keyof typeof MODULE_NAMES;
export type ModuleLoadMode = "explicit" | "dependency";
export type NavIconKey = "home" | "signals" | "dca" | "market" | "backtests" | "reports" | "templates" | "platform";

export type NavItemDescriptor = {
  module_id: ModuleId;
  key: string;
  label: string;
  icon: NavIconKey;
  order: number;
  load_mode: ModuleLoadMode;
  visible_in_topbar: boolean;
  route_prefixes: string[];
};

export type ModuleRuntimeEntry = {
  enabled: boolean;
  load_mode?: ModuleLoadMode;
  required_by: ModuleId[];
  name: string;
};

export type RuntimeCapabilities = {
  schema_version: number;
  profile: string;
  profile_label: string;
  default_route: string;
  nav_show_dependencies: boolean;
  requested_modules: ModuleId[];
  enabled_modules: ModuleId[];
  disabled_modules: ModuleId[];
  modules: Partial<Record<ModuleId, ModuleRuntimeEntry>>;
  workers: {
    work_pool_queues: Array<"market_data" | "backtest">;
    dca_pool_worker: boolean;
  };
  navigation: NavItemDescriptor[];
  allowed_route_prefixes: string[];
};

const nav = (module_id: ModuleId, key: string, label: string, icon: NavIconKey, order: number, ...aliases: string[]): NavItemDescriptor => ({
  module_id, key, label, icon, order, load_mode: "explicit", visible_in_topbar: true,
  route_prefixes: [key, ...aliases],
});

const FULL_NAVIGATION = [
  nav("dashboard", "/", "工作台", "home", 10, "/dashboard"),
  nav("signals", "/signals", "信号预览", "signals", 20),
  nav("dca", "/dca-pools", "股票池定投", "dca", 30),
  nav("market_data", "/market-data", "行情数据", "market", 40),
  nav("backtests", "/backtests", "策略回测", "backtests", 50, "/experiments"),
  nav("reports", "/reports", "策略回报", "reports", 60),
  nav("strategies", "/templates", "策略模板", "templates", 70),
  nav("platform_ops", "/platform", "运行维护", "platform", 80),
];

const moduleIds = Object.keys(MODULE_NAMES) as ModuleId[];

export const FULL_CAPABILITIES: RuntimeCapabilities = {
  schema_version: 1,
  profile: "full",
  profile_label: "完整工作台",
  default_route: "/",
  nav_show_dependencies: false,
  requested_modules: moduleIds,
  enabled_modules: moduleIds,
  disabled_modules: [],
  modules: Object.fromEntries(
    moduleIds.map((moduleId) => [moduleId, { enabled: true, load_mode: "explicit", required_by: [], name: MODULE_NAMES[moduleId] }]),
  ),
  workers: { work_pool_queues: ["market_data", "backtest"], dca_pool_worker: true },
  navigation: FULL_NAVIGATION,
  allowed_route_prefixes: [...FULL_NAVIGATION.flatMap((item) => item.route_prefixes), "/market-data/kline", "/share"],
};

export type RouteGuardDecision =
  | { status: "allow"; matchedModule: ModuleId | null }
  | { status: "redirect"; target: string; reason: "home_disabled" }
  | { status: "disabled"; requiredModule: ModuleId; requiredModuleName: string; suggestedCommand: string; fallbackRoute: string };

export function matchesRoute(pathname: string, prefix: string): boolean {
  return pathname === prefix || (prefix !== "/" && pathname.startsWith(prefix + "/"));
}

export function evaluateRouteAccess(pathname: string, capabilities: RuntimeCapabilities): RouteGuardDecision {
  const owner = FULL_NAVIGATION.find((item) => item.route_prefixes.some((prefix) => matchesRoute(pathname, prefix)));
  const moduleId = owner?.module_id ?? (matchesRoute(pathname, "/share") ? "reports" : null);
  if (!moduleId || capabilities.enabled_modules.includes(moduleId)) {
    return { status: "allow", matchedModule: moduleId };
  }
  if (moduleId === "dashboard" && capabilities.default_route !== "/") {
    return { status: "redirect", target: capabilities.default_route, reason: "home_disabled" };
  }
  return {
    status: "disabled",
    requiredModule: moduleId,
    requiredModuleName: owner?.label ?? MODULE_NAMES[moduleId],
    suggestedCommand: `start.bat --modules ${[...new Set([...capabilities.requested_modules, moduleId])].join(",")}`,
    fallbackRoute: capabilities.default_route,
  };
}

export function getTopbarNavItems(capabilities: RuntimeCapabilities): NavItemDescriptor[] {
  return capabilities.navigation
    .filter((item) => item.load_mode === "explicit" || capabilities.nav_show_dependencies)
    .sort((a, b) => a.order - b.order);
}

export function isRuntimeCapabilities(value: unknown): value is RuntimeCapabilities {
  if (!value || typeof value !== "object") return false;
  const entry = value as Partial<RuntimeCapabilities>;
  return entry.schema_version === 1 && typeof entry.profile === "string" &&
    typeof entry.default_route === "string" && /^\/(?!\/)[\w/-]*$/.test(entry.default_route) &&
    Array.isArray(entry.enabled_modules) && Array.isArray(entry.requested_modules) &&
    Array.isArray(entry.disabled_modules) && Array.isArray(entry.navigation) &&
    Array.isArray(entry.allowed_route_prefixes) && !!entry.modules && !!entry.workers;
}
