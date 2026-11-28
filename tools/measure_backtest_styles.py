"""读取生产首页与回测页的外链 CSS，核对运行记录样式归属及传输字节。"""
from __future__ import annotations

import argparse
import gzip
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import urlopen


class StylesheetLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "link" and "stylesheet" in (attributes.get("rel") or "").split() and attributes.get("href"):
            self.links.append(attributes["href"])


def collect(base_url: str) -> dict[str, object]:
    routes = {}
    for route in ("/", "/backtests"):
        parser = StylesheetLinks()
        with urlopen(urljoin(base_url, route), timeout=30) as response:
            parser.feed(response.read().decode("utf-8"))
        styles = []
        for href in dict.fromkeys(parser.links):
            url = urljoin(base_url, href)
            if urlsplit(url).netloc != urlsplit(base_url).netloc:
                raise ValueError(f"页面包含其他来源的样式：{url}")
            with urlopen(url, timeout=30) as response:
                body = response.read()
            styles.append({"path": urlsplit(url).path, "bytes": len(body),
                           "gzip_estimated_bytes": len(gzip.compress(body, mtime=0)),
                           "sha256": hashlib.sha256(body).hexdigest(),
                           "contains_recent_jobs": b".bt-recent-jobs" in body})
        if not styles:
            raise ValueError(f"{route} 没有外链 CSS；请使用生产前端")
        routes[route] = {"styles": styles, "bytes": sum(item["bytes"] for item in styles),
                         "gzip_estimated_bytes": sum(item["gzip_estimated_bytes"] for item in styles),
                         "contains_recent_jobs": any(item["contains_recent_jobs"] for item in styles)}
    return {"base_url": base_url, "metric": "SSR external stylesheet bytes; gzip is an estimate, not measured wire size", "routes": routes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    report = collect(args.base_url)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.compare:
        before = json.loads(args.compare.read_text(encoding="utf-8"))
        assert before["metric"] == report["metric"]
        assert before["routes"]["/"]["contains_recent_jobs"], "基线首页应仍包含运行记录样式"
        assert not report["routes"]["/"]["contains_recent_jobs"], "首页仍加载回测运行记录样式"
        assert report["routes"]["/backtests"]["contains_recent_jobs"], "回测页缺少运行记录样式"
        assert report["routes"]["/"]["bytes"] < before["routes"]["/"]["bytes"], "首页 CSS 未缩减"
    print(json.dumps({route: {key: value for key, value in item.items() if key != "styles"}
                      for route, item in report["routes"].items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
