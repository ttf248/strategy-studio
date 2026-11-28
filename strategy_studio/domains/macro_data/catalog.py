from __future__ import annotations

"""宏观数据序列目录。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class MacroSeriesDefinition:
    series_key: str
    series_name: str
    region: str
    category: str
    unit: str
    source_key: str
    source_symbol: str
    source_url: str
    description: str

    def to_dict(self) -> dict[str, object]:
        return {
            "series_key": self.series_key,
            "series_name": self.series_name,
            "region": self.region,
            "category": self.category,
            "unit": self.unit,
            "frequency": "daily",
            "source_key": self.source_key,
            "source_symbol": self.source_symbol,
            "source_url": self.source_url,
            "description": self.description,
        }


_US_TREASURY_RATES_URL = "https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics"
_CHINABOND_HISTORY_URL = "https://yield.chinabond.com.cn/cbweb-czb-web/czb/showHistory?locale=en_US&nameType=1"
_SERIES: dict[str, MacroSeriesDefinition] = {
    "usd_cny": MacroSeriesDefinition(
        "usd_cny",
        "美元兑人民币",
        "global",
        "fx",
        "CNY per USD",
        "yahoo",
        "USDCNY=X",
        "https://finance.yahoo.com/quote/USDCNY=X/history",
        "Yahoo Finance 汇率历史数据，研究环境默认源。",
    ),
    "hkd_cny": MacroSeriesDefinition(
        "hkd_cny",
        "港币兑人民币",
        "global",
        "fx",
        "CNY per HKD",
        "yahoo",
        "HKDCNY=X",
        "https://finance.yahoo.com/quote/HKDCNY=X/history",
        "Yahoo Finance 汇率历史数据，研究环境默认源。",
    ),
    "us_treasury_1y": MacroSeriesDefinition(
        "us_treasury_1y",
        "美国 1 年期国债收益率",
        "US",
        "yield",
        "percent",
        "ustreasury",
        "1 Yr",
        _US_TREASURY_RATES_URL,
        "美国财政部日频国债收益率曲线数据。",
    ),
    "us_treasury_10y": MacroSeriesDefinition(
        "us_treasury_10y",
        "美国 10 年期国债收益率",
        "US",
        "yield",
        "percent",
        "ustreasury",
        "10 Yr",
        _US_TREASURY_RATES_URL,
        "美国财政部日频国债收益率曲线数据。",
    ),
    "cn_treasury_1y": MacroSeriesDefinition(
        "cn_treasury_1y",
        "中国 1 年期国债收益率",
        "CN",
        "yield",
        "percent",
        "chinabond",
        "oneYear",
        _CHINABOND_HISTORY_URL,
        "中国债券信息网历史收益率接口，按年度窗口抓取中债国债收益率曲线。",
    ),
    "cn_treasury_10y": MacroSeriesDefinition(
        "cn_treasury_10y",
        "中国 10 年期国债收益率",
        "CN",
        "yield",
        "percent",
        "chinabond",
        "tenYear",
        _CHINABOND_HISTORY_URL,
        "中国债券信息网历史收益率接口，按年度窗口抓取中债国债收益率曲线。",
    ),
}

_SERIES_ALIASES: dict[str, str] = {
    "USD_CNY": "usd_cny",
    "HKD_CNY": "hkd_cny",
    "US_1Y_YIELD": "us_treasury_1y",
    "US_10Y_YIELD": "us_treasury_10y",
    "CN_1Y_YIELD": "cn_treasury_1y",
    "CN_10Y_YIELD": "cn_treasury_10y",
}


def list_macro_series_definitions() -> list[MacroSeriesDefinition]:
    return list(_SERIES.values())


def get_macro_series_definition(series_key: str) -> MacroSeriesDefinition:
    raw_key = series_key.strip()
    normalized = _SERIES_ALIASES.get(raw_key.upper(), raw_key.lower())
    try:
        return _SERIES[normalized]
    except KeyError as exc:
        raise ValueError(f"不支持的宏观数据序列：{series_key}") from exc


def normalize_macro_series_key(series_key: str) -> str:
    return get_macro_series_definition(series_key).series_key


def macro_series_code(series_key: str) -> str:
    normalized = normalize_macro_series_key(series_key)
    return next((alias for alias, key in _SERIES_ALIASES.items() if key == normalized), normalized.upper())
