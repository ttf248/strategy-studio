import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import NextLink from "next/link";
import { IntentLink } from "../../src/components/intent-link";

for (const href of ["/templates", "/reports/7?window=full#notes", "#configuration", "https://example.test/reference"]) {
  test(`意图链接保留原生 href 和锚点属性：${href}`, () => {
    const props = { href, className: "native-link", id: "reference", title: "查看详情", "aria-label": "查看研究详情", target: "_blank", rel: "noopener", style: { color: "inherit" }, onClick: () => {} };
    const children = createElement("span", null, "查看详情");
    assert.equal(renderToStaticMarkup(createElement(IntentLink, props, children)), renderToStaticMarkup(createElement(NextLink, props, children)));
  });
}
