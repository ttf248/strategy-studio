import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DcaPanelNavigation, DcaPanelContent, DCA_CONTENT_TABS } from "../../src/components/market-data/dca-panel-navigation";

test("两个历史定投研究直接展示结果页及参数入口，只有当前二级页高亮", () => {
  for (const mode of ["history", "rolling"] as const) {
    for (const panelView of ["data", "settings"] as const) {
      const tab = DCA_CONTENT_TABS[mode].at(-1)!.key;
      const html = renderToStaticMarkup(createElement(DcaPanelNavigation, {
        mode, panelView, tab, resultsAvailable: true, running: false, onSelect: () => {},
      }));
      assert.equal((html.match(/role="tab"/g) ?? []).length, DCA_CONTENT_TABS[mode].length + 1);
      assert.equal((html.match(/aria-selected="true"/g) ?? []).length, 1);
      assert.match(html, new RegExp(`id="dca-navigation-${mode}-${panelView === "settings" ? "settings" : tab}"[^>]*aria-selected="true"`));
      assert.ok(!html.includes("查看数据"));
    }
  }
});

test("没有计算结果时禁用结果页并保留参数设置，计算状态独立展示", () => {
  for (const mode of ["rolling"] as const) {
    const html = renderToStaticMarkup(createElement(DcaPanelNavigation, {
      mode, panelView: "settings", tab: "summary", resultsAvailable: false, running: true, onSelect: () => {},
    }));
    assert.equal((html.match(/disabled=""/g) ?? []).length, DCA_CONTENT_TABS[mode].length);
    assert.match(html, /role="status">计算中/);
    assert.match(html, /aria-selected="true"[^>]*tabindex="0">[\s\S]*参数设置/);
  }
});

test("仅挂载当前结果内容，设置页返回时可继续原结果页", () => {
  const items = [{ key: "overview" as const, children: "结果摘要" }, { key: "transactions" as const, children: "执行明细" }];
  assert.equal(renderToStaticMarkup(createElement(DcaPanelContent, { activeKey: "transactions", items })), "执行明细");
  assert.equal(renderToStaticMarkup(createElement(DcaPanelContent, { activeKey: "overview", items })), "结果摘要");
});

test("滚动结果的四个子页顺序固定", () => {
  assert.deepEqual(DCA_CONTENT_TABS.rolling.map(item => item.key), ["summary", "distribution", "risk", "extremes"]);
});
