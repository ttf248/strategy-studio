const fs = require("node:fs");
const path = require("node:path");
const { gzipSync } = require("node:zlib");
const { createHash } = require("node:crypto");
const postcss = require("postcss");

const root = path.resolve(__dirname, "..", "src", "styles");
const files = ["hero.css", "page-dashboard.css", "page-backtests.css"];
const report = { files: {}, totalBytes: 0, totalGzipBytes: 0, totalRules: 0 };
for (const file of files) {
  const body = fs.readFileSync(path.join(root, file));
  let rules = 0;
  postcss.parse(body.toString()).walkRules(() => rules++);
  const entry = { bytes: body.length, gzipBytes: gzipSync(body).length, rules, sha256: createHash("sha256").update(body).digest("hex") };
  report.files[file] = entry;
  report.totalBytes += entry.bytes;
  report.totalGzipBytes += entry.gzipBytes;
  report.totalRules += rules;
}
const buildIndex = process.argv.indexOf("--build");
if (buildIndex >= 0) {
  const directory = path.resolve(process.argv[buildIndex + 1], "static", "css");
  const cssFiles = fs.readdirSync(directory).filter(file => file.endsWith(".css")).sort();
  if (!cssFiles.length) throw new Error("构建目录中没有 CSS 文件");
  report.buildCss = { files: {}, bytes: 0, gzipBytes: 0, rules: 0 };
  for (const file of cssFiles) {
    const body = fs.readFileSync(path.join(directory, file));
    let rules = 0;
    postcss.parse(body.toString()).walkRules(() => rules++);
    const entry = { bytes: body.length, gzipBytes: gzipSync(body).length, rules };
    report.buildCss.files[file] = entry;
    report.buildCss.bytes += entry.bytes;
    report.buildCss.gzipBytes += entry.gzipBytes;
    report.buildCss.rules += rules;
  }
}
const index = process.argv.indexOf("--output");
if (index >= 0) {
  const output = path.resolve(process.argv[index + 1]);
  fs.mkdirSync(path.dirname(output), { recursive: true });
  fs.writeFileSync(output, JSON.stringify(report, null, 2));
}
console.log(JSON.stringify(report, null, 2));
