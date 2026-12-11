// 一次性脚本：访问 /platform，截图与设计稿对比
const { chromium } = require("playwright");
const path = require("path");
const fs = require("fs");

const url = process.env.PLATFORM_URL || "http://127.0.0.1:3000/platform";
const outDir = path.resolve(__dirname, "..", "..", "ui");
const outPath = path.join(outDir, "running-now.png");

(async () => {
  fs.mkdirSync(outDir, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const ctx = await browser.newContext({
    viewport: { width: 1672, height: 941 },
    deviceScaleFactor: 1,
  });
  const page = await ctx.newPage();
  await page.goto(url, { waitUntil: "networkidle", timeout: 30000 });
  await page.waitForTimeout(2500);
  // 隐藏 Next dev tools
  await page.addStyleTag({ content: "nextjs-portal, [data-nextjs-toast] { display: none !important; }" });
  await page.screenshot({ path: outPath, fullPage: false });
  console.log("WROTE", outPath);
  await browser.close();
})().catch((err) => {
  console.error("FAILED", err);
  process.exit(1);
});
