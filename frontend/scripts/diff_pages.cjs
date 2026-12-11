// 生成设计稿 ui/*.png 与当前页面截图的并列对比图。
// 输出 log/diff-2026-06-14/<page>.png，左设计稿、右当前实现，统一宽度。
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

// 项目根目录由脚本相对位置推导，避免依赖运行时 CWD。
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const DESIGN_DIR = path.join(REPO_ROOT, "ui");
const OUT_DIR = path.join(REPO_ROOT, "log", "diff-2026-06-14");

const PAGES = [
  { key: "首页", route: "/", design: "首页.png" },
  { key: "行情研究", route: "/market-data", design: "行情研究.png" },
  { key: "回测实验", route: "/backtests", design: "回测实验.png" },
  { key: "报告中心", route: "/reports", design: "报告中心.png" },
  { key: "报告详情", route: "/reports/6", design: "报告详情.png" },
  { key: "策略模板", route: "/templates", design: "策略模板.png" },
  { key: "运行维护", route: "/platform", design: "运行维护.png" },
];

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1672, height: 941 }, deviceScaleFactor: 1 });

  const summary = [];

  for (const { key, route, design } of PAGES) {
    const page = await ctx.newPage();
    const url = `http://127.0.0.1:3000${route}`;
    try {
      await page.goto(url, { waitUntil: "networkidle", timeout: 30_000 });
      await page.waitForTimeout(10000);
      // 设计稿固定 941 高，这里只截视口大小，保证两图同高比对。
      const liveBuffer = await page.screenshot({ clip: { x: 0, y: 0, width: 1672, height: 941 } });
      const livePath = path.join(OUT_DIR, `${key}_current.png`);
      fs.writeFileSync(livePath, liveBuffer);

      const designPath = path.join(DESIGN_DIR, design);
      const designExists = fs.existsSync(designPath);
      summary.push({ key, route, livePath, designPath, designExists });
      console.log(`done ${key}`);
    } catch (e) {
      console.error("fail", key, e.message);
    }
    await page.close();
  }
  await browser.close();

  // 用 PIL 拼接的活交给 python 处理，这里只输出索引让外部脚本读取。
  const indexPath = path.join(OUT_DIR, "_index.json");
  fs.writeFileSync(indexPath, JSON.stringify(summary, null, 2));
  console.log("index:", indexPath);
}

main().catch((err) => { console.error(err); process.exit(1); });
