from __future__ import annotations

"""宏观数据下载适配器。"""

import json
from functools import lru_cache
from io import StringIO
from datetime import timedelta

import pandas as pd
import requests
import yfinance as yf

from strategy_studio.domains.macro_data.catalog import MacroSeriesDefinition
from strategy_studio.core.proxy import resolve_yahoo_proxy


MACRO_DEFAULT_LOOKBACK_PERIOD = "10y"
_TEN_YEARS_AGO = pd.Timestamp.utcnow().tz_localize(None) - pd.DateOffset(years=10)
_MACRO_HTTP_TIMEOUT_SECONDS = 40
_MACRO_HTTP_MAX_ATTEMPTS = 2
_US_TREASURY_YEARLY_CSV_URL = (
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
    "daily-treasury-rates.csv/{year}/all?_format=csv&field_tdr_date_value={year}&page=&type=daily_treasury_yield_curve"
)
_CHINABOND_HISTORY_QUERY_URL = "https://yield.chinabond.com.cn/cbweb-czb-web/czb/historyQuery"
_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/137.0.0.0 Safari/537.36"
    )
}


def _normalize_points(frame: pd.DataFrame, *, date_column: str, value_column: str) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=["data_date", "value"])
    normalized = frame[[date_column, value_column]].copy()
    normalized.rename(columns={date_column: "data_date", value_column: "value"}, inplace=True)
    normalized["data_date"] = pd.to_datetime(normalized["data_date"], errors="coerce").dt.tz_localize(None)
    normalized["value"] = pd.to_numeric(normalized["value"], errors="coerce")
    normalized.dropna(subset=["data_date", "value"], inplace=True)
    normalized.sort_values("data_date", inplace=True)
    return normalized


def download_macro_series(definition: MacroSeriesDefinition, *, proxy: str | None = None) -> pd.DataFrame:
    if definition.source_key == "yahoo":
        return _download_yahoo_fx(definition, proxy=proxy)
    if definition.source_key in {"fred", "ustreasury"}:
        return _download_us_treasury_series(definition)
    if definition.source_key in {"chinamoney", "chinabond"}:
        return _download_chinabond_yield(definition)
    raise ValueError(f"不支持的宏观数据源：{definition.source_key}")


def _download_yahoo_fx(definition: MacroSeriesDefinition, *, proxy: str | None = None) -> pd.DataFrame:
    proxy_resolution = resolve_yahoo_proxy(proxy)
    yf.set_config(proxy=proxy_resolution.proxy)
    raw = yf.download(
        definition.source_symbol,
        period=MACRO_DEFAULT_LOOKBACK_PERIOD,
        interval="1d",
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if raw.empty:
        return pd.DataFrame(columns=["data_date", "value"])
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = [column[0] for column in raw.columns]
    frame = raw.reset_index()
    return _normalize_points(frame, date_column="Date", value_column="Close")


def _download_us_treasury_series(definition: MacroSeriesDefinition) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    current_year = pd.Timestamp.utcnow().tz_localize(None).year
    for year in range(_TEN_YEARS_AGO.year, current_year + 1):
        frames.append(_fetch_us_treasury_year_frame(year).copy())
    if not frames:
        return pd.DataFrame(columns=["data_date", "value"])
    merged = pd.concat(frames, ignore_index=True)
    normalized = _normalize_points(merged, date_column="Date", value_column=definition.source_symbol)
    normalized.drop_duplicates(subset=["data_date"], keep="last", inplace=True)
    return normalized.loc[normalized["data_date"] >= _TEN_YEARS_AGO].reset_index(drop=True)


def _download_chinabond_yield(definition: MacroSeriesDefinition) -> pd.DataFrame:
    records: list[dict[str, object]] = []
    for window_start, window_end in _iter_chinabond_windows():
        records.extend(_fetch_chinabond_window_records(f"{window_start:%Y-%m-%d}", f"{window_end:%Y-%m-%d}"))
    if not records:
        return pd.DataFrame(columns=["data_date", "value"])
    frame = pd.DataFrame(records)
    normalized = _normalize_points(frame, date_column="workTime", value_column=definition.source_symbol)
    normalized.drop_duplicates(subset=["data_date"], keep="last", inplace=True)
    return normalized.loc[normalized["data_date"] >= _TEN_YEARS_AGO].reset_index(drop=True)


def _iter_chinabond_windows() -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """按中国债券信息网的一年查询上限拆分最近十年窗口。"""

    windows: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    current = _TEN_YEARS_AGO.normalize()
    end = pd.Timestamp.utcnow().tz_localize(None).normalize()
    while current <= end:
        window_end = min(current + timedelta(days=364), end)
        windows.append((current, window_end))
        current = window_end + timedelta(days=1)
    return windows


def _resolve_chinabond_tenor(source_symbol: str) -> str:
    mapping = {
        "oneYear": "1",
        "tenYear": "10",
    }
    try:
        return mapping[source_symbol]
    except KeyError as exc:
        raise ValueError(f"不支持的中国国债期限字段：{source_symbol}") from exc


@lru_cache(maxsize=16)
def _fetch_us_treasury_year_frame(year: int) -> pd.DataFrame:
    url = _US_TREASURY_YEARLY_CSV_URL.format(year=year)
    response_text = _download_text_with_fallback(url)
    frame = pd.read_csv(StringIO(response_text))
    frame.columns = [str(column).strip() for column in frame.columns]
    return frame


@lru_cache(maxsize=32)
def _fetch_chinabond_window_records(start_date: str, end_date: str) -> tuple[dict[str, object], ...]:
    """中国债券信息网单个时间窗同时返回 1Y/10Y 等多个期限，批量同步时直接复用。"""

    url = (
        f"{_CHINABOND_HISTORY_QUERY_URL}?startDate={start_date}"
        f"&endDate={end_date}&gjqx=1,10&locale=en_US&qxmc=1"
    )
    payload = json.loads(
        _download_text_with_fallback(
            url,
            method="post",
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
    )
    return tuple(dict(item) for item in payload.get("heList", []))


def _download_text_with_fallback(
    url: str,
    *,
    method: str = "get",
    headers: dict[str, str] | None = None,
) -> str:
    """下载纯文本响应，先直连，失败后再回退到项目默认代理。"""

    last_error: Exception | None = None
    for _ in range(_MACRO_HTTP_MAX_ATTEMPTS):
        try:
            return _download_text_direct(url, method=method, headers=headers)
        except Exception as exc:
            last_error = exc

    proxy_resolution = resolve_yahoo_proxy(None)
    for _ in range(_MACRO_HTTP_MAX_ATTEMPTS):
        try:
            return _download_text_via_proxy(url, proxy_resolution.proxy, method=method, headers=headers)
        except Exception as exc:
            last_error = exc

    if last_error is not None:
        raise last_error
    raise RuntimeError(f"下载宏观数据失败：{url}")


def _build_request_headers(extra_headers: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(_HTTP_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    return headers


def _download_text_direct(url: str, *, method: str = "get", headers: dict[str, str] | None = None) -> str:
    session = requests.Session()
    session.trust_env = False
    response = session.request(method.upper(), url, timeout=_MACRO_HTTP_TIMEOUT_SECONDS, headers=_build_request_headers(headers))
    response.raise_for_status()
    response.encoding = response.encoding or "utf-8"
    return response.text


def _download_text_via_proxy(
    url: str,
    proxy: str,
    *,
    method: str = "get",
    headers: dict[str, str] | None = None,
) -> str:
    response = requests.request(
        method.upper(),
        url,
        timeout=_MACRO_HTTP_TIMEOUT_SECONDS,
        headers=_build_request_headers(headers),
        proxies={"http": proxy, "https": proxy},
    )
    response.raise_for_status()
    response.encoding = response.encoding or "utf-8"
    return response.text
