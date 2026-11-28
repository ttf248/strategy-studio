const fs = require("node:fs");
const path = require("node:path");

// next build 的 postbuild：让 standalone 包独立包含静态资源和运行入口。
const frontend = path.resolve(__dirname, "..");
const standalone = path.join(frontend, ".next", "standalone");
const buildId = fs.readFileSync(path.join(frontend, ".next", "BUILD_ID"), "utf8").trim();
if (!fs.existsSync(path.join(standalone, "server.js"))) {
  throw new Error("Missing standalone/server.js; check next.config.ts output setting.");
}
function copyArtifact(source, relativeTarget) {
  const target = path.resolve(standalone, relativeTarget);
  if (!target.startsWith(standalone + path.sep)) throw new Error("Artifact target is outside standalone");
  // 仅替换已核对的产物子目录，删除上次构建遗留的静态文件。
  fs.rmSync(target, { recursive: true, force: true });
  if (fs.existsSync(source)) fs.cpSync(source, target, { recursive: true });
}
copyArtifact(path.join(frontend, ".next", "static"), path.join(".next", "static"));
copyArtifact(path.join(frontend, "public"), "public");
fs.copyFileSync(path.join(__dirname, "release-server.cjs"), path.join(standalone, "release-server.cjs"));
fs.writeFileSync(path.join(standalone, "strategy-studio-build.json"), JSON.stringify({ buildId, builtAt: new Date().toISOString() }, null, 2));
console.log(`Production standalone ready: ${standalone} (${buildId})`);
