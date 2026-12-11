const fs = require("fs");
const path = require("path");
const { spawnSync } = require("child_process");

const frontendRoot = path.resolve(__dirname, "..");
const standaloneDir = path.join(frontendRoot, ".next", "standalone");
const staticDir = path.join(frontendRoot, ".next", "static");
const localNoProxyHosts = ["127.0.0.1", "localhost", "::1"];

function resolveFrontendPort() {
  const candidate = Number(process.env.PLAYWRIGHT_FRONTEND_PORT || "3000");
  if (!Number.isInteger(candidate) || candidate <= 0 || candidate > 65535) {
    throw new Error(`PLAYWRIGHT_FRONTEND_PORT 非法：${process.env.PLAYWRIGHT_FRONTEND_PORT || "3000"}`);
  }
  return candidate;
}

const frontendPort = resolveFrontendPort();

function mergeNoProxy(value) {
  const entries = new Set(
    String(value || "")
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean),
  );
  for (const host of localNoProxyHosts) entries.add(host);
  return Array.from(entries).join(",");
}

function smokeEnv(extra = {}) {
  const noProxy = mergeNoProxy(process.env.NO_PROXY || process.env.no_proxy);
  return {
    ...process.env,
    NO_PROXY: noProxy,
    no_proxy: noProxy,
    ...extra,
  };
}

function run(command, args, options = {}) {
  console.log(`[smoke] 执行: ${command} ${args.join(" ")}`);
  const baseOptions = {
    cwd: frontendRoot,
    stdio: "inherit",
    env: smokeEnv(),
    ...options,
  };
  const result = process.platform === "win32"
    ? spawnSync("cmd.exe", ["/d", "/s", "/c", `${command} ${args.join(" ")}`], baseOptions)
    : spawnSync(command, args, baseOptions);
  if (result.error) {
    console.error(`[smoke] 命令启动失败: ${result.error.message}`);
    process.exit(1);
  }
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }
}

function trimQuotes(value) {
  return value.replace(/^"+|"+$/g, "");
}

function normalizeForMatch(value) {
  return value.replace(/\//g, "\\").toLowerCase();
}

function collectWindowsNodeProcesses() {
  const command = [
    "$ErrorActionPreference='Stop';",
    "Get-CimInstance Win32_Process",
    "| Where-Object { $_.Name -eq 'node.exe' }",
    "| Select-Object ProcessId, CommandLine",
    "| ConvertTo-Json -Compress",
  ].join(" ");
  const result = spawnSync(
    "powershell.exe",
    ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
    { encoding: "utf8" },
  );
  if (result.status !== 0) {
    throw new Error(result.stderr?.trim() || "读取 Windows 进程列表失败");
  }
  const output = result.stdout.trim();
  if (!output) return [];
  const parsed = JSON.parse(output);
  return Array.isArray(parsed) ? parsed : [parsed];
}

function collectPosixNodeProcesses() {
  const result = spawnSync("ps", ["-ax", "-o", "pid=,command="], { encoding: "utf8" });
  if (result.status !== 0) {
    throw new Error(result.stderr?.trim() || "读取进程列表失败");
  }
  return result.stdout
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const match = line.match(/^(\d+)\s+(.*)$/);
      if (!match) return null;
      return { ProcessId: Number(match[1]), CommandLine: match[2] };
    })
    .filter((item) => item && item.CommandLine.includes("node"));
}

function collectWindowsListeningPids(port) {
  const command = [
    "$ErrorActionPreference='Stop';",
    `$connections = Get-NetTCPConnection -State Listen -LocalPort ${port} -ErrorAction SilentlyContinue;`,
    "if (-not $connections) { Write-Output '[]'; exit 0 }",
    "$connections | Select-Object OwningProcess",
    "| ConvertTo-Json -Compress",
  ].join(" ");
  const result = spawnSync(
    "powershell.exe",
    ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
    { encoding: "utf8" },
  );
  if (result.status !== 0) {
    throw new Error(result.stderr?.trim() || "读取监听端口失败");
  }
  const output = result.stdout.trim();
  if (!output) return [];
  const parsed = JSON.parse(output);
  const rows = Array.isArray(parsed) ? parsed : [parsed];
  return rows
    .map((item) => Number(item.OwningProcess))
    .filter((pid) => Number.isFinite(pid));
}

function collectPosixListeningPids(port) {
  const result = spawnSync("lsof", ["-ti", `tcp:${port}`], { encoding: "utf8" });
  if (result.status !== 0 && result.status !== 1) {
    throw new Error(result.stderr?.trim() || "读取监听端口失败");
  }
  return result.stdout
    .split(/\r?\n/)
    .map((line) => Number(line.trim()))
    .filter((pid) => Number.isFinite(pid));
}

function findProjectNodePids() {
  const normalizedRoot = normalizeForMatch(frontendRoot);
  const processRows = process.platform === "win32"
    ? collectWindowsNodeProcesses()
    : collectPosixNodeProcesses();
  const listeningPids = new Set(
    process.platform === "win32"
      ? collectWindowsListeningPids(frontendPort)
      : collectPosixListeningPids(frontendPort),
  );
  return processRows
    .map((item) => ({
      pid: Number(item.ProcessId),
      commandLine: String(item.CommandLine || ""),
    }))
    .filter((item) => {
      if (!Number.isFinite(item.pid)) return false;
      if (item.pid === process.pid || item.pid === process.ppid) return false;
      const normalizedCommand = normalizeForMatch(trimQuotes(item.commandLine));
      return (
        listeningPids.has(item.pid) ||
        normalizedCommand.includes(normalizedRoot) ||
        normalizedCommand.includes("scripts\\start-playwright-server.cjs") ||
        normalizedCommand.includes("scripts/start-playwright-server.cjs") ||
        normalizedCommand.includes(".next\\standalone\\server.js") ||
        normalizedCommand.includes(".next/standalone/server.js")
      );
    });
}

function killProjectNodeProcesses() {
  const matched = findProjectNodePids();
  if (matched.length === 0) {
    console.log("[smoke] 未发现需要清理的前端残留进程");
    return;
  }
  const pidList = Array.from(new Set(matched.map((item) => item.pid))).sort((left, right) => left - right);
  console.log(`[smoke] 清理前端残留进程: ${pidList.join(", ")}`);
  if (process.platform === "win32") {
    const result = spawnSync("taskkill", ["/F", "/T", ...pidList.flatMap((pid) => ["/PID", String(pid)])], {
      stdio: "inherit",
    });
    if (result.status !== 0) {
      throw new Error("清理前端残留进程失败");
    }
    return;
  }
  const result = spawnSync("kill", ["-9", ...pidList.map(String)], { stdio: "inherit" });
  if (result.status !== 0) {
    throw new Error("清理前端残留进程失败");
  }
}

function cleanupStandaloneArtifacts() {
  // build 前优先清理旧 standalone / static，避免上一轮测试中断后留下半成品目录。
  for (const target of [standaloneDir, staticDir]) {
    if (!fs.existsSync(target)) continue;
    console.log(`[smoke] 清理目录: ${target}`);
    fs.rmSync(target, { recursive: true, force: true });
  }
}

function main() {
  console.log(`[smoke] 目标前端端口: ${frontendPort}`);
  killProjectNodeProcesses();
  cleanupStandaloneArtifacts();
  const npmExecutable = process.platform === "win32" ? "npm.cmd" : "npm";
  const playwrightExecutable = process.platform === "win32" ? "npx.cmd" : "npx";
  run(npmExecutable, ["run", "build"]);
  run(playwrightExecutable, ["playwright", "test"]);
}

main();
