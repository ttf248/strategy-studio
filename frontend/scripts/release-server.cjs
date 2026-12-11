const { readFileSync } = require("node:fs");
const { join } = require("node:path");

// 由生产启动器从同一份 YAML 生成；缺失时不能悄悄连接默认后端。
const runtime = JSON.parse(readFileSync(join(__dirname, "strategy-studio-frontend-runtime.json"), "utf8"));
if (typeof runtime.frontendHost !== "string" || !runtime.frontendHost ||
    !Number.isInteger(runtime.frontendPort) || runtime.frontendPort < 1 || runtime.frontendPort > 65535 ||
    (runtime.schemaVersion !== undefined &&
      (runtime.schemaVersion !== 2 || runtime.capabilities?.schema_version !== 1)) ||
    typeof runtime.apiOrigin !== "string" || !/^https?:\/\//.test(runtime.apiOrigin)) {
  throw new Error("Invalid frontend runtime config; start through start-prod.bat.");
}
process.env.HOSTNAME = runtime.frontendHost;
process.env.PORT = String(runtime.frontendPort);
require("./server.js");
