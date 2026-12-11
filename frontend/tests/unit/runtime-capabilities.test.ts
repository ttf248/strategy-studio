import assert from "node:assert/strict";
import test from "node:test";
import {
  evaluateRouteAccess, FULL_CAPABILITIES, getTopbarNavItems,
  type ModuleId, type RuntimeCapabilities,
} from "../../src/lib/runtime-capabilities";
import { buildSearchIndex } from "../../src/lib/search-index";

const routes = [
  "/", "/dashboard", "/signals", "/dca-pools", "/market-data", "/market-data/kline",
  "/backtests", "/experiments", "/reports", "/reports/7", "/reports/batches/7", "/templates", "/platform",
];

function forModules(requested_modules: ModuleId[], enabled_modules: ModuleId[], default_route: string): RuntimeCapabilities {
  return {
    ...FULL_CAPABILITIES, profile: "custom", requested_modules, enabled_modules, default_route,
    navigation: FULL_CAPABILITIES.navigation.filter((item) => enabled_modules.includes(item.module_id)).map((item) => {
      const explicit = requested_modules.includes(item.module_id);
      return { ...item, load_mode: explicit ? "explicit" : "dependency", visible_in_topbar: explicit };
    }),
  };
}

test("route ownership and home redirect follow resolved modules", () => {
  const cases: [RuntimeCapabilities, string[]][] = [
    [FULL_CAPABILITIES, routes],
    [forModules(["dca"], ["dca", "market_data", "symbols"], "/dca-pools"), ["/dca-pools", "/market-data", "/market-data/kline"]],
    [forModules(["signals", "market_data"], ["signals", "market_data", "symbols", "indicators"], "/signals"), ["/signals", "/market-data", "/market-data/kline"]],
    [forModules(["reports"], ["reports", "market_data", "symbols", "strategies"], "/reports"), ["/market-data", "/market-data/kline", "/reports", "/reports/7", "/reports/batches/7", "/templates"]],
    [forModules(["platform_ops"], ["platform_ops"], "/platform"), ["/platform"]],
  ];
  for (const [capabilities, allowed] of cases) {
    for (const route of routes) {
      const decision = evaluateRouteAccess(route, capabilities);
      const isHome = route === "/" || route === "/dashboard";
      assert.equal(decision.status, allowed.includes(route) ? "allow" : isHome ? "redirect" : "disabled", route);
      if (decision.status === "redirect") assert.equal(decision.target, capabilities.default_route);
    }
    assert.equal(evaluateRouteAccess("/market-data-other", capabilities).status, "allow");
  }
});

test("dependencies stay available as deep links and can be shown in navigation", () => {
  const capabilities = forModules(["dca"], ["dca", "market_data", "symbols"], "/dca-pools");
  assert.deepEqual(getTopbarNavItems(capabilities).map((item) => item.key), ["/dca-pools"]);
  assert.deepEqual(getTopbarNavItems({ ...capabilities, nav_show_dependencies: true }).map((item) => item.key), ["/dca-pools", "/market-data"]);
  const decision = evaluateRouteAccess("/backtests", capabilities);
  assert.equal(decision.status, "disabled");
  if (decision.status === "disabled") {
    assert.equal(decision.suggestedCommand, "start.bat --modules dca,backtests");
    assert.equal(decision.fallbackRoute, "/dca-pools");
  }
});

test("local search omits unavailable categories and macro research entries", () => {
  const params = { snapshot: null, templates: [] };
  assert.deepEqual(buildSearchIndex({ ...params, enabledModules: new Set(["platform_ops"]) }), []);
  assert.deepEqual(buildSearchIndex({ ...params, enabledModules: new Set(["market_data", "dca"]) }).map((item) => item.key), ["research:price"]);
  assert.equal(buildSearchIndex({ ...params, enabledModules: new Set(["market_data", "macro_data"]) }).length, 3);
});
