import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { KlinePanelTabs, KLINE_PANELS } from "../../src/components/market-data/kline-panel-tabs";

test("四个研究入口平铺为 Tab，仅当前面板高亮并参与 Tab 键顺序", () => {
  for (const panel of KLINE_PANELS) {
    const html = renderToStaticMarkup(createElement(KlinePanelTabs, { selected: panel.key, disabled: [], onSelect: () => {} }));
    assert.equal((html.match(/role="tab"/g) ?? []).length, 4);
    assert.equal((html.match(/aria-selected="true"/g) ?? []).length, 1);
    assert.equal((html.match(/tabindex="0"/g) ?? []).length, 1);
    assert.match(html, new RegExp(`data-kline-panel-tab="${panel.key}" aria-selected="true"`));
    for (const entry of KLINE_PANELS) assert.ok(html.includes(`>${entry.label}</button>`));
  }
});

test("宏观模式保留四个位置并禁用三个定投入口", () => {
  const html = renderToStaticMarkup(createElement(KlinePanelTabs, { selected: "data", disabled: ["history", "rolling", "scenario"], onSelect: () => {} }));
  assert.equal((html.match(/disabled=""/g) ?? []).length, 3);
  assert.match(html, /aria-controls="kline-panel-content-data"/);
});
