const fs = require("fs");
const path = require("path");

const projectRoot = path.resolve(__dirname, "..");
const standaloneRoot = path.join(projectRoot, ".next", "standalone");
const standaloneServer = path.join(standaloneRoot, "server.js");
const buildStaticDir = path.join(projectRoot, ".next", "static");
const standaloneStaticDir = path.join(standaloneRoot, ".next", "static");
const publicDir = path.join(projectRoot, "public");
const standalonePublicDir = path.join(standaloneRoot, "public");

function copyDirIfExists(from, to) {
  if (!fs.existsSync(from)) return;
  fs.mkdirSync(path.dirname(to), { recursive: true });
  fs.cpSync(from, to, { recursive: true, force: true });
}

if (!fs.existsSync(standaloneServer)) {
  console.error("缺少 .next/standalone/server.js，请先执行前端构建。");
  process.exit(1);
}

// Playwright 直接启动 standalone 时，需要把浏览器静态资源同步到 standalone 目录。
copyDirIfExists(buildStaticDir, standaloneStaticDir);
copyDirIfExists(publicDir, standalonePublicDir);

process.chdir(standaloneRoot);
require(standaloneServer);
