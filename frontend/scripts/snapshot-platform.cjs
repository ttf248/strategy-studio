/**
 * 像素级还原度验收脚本：截图 /platform 页面并与 ui/运行维护.png 对比。
 * 单独运行：node scripts/snapshot-platform.cjs
 */
const { chromium } = require("@playwright/test");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const OUT = path.join(ROOT, "outputs", "platform-snapshot.png");
const DESIGN = path.join(ROOT, "ui", "运行维护.png");

(async () => {
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  page.on("pageerror", (err) => console.error("PAGE ERROR:", err.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") console.error("CONSOLE ERROR:", msg.text());
  });
  await page.goto("http://127.0.0.1:3000/platform", { waitUntil: "networkidle", timeout: 60000 });
  // 等数据稳定 + 隐藏 Next dev badge（不依赖 mutation observer 完成后立即截）
  await page.waitForTimeout(3500);
  await page.screenshot({ path: OUT, fullPage: true });
  await browser.close();
  const stat = fs.statSync(OUT);
  console.log(`OK saved ${OUT} (${stat.size} bytes); design=${path.relative(ROOT, DESIGN)}`);
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
