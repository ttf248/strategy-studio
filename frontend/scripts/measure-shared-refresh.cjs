// 页面运行时采集，固定接口响应；不访问业务数据库。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");
const { controlVisibility, setVisibility } = require("../tests/smoke/market-refresh-fixtures.ts");
const { SHARED_REFRESH_ROUTES, countSharedRequests, monitorSharedTimers, readySharedPage, registerSharedRefreshMocks, sharedTimers, freezeSharedDate } = require("../tests/smoke/shared-refresh-fixtures.ts");
const sha = value => crypto.createHash("sha256").update(value).digest("hex");
async function main() {
  const args = { "--width": "1600", "--mode": "runtime" };
  for (let index = 2; index < process.argv.length; index += 2) {
    assert(["--base-url", "--output", "--compare", "--width", "--mode"].includes(process.argv[index]) && process.argv[index + 1], "未知或缺失参数");
    args[process.argv[index]] = process.argv[index + 1];
  }
  const width = Number(args["--width"]);
  assert(args["--base-url"] && args["--output"] && [390,1600].includes(width) && ["runtime","layout"].includes(args["--mode"]), "需要 base-url、output、有效 width / mode");
  fs.mkdirSync(args["--output"], { recursive: true });
  const browser = await chromium.launch(); const runs = [];
  try {
    for (const route of SHARED_REFRESH_ROUTES) {
      let context = await browser.newContext({ baseURL: args["--base-url"], viewport: { width, height: 1000 }, reducedMotion: "reduce" });
      let page = await context.newPage(); const errors = [], pending = [], bodies = {}, states = {}, phases = {};
      let active = true, phase = "startup";
      let counts;
      const connect = async () => {
      counts = countSharedRequests(page, route.endpoints);
      page.on("pageerror", error => errors.push(error.message));
      page.on("response", response => {
        const url = new URL(response.url()); if (!url.pathname.startsWith("/api/")) return;
        const key = `${active ? "active" : "terminal"} ${response.request().method()} ${url.pathname}${url.search}`;
        pending.push(response.body().then(body => { bodies[key] ??= []; bodies[key].push({ status: response.status(), bytes: body.length, sha256: sha(body) }); }).catch(error => errors.push(error.message)));
      });
      await page.route("**/api/**", route => { errors.push(`未覆盖接口：${route.request().url()}`); return route.fulfill({ status: 501, json: { detail: "uncovered fixture" } }); });
      await registerSharedRefreshMocks(page, () => active);
      await controlVisibility(page); await monitorSharedTimers(page);
      await freezeSharedDate(page);
      };
      await connect();
      const capture = async name => {
        await page.mouse.move(0,0); await page.evaluate(() => document.fonts.ready);
        states[name] = await page.locator("main.app-main-v2").evaluate(element => ({
          text: element.innerText, links: [...element.querySelectorAll("a")].map(node => [node.innerText,node.getAttribute("href")]),
          buttons: [...element.querySelectorAll("button")].filter(node => node.getClientRects().length).map(node => [node.innerText,node.disabled]),
          boxes: [...element.querySelectorAll("section,article,aside")].filter(node => node.getClientRects().length).map(node => { const box=node.getBoundingClientRect(); return { className:node.className,x:box.x,y:box.y,width:box.width,height:box.height }; }),
        }));
        await page.screenshot({ path:path.join(args["--output"], `${width}-${route.path.replaceAll("/","_").replaceAll("?","_")}-${name}.png`), animations:"disabled",fullPage:true });
      };
      await readySharedPage(page,route,counts);
      if (args["--mode"] === "runtime") {
        const before = { counts:{...counts},timers:await sharedTimers(page) };
        await page.waitForTimeout(route.intervalMs + 700);
        phases.visible = { before,after:{counts:{...counts},timers:await sharedTimers(page)} };
      }
      if (args["--mode"] === "layout") await page.waitForTimeout(1500);
      await capture("active");
      if (args["--mode"] === "runtime") {
        await setVisibility(page,"hidden"); await page.waitForTimeout(400);
        const before={counts:{...counts},timers:await sharedTimers(page)};
        await page.waitForTimeout(1200);
        phases.hidden={before,after:{counts:{...counts},timers:await sharedTimers(page)}};
        await capture("hidden");
        active=false; phase="resumed"; await setVisibility(page,"visible"); await page.waitForTimeout(1500);
        phases.resumed={counts:{...counts},timers:await sharedTimers(page)};
        await capture("resumed");
      }
      // 用新文档确认同一终态的完整展示，避免把旧版恢复缺陷当作数据协议差异。
      await Promise.all(pending);
      await context.close();
      active=false; phase="final";
      context = await browser.newContext({ baseURL: args["--base-url"], viewport: { width, height: 1000 }, reducedMotion: "reduce" });
      page = await context.newPage();
      await connect();
      await readySharedPage(page,route,counts); await page.waitForTimeout(1200); await capture("completed");
      await Promise.all(pending); assert.deepEqual(errors,[],phase);
      const signatures=Object.fromEntries(Object.entries(bodies).sort().map(([key,values])=>[key,[...new Map(values.map(value=>[JSON.stringify(value),value])).values()].sort((a,b)=>a.sha256.localeCompare(b.sha256))]));
      runs.push({path:route.path,intervalMs:route.intervalMs,phases,states,bodies:signatures});
      await context.close(); console.log(JSON.stringify({path:route.path,phases}));
    }
  } finally { await browser.close(); }
  const report={baseUrl:args["--base-url"],width,mode:args["--mode"],recording:"no trace/video; not the default 500ms gate",method:"separate fresh active and terminal contexts per route; native intervals monitored, document visibility controlled; phase counts include protocol overhead",runs};
  fs.writeFileSync(path.join(args["--output"],"measurements.json"),JSON.stringify(report,null,2));
  if(args["--compare"]) {
    const before=JSON.parse(fs.readFileSync(path.join(args["--compare"],"measurements.json"),"utf8"));
    assert.equal(before.width,width); assert.equal(before.mode,report.mode); assert.equal(before.runs.length,runs.length);
    for(let index=0;index<runs.length;index++) {
      const old=before.runs[index],current=runs[index]; assert.equal(old.path,current.path);
      for(const name of ["active","completed",...(args["--mode"]==="runtime"?["hidden"]:[])]) assert.deepEqual(current.states[name],old.states[name],`${current.path} ${name} 展示变化`);
      assert.deepEqual(current.bodies,old.bodies,`${current.path} 完整接口响应变化`);
      if(args["--mode"]==="runtime") assert.deepEqual(current.phases.hidden.after.timers.active,[],"隐藏时不应保留周期");
    }
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
