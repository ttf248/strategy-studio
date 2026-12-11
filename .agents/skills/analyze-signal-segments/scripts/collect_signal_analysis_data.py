from __future__ import annotations

"""采集 Strategy Studio 信号段、K 线与沪深300同期数据，输出紧凑 JSON。"""

import argparse
from bisect import bisect_left, bisect_right
from datetime import date, datetime
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request


DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_BENCHMARK_SYMBOL = "510300.SS"
MAX_PAGE_SIZE = 100
MAX_BAR_LIMIT = 10_000


class ApiError(RuntimeError):
    """后端请求失败。"""


class ApiClient:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        # localhost 必须绕过系统代理；本机代理可能对 127.0.0.1 返回 502。
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(self, path: str, query: dict[str, object] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        if query:
            url = f"{url}?{urllib.parse.urlencode(query)}"
        return self._request(urllib.request.Request(url, method="GET"))

    def post(self, path: str, payload: dict[str, object]) -> Any:
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        return self._request(request)

    def _request(self, request: urllib.request.Request) -> Any:
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return repair_mojibake(json.load(response))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise ApiError(f"{request.method} {request.full_url} -> HTTP {exc.code}: {body}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise ApiError(
                f"无法连接 Strategy Studio 后端 {self.base_url}：{exc}。"
                "请从项目 .vscode/launch.json 启动“Server 后端”调试配置后重试。"
            ) from exc


def cjk_count(value: str) -> int:
    return sum(1 for char in value if "\u3400" <= char <= "\u9fff")


def repair_mojibake(value: Any) -> Any:
    """修复后端历史文本中“GBK 字节被按 Latin-1 解码”的可判定乱码。"""

    if isinstance(value, dict):
        return {key: repair_mojibake(item) for key, item in value.items()}
    if isinstance(value, list):
        return [repair_mojibake(item) for item in value]
    if not isinstance(value, str) or not any(0x80 <= ord(char) <= 0xFF for char in value):
        return value
    try:
        repaired = value.encode("latin-1").decode("gb18030")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return value
    return repaired if cjk_count(repaired) > cjk_count(value) else value


def parse_iso_date(raw: str, field_name: str) -> str:
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError as exc:
        raise ValueError(f"{field_name} 必须是 YYYY-MM-DD：{raw}") from exc


def normalize_signal_keys(raw_values: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw_value in raw_values:
        for part in raw_value.split(","):
            key = part.strip().lower()
            if key and key not in seen:
                seen.add(key)
                result.append(key)
    if not result:
        raise ValueError("至少提供一个 --signal-key")
    return result


def build_scope(args: argparse.Namespace) -> tuple[dict[str, object], str]:
    explicit_year_range = args.start_year is not None or args.end_year is not None
    explicit_date_range = args.start_date is not None or args.end_date is not None
    if args.year is not None and (explicit_year_range or explicit_date_range):
        raise ValueError("--year 不能与年份区间或日期区间同时使用")
    if explicit_year_range and explicit_date_range:
        raise ValueError("年份区间和日期区间不能同时使用")
    if args.year is not None:
        if not 1970 <= args.year <= 2100:
            raise ValueError("--year 必须在 1970..2100")
        return {"start_year": args.year, "end_year": args.year}, str(args.year)
    if explicit_year_range:
        if args.start_year is None or args.end_year is None:
            raise ValueError("--start-year 与 --end-year 必须成对提供")
        if not 1970 <= args.start_year <= args.end_year <= 2100:
            raise ValueError("年份区间必须满足 1970 <= start_year <= end_year <= 2100")
        return {
            "start_year": args.start_year,
            "end_year": args.end_year,
        }, f"{args.start_year}-{args.end_year}"
    if explicit_date_range:
        if args.start_date is None or args.end_date is None:
            raise ValueError("--start-date 与 --end-date 必须成对提供")
        start_date = parse_iso_date(args.start_date, "--start-date")
        end_date = parse_iso_date(args.end_date, "--end-date")
        if start_date > end_date:
            raise ValueError("--start-date 不能晚于 --end-date")
        return {"start_date": start_date, "end_date": end_date}, f"{start_date}_{end_date}"
    return {
        "start_year": 1970,
        "end_year": date.today().year,
    }, "all-history"


def search_query(
    symbol: str,
    signal_keys: list[str],
    scope: dict[str, object],
) -> dict[str, object]:
    return {
        "symbol": symbol,
        "signal_keys": signal_keys,
        **scope,
        "sort_by": "start_time",
        "sort_order": "asc",
    }


def fetch_search_page(
    client: ApiClient,
    query: dict[str, object],
    *,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    payload = client.post(
        "/api/signals/segments/search",
        {**query, "page": page, "page_size": page_size},
    )
    if not isinstance(payload, dict):
        raise ApiError("信号查询返回值不是 JSON object")
    return payload


def fetch_all_segments(
    client: ApiClient,
    query: dict[str, object],
    page_size: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    first = fetch_search_page(client, query, page=1, page_size=page_size)
    items = list(first.get("items") or [])
    expected_query_key = first.get("query_key")
    expected_version = first.get("data_version")
    total_pages = int(first.get("pages") or 0)
    for page in range(2, total_pages + 1):
        current = fetch_search_page(client, query, page=page, page_size=page_size)
        if current.get("query_key") != expected_query_key:
            raise ApiError(f"第 {page} 页 query_key 与第一页不一致")
        if current.get("data_version") != expected_version:
            raise ApiError(f"第 {page} 页 data_version 已变化，请重新采集")
        items.extend(current.get("items") or [])
    expected_total = int(first.get("total") or first.get("count") or 0)
    if len(items) != expected_total:
        raise ApiError(f"分页结果不完整：期望 {expected_total} 段，实际 {len(items)} 段")
    return first, items


def compact_scope(payload: dict[str, Any]) -> dict[str, Any]:
    fields = (
        "days",
        "start_year",
        "end_year",
        "start_date",
        "end_date",
        "window_mode",
        "direction",
        "count",
        "total",
        "sort_by",
        "sort_order",
        "query_key",
        "data_version",
        "summary",
        "top_symbols",
        "capital_excluded_count",
        "capital_excluded_by_currency",
    )
    return {field: payload.get(field) for field in fields}


def fetch_bars(
    client: ApiClient,
    symbol: str,
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]]:
    payload = client.get(
        "/api/market-data/bars",
        {
            "symbol": symbol,
            "interval": "1d",
            "start": start_date,
            "end": end_date,
            "limit": MAX_BAR_LIMIT,
        },
    )
    return list(payload or [])


def number(value: object) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def price_for_bar(bar: dict[str, Any], *, adjusted: bool) -> float | None:
    if adjusted:
        adjusted_close = number(bar.get("adj_close"))
        if adjusted_close is not None:
            return adjusted_close
    return number(bar.get("close"))


def bars_in_range(
    bars: list[dict[str, Any]],
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]]:
    return [
        bar
        for bar in bars
        if start_date <= str(bar.get("bar_time") or "")[:10] <= end_date
    ]


def summarize_bar_path(
    bars: list[dict[str, Any]],
    start_date: str,
    end_date: str,
    *,
    adjusted: bool,
) -> dict[str, Any]:
    selected = bars_in_range(bars, start_date, end_date)
    rows = [
        (str(bar.get("bar_time") or "")[:10], price_for_bar(bar, adjusted=adjusted), number(bar.get("volume")))
        for bar in selected
    ]
    rows = [row for row in rows if row[1] is not None]
    if not rows:
        return {"bar_count": 0, "start_date": start_date, "end_date": end_date}
    prices = [float(row[1]) for row in rows]
    dates = [row[0] for row in rows]
    start_price = prices[0]
    end_price = prices[-1]
    period_return = None if start_price == 0 else end_price / start_price - 1.0
    high_index = max(range(len(prices)), key=prices.__getitem__)
    low_index = min(range(len(prices)), key=prices.__getitem__)
    peak = prices[0]
    max_drawdown = 0.0
    max_drawdown_date = dates[0]
    for row_date, current_price in zip(dates, prices):
        peak = max(peak, current_price)
        drawdown = 0.0 if peak == 0 else current_price / peak - 1.0
        if drawdown < max_drawdown:
            max_drawdown = drawdown
            max_drawdown_date = row_date
    daily_returns = [
        math.log(current / previous)
        for previous, current in zip(prices, prices[1:])
        if previous > 0 and current > 0
    ]
    annualized_volatility = (
        statistics.pstdev(daily_returns) * math.sqrt(252)
        if len(daily_returns) >= 2
        else None
    )
    volumes = [float(row[2]) for row in rows if row[2] is not None]
    volume_change = None
    if len(volumes) >= 4:
        bucket_size = max(1, len(volumes) // 5)
        first_average = statistics.fmean(volumes[:bucket_size])
        last_average = statistics.fmean(volumes[-bucket_size:])
        volume_change = None if first_average == 0 else last_average / first_average - 1.0
    return {
        "bar_count": len(rows),
        "first_bar_date": dates[0],
        "last_bar_date": dates[-1],
        "start_close": start_price,
        "end_close": end_price,
        "return": period_return,
        "highest_close": prices[high_index],
        "highest_close_date": dates[high_index],
        "lowest_close": prices[low_index],
        "lowest_close_date": dates[low_index],
        "max_close_drawdown": max_drawdown,
        "max_close_drawdown_date": max_drawdown_date,
        "annualized_volatility": annualized_volatility,
        "last_vs_first_volume_change": volume_change,
    }


def effective_end_date(item: dict[str, Any]) -> str:
    return str(item.get("end_time") or item.get("latest_date") or item.get("start_time") or "")[:10]


def attach_analysis_metrics(
    segments: list[dict[str, Any]],
    subject_bars: list[dict[str, Any]],
    benchmark_bars: list[dict[str, Any]],
    benchmark_symbol: str,
    warnings: list[str],
) -> None:
    for item in segments:
        start_date = str(item.get("start_time") or "")[:10]
        end_date = effective_end_date(item)
        subject_path = summarize_bar_path(
            subject_bars,
            start_date,
            end_date,
            adjusted=False,
        )
        benchmark_path = summarize_bar_path(
            benchmark_bars,
            start_date,
            end_date,
            adjusted=True,
        )
        direction_multiplier = 1 if int(item.get("signal") or 0) == 1 else -1
        calculation_details = item.get("calculation_details") or {}
        if calculation_details.get("direction_multiplier") in (-1, 1):
            direction_multiplier = int(calculation_details["direction_multiplier"])
        direction_return = number(item.get("direction_return"))
        backend_benchmark_return = number(item.get("benchmark_return"))
        calculated_benchmark_return = number(benchmark_path.get("return"))
        benchmark_return = (
            backend_benchmark_return
            if backend_benchmark_return is not None
            else calculated_benchmark_return
        )
        if (
            backend_benchmark_return is not None
            and calculated_benchmark_return is not None
            and abs(backend_benchmark_return - calculated_benchmark_return) > 1e-6
        ):
            warnings.append(
                f"segment {item.get('segment_id')} 的后端基准收益与 bars 重算值存在差异："
                f"{backend_benchmark_return} vs {calculated_benchmark_return}"
            )
        directional_benchmark = (
            direction_multiplier * benchmark_return
            if benchmark_return is not None
            else None
        )
        excess = (
            direction_return - directional_benchmark
            if direction_return is not None and directional_benchmark is not None
            else None
        )
        if direction_return is None:
            outcome = "unavailable"
        elif direction_return > 0:
            outcome = "win"
        elif direction_return < 0:
            outcome = "loss"
        else:
            outcome = "flat"
        item["analysis_metrics"] = {
            "effective_start_date": start_date,
            "effective_end_date": end_date,
            "is_mark_to_market": int(item.get("signal_status") or 0) == 1,
            "outcome": outcome,
            "direction_multiplier": direction_multiplier,
            "direction_return": direction_return,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_return": benchmark_return,
            "directional_benchmark_return": directional_benchmark,
            "excess_vs_csi300": excess,
            "subject_path": subject_path,
            "benchmark_path": benchmark_path,
        }


def coverage(bars: list[dict[str, Any]], symbol: str) -> dict[str, Any]:
    dates = [str(bar.get("bar_time") or "")[:10] for bar in bars if bar.get("bar_time")]
    return {
        "symbol": symbol,
        "bar_count": len(bars),
        "start_date": min(dates) if dates else None,
        "end_date": max(dates) if dates else None,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="采集信号段归因分析所需的本地后端数据")
    parser.add_argument("--symbol", required=True, help="合约代码，例如 1810.HK")
    parser.add_argument(
        "--signal-key",
        action="append",
        required=True,
        help="信号 key；可重复或使用逗号分隔",
    )
    parser.add_argument("--year", type=int, help="单个开始年份")
    parser.add_argument("--start-year", type=int)
    parser.add_argument("--end-year", type=int)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--benchmark-symbol", default=DEFAULT_BENCHMARK_SYMBOL)
    parser.add_argument("--page-size", type=int, default=MAX_PAGE_SIZE)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--output", help="输出 JSON 文件；省略时写 stdout")
    return parser.parse_args()


def main() -> int:
    try:
        args = parse_args()
        symbol = args.symbol.strip().upper()
        if not symbol:
            raise ValueError("--symbol 不能为空")
        signal_keys = normalize_signal_keys(args.signal_key)
        if not 1 <= args.page_size <= MAX_PAGE_SIZE:
            raise ValueError(f"--page-size 必须在 1..{MAX_PAGE_SIZE}")
        scope, scope_label = build_scope(args)
        client = ApiClient(args.base_url, args.timeout)
        health = client.get("/health")
        if not isinstance(health, dict) or health.get("status") != "ok":
            raise ApiError(f"后端健康检查异常：{health}")

        current_year = date.today().year
        all_history_scope = {"start_year": 1970, "end_year": current_year}
        all_history_query = search_query(symbol, signal_keys, all_history_scope)
        analysis_query = search_query(symbol, signal_keys, scope)

        analysis_payload, segments = fetch_all_segments(
            client,
            analysis_query,
            args.page_size,
        )
        if scope == all_history_scope:
            all_history_payload = analysis_payload
        else:
            all_history_payload = fetch_search_page(
                client,
                all_history_query,
                page=1,
                page_size=1,
            )

        chart_summary = client.get(
            "/api/market-data/chart-summary",
            {"symbol": symbol},
        )
        research_catalog = client.get("/api/market-data/research-catalog")
        definitions = [
            definition
            for definition in (research_catalog.get("signals") or [])
            if definition.get("key") in signal_keys
        ]

        subject_bars: list[dict[str, Any]] = []
        benchmark_bars: list[dict[str, Any]] = []
        warnings: list[str] = []
        if segments:
            first_date = min(str(item.get("start_time") or "")[:10] for item in segments)
            last_date = max(effective_end_date(item) for item in segments)
            subject_bars = fetch_bars(client, symbol, first_date, last_date)
            benchmark_bars = fetch_bars(
                client,
                args.benchmark_symbol,
                first_date,
                last_date,
            )
            attach_analysis_metrics(
                segments,
                subject_bars,
                benchmark_bars,
                args.benchmark_symbol,
                warnings,
            )
        if len(definitions) != len(signal_keys):
            found = {definition.get("key") for definition in definitions}
            warnings.append(
                f"research catalog 缺少信号定义：{sorted(set(signal_keys) - found)}"
            )

        result = {
            "generated_at": datetime.now().astimezone().isoformat(),
            "backend": {
                "base_url": args.base_url,
                "health": health,
            },
            "request": {
                "symbol": symbol,
                "signal_keys": signal_keys,
                "scope": scope,
                "scope_label": scope_label,
                "benchmark_symbol": args.benchmark_symbol,
            },
            "instrument": chart_summary,
            "signal_definitions": definitions,
            "all_history": compact_scope(all_history_payload),
            "analysis_scope": compact_scope(analysis_payload),
            "segments": segments,
            "bar_coverage": {
                "subject": coverage(subject_bars, symbol),
                "benchmark": coverage(benchmark_bars, args.benchmark_symbol),
            },
            "warnings": warnings,
            "notes": [
                "年份和日期范围均按 segment.start_time 计入。",
                "direction_return 是信号胜负口径；since_ret 是标的原始涨跌。",
                "510300.SS 是系统固定沪深300代理；板块和上市市场指数需联网补充。",
                "财务与行业查询 API 已下线，财报和板块资料需从公开来源补充。",
            ],
        }
        encoded = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            output_path = Path(args.output).expanduser().resolve()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(encoded + "\n", encoding="utf-8")
            print(output_path)
        else:
            print(encoded)
        return 0
    except (ApiError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
