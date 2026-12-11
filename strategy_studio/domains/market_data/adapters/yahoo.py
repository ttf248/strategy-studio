"""Yahoo 行情下载与标准化。

这里把下载链路统一封装成：
- 只通过 yfinance 访问 Yahoo Finance
- 默认使用本机代理，仍允许命令行参数或环境变量覆盖
- Yahoo 下载失败时立即抛错停止流程
- 最终都转换成项目内部统一的 OHLCV CSV 结构
"""

import io
import logging
from contextlib import contextmanager, redirect_stderr
from datetime import datetime
from pathlib import Path

import pandas as pd
import yfinance as yf
from yfinance import shared as yf_shared
from loguru import logger

from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.domains.symbols.fuzzy_search import expand_remote_lookup_queries


STANDARD_COLUMNS = ["Date", "Open", "High", "Low", "Close", "AdjClose", "Volume"]
YAHOO_ACTION_COLUMNS = ["Dividends", "Stock Splits"]
# v3 保留下载结果中的 Adj Close；旧版标准化曾将其丢弃并回退成 Close。
YAHOO_DAILY_SCHEMA_VERSION = 3
INTRADAY_INTERVALS = {"1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h"}
DEFAULT_DAILY_PERIOD = "max"
_YAHOO_DOWNLOAD_MAX_ATTEMPTS = 3


class YahooDownloadError(ValueError):
    """带分类信息的 Yahoo 下载异常，供服务层决定是否可跳过。"""

    def __init__(
        self,
        message: str,
        *,
        code: str = "unknown",
        retryable: bool = False,
        no_data: bool = False,
        skippable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.no_data = no_data
        self.skippable = skippable


def _flatten_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """将 yfinance 返回的多级列转换为单级列。"""
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)
    return frame


def normalize_ohlcv(frame: pd.DataFrame, interval: str = "1d") -> pd.DataFrame:
    """标准化为回测统一使用的 OHLCV 结构。"""
    normalized = _flatten_columns(frame).copy()

    if normalized.empty:
        raise ValueError("Yahoo 返回空数据，无法继续处理。")

    missing_columns = [name for name in ["Open", "High", "Low", "Close", "Volume"] if name not in normalized.columns]
    if missing_columns:
        raise ValueError(f"缺少必要字段: {missing_columns}")

    normalized = normalized[
        ["Open", "High", "Low", "Close", "Volume"]
        + [name for name in ["Adj Close", *YAHOO_ACTION_COLUMNS] if name in normalized.columns]
    ]
    # ``auto_adjust=False`` 时 Yahoo 才会同时给出交易收盘价和公司行动后的
    # Adj Close。少数市场缺列时退化为 Close，保证既有数据源的可用性。
    normalized["AdjClose"] = pd.to_numeric(normalized.get("Adj Close", normalized["Close"]), errors="coerce").fillna(normalized["Close"])
    # 回测层统一使用无时区索引，避免不同下载链路带来混合时区数据。
    normalized.index = pd.to_datetime(normalized.index).tz_localize(None)
    normalized = normalized.sort_index()
    normalized = normalized.loc[~normalized.index.duplicated(keep="last")]
    normalized = normalized.dropna(subset=["Open", "High", "Low", "Close"])

    normalized["Volume"] = normalized["Volume"].fillna(0).astype("int64")
    normalized.reset_index(inplace=True)
    normalized.rename(columns={"index": "Date", "Datetime": "Date"}, inplace=True)
    # 分钟线和日线用不同字符串格式，保证后续 parse_dates 时能还原粒度。
    if interval in INTRADAY_INTERVALS:
        normalized["Date"] = normalized["Date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    else:
        normalized["Date"] = normalized["Date"].dt.strftime("%Y-%m-%d")
    for name in YAHOO_ACTION_COLUMNS:
        if name in normalized.columns:
            normalized[name] = pd.to_numeric(normalized[name], errors="coerce").fillna(0.0)
    return normalized[STANDARD_COLUMNS + [name for name in YAHOO_ACTION_COLUMNS if name in normalized.columns]]


def _load_from_yfinance(
    symbol: str,
    interval: str,
    start_date: str | None = None,
    end_date: str | None = None,
    period: str | None = None,
    proxy: str | None = None,
) -> pd.DataFrame:
    """通过 yfinance 下载 Yahoo 行情。"""
    yf.set_config(proxy=proxy)

    download_kwargs: dict[str, object] = {
        "interval": interval,
        "auto_adjust": False,
        "progress": False,
        "actions": interval == "1d",
        "threads": False,
    }
    if period:
        download_kwargs["period"] = period
    else:
        if start_date:
            download_kwargs["start"] = _coerce_yahoo_datetime_boundary(start_date)
        if end_date:
            download_kwargs["end"] = _coerce_yahoo_datetime_boundary(end_date)

    with _quiet_yfinance_download(symbol):
        data = yf.download(symbol, **download_kwargs)
    raw_error = _extract_yfinance_download_error(symbol)
    if raw_error:
        raise RuntimeError(raw_error)
    return normalize_ohlcv(data, interval=interval)


@contextmanager
def _quiet_yfinance_download(symbol: str):
    """隔离 yfinance 直接写 stderr 的失败摘要，避免 CLI 收尾时刷屏。"""

    yf_logger = logging.getLogger("yfinance")
    previous_level = yf_logger.level
    previous_disabled = yf_logger.disabled
    captured_stderr = io.StringIO()
    try:
        yf_logger.setLevel(logging.CRITICAL)
        yf_logger.disabled = True
        with redirect_stderr(captured_stderr):
            yield
    finally:
        yf_logger.disabled = previous_disabled
        yf_logger.setLevel(previous_level)
        noise = captured_stderr.getvalue().strip()
        if noise:
            logger.debug("yfinance 下载 stderr 已收敛: symbol={} message={}", symbol, noise[:1000])


def _coerce_yahoo_datetime_boundary(value: str | datetime) -> str | datetime:
    """把带时分秒的字符串边界转成 datetime，避免 yfinance 解析失败。"""

    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return text
    if ":" not in text:
        return text
    timestamp = pd.Timestamp(text)
    return timestamp.to_pydatetime()


def _extract_yfinance_download_error(symbol: str) -> str:
    """读取 yfinance 下载后写入 shared._ERRORS 的原始错误。"""

    error_map = getattr(yf_shared, "_ERRORS", {}) or {}
    for candidate in (symbol, str(symbol or "").strip().upper(), str(symbol or "").strip().lower()):
        raw = str(error_map.get(candidate) or "").strip()
        if raw:
            return raw
    if len(error_map) == 1:
        return str(next(iter(error_map.values())) or "").strip()
    return ""


def _is_invalid_period_yahoo_error(raw_message: str) -> bool:
    normalized = (raw_message or "").strip().lower()
    if not normalized:
        return False
    return "period '" in normalized and "is invalid" in normalized and "must be one of:" in normalized


def _build_max_period_fallback_start(interval: str) -> str:
    """把 `period=max` 改写成显式起始时间，绕过个别 symbol 的 validRanges 限制。"""

    normalized_interval = (interval or "1d").strip().lower() or "1d"
    now = pd.Timestamp.utcnow().tz_localize(None)
    if normalized_interval == "1m":
        start = now - pd.Timedelta(days=8)
    elif normalized_interval in {"2m", "5m", "15m", "30m", "90m"}:
        start = now - pd.Timedelta(days=60)
    elif normalized_interval in {"1h", "60m"}:
        start = now - pd.Timedelta(days=730)
    else:
        start = now - pd.Timedelta(days=36525)
    if normalized_interval in INTRADAY_INTERVALS:
        return start.strftime("%Y-%m-%d %H:%M:%S")
    return start.strftime("%Y-%m-%d")


def _is_retryable_yahoo_error(raw_message: str) -> bool:
    normalized = (raw_message or "").strip().lower()
    if not normalized:
        return False
    return any(
        token in normalized
        for token in (
            "rate limit",
            "too many requests",
            "429",
            "timeout",
            "timed out",
            "connection",
            "proxy",
            "sslerror",
            "ssl connect error",
            "tls connect error",
            "certificate verify failed",
            "curl: (35)",
            "temporarily unavailable",
            "yahoo 返回空数据",
        )
    )


def _is_no_data_yahoo_error(raw_message: str, *, interval: str) -> bool:
    normalized = (raw_message or "").strip().lower()
    if not normalized:
        return False
    common_no_data_tokens = (
        "no price data found",
        "possibly delisted",
        "pricesmissingerror",
        "no timezone found",
        "yftzmissingerror",
    )
    if any(token in normalized for token in common_no_data_tokens):
        return True
    if not is_intraday_interval(interval):
        return False
    return any(
        token in normalized
        for token in (
            "requested range must be within the last",
            "yahoo 返回空数据",
        )
    )


def _build_yahoo_download_error(raw_message: str, *, interval: str) -> YahooDownloadError:
    retryable = _is_retryable_yahoo_error(raw_message)
    no_data = _is_no_data_yahoo_error(raw_message, interval=interval)
    if no_data:
        if is_intraday_interval(interval):
            code = "no_intraday_data"
            reason = "可能超出免费窗口或该标的没有可用分钟线"
        else:
            code = "no_yahoo_data"
            reason = "可能已退市、Yahoo 无可用时区，或该周期没有可下载行情"
        message = f"Yahoo 当前未提供该标的的 {interval} 数据，{reason}。原始信息：{raw_message}"
        return YahooDownloadError(
            f"Yahoo 行情下载失败，流程已停止: {message}",
            code=code,
            retryable=retryable,
            no_data=True,
            skippable=True,
        )
    return YahooDownloadError(
        f"Yahoo 行情下载失败，流程已停止: {raw_message}",
        code="transient_error" if retryable else "download_failed",
        retryable=retryable,
        no_data=False,
        skippable=False,
    )


def is_intraday_interval(interval: str) -> bool:
    """判断是否为分钟级周期。"""
    return interval in INTRADAY_INTERVALS


def merge_price_bars(existing_frame: pd.DataFrame, new_frame: pd.DataFrame, interval: str = "1d") -> pd.DataFrame:
    """按时间戳合并两份标准化行情，重复记录以新数据覆盖旧数据。"""
    existing = existing_frame.copy()
    incoming = new_frame.copy()
    for frame in (existing, incoming):
        if "AdjClose" not in frame.columns:
            frame["AdjClose"] = frame["Close"]
    existing = existing.loc[:, STANDARD_COLUMNS]
    incoming = incoming.loc[:, STANDARD_COLUMNS]
    existing["Date"] = pd.to_datetime(existing["Date"])
    incoming["Date"] = pd.to_datetime(incoming["Date"])

    merged = (
        pd.concat([existing, incoming], ignore_index=True)
        .drop_duplicates(subset=["Date"], keep="last")
        .sort_values("Date")
        .reset_index(drop=True)
    )
    if interval in INTRADAY_INTERVALS:
        merged["Date"] = merged["Date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    else:
        merged["Date"] = merged["Date"].dt.strftime("%Y-%m-%d")
    merged["Volume"] = merged["Volume"].fillna(0).astype("int64")
    return merged[STANDARD_COLUMNS]


def download_price_bars(
    symbol: str,
    interval: str = "1d",
    start_date: str | None = None,
    end_date: str | None = None,
    period: str | None = None,
    proxy: str | None = None,
) -> pd.DataFrame:
    """下载 Yahoo Finance 行情并返回标准化结果。"""
    proxy_resolution = resolve_yahoo_proxy(proxy)
    effective_proxy = proxy_resolution.proxy
    if is_intraday_interval(interval) and not period and not start_date and not end_date:
        raise ValueError("分钟 K 线请通过 period 或 start/end 参数下载，例如 5d、60d 或增量起止时间。")
    if not is_intraday_interval(interval) and not period and not start_date and not end_date:
        period = DEFAULT_DAILY_PERIOD

    logger.debug(
        "[YAHOO] 开始下载: symbol={} interval={} start={} end={} period={} proxy={}",
        symbol,
        interval,
        start_date,
        end_date,
        period,
        proxy_resolution.source,
    )

    current_start_date = start_date
    current_end_date = end_date
    current_period = period
    used_max_period_fallback = False
    for attempt in range(1, _YAHOO_DOWNLOAD_MAX_ATTEMPTS + 1):
        try:
            normalized = _load_from_yfinance(
                symbol=symbol,
                interval=interval,
                start_date=current_start_date,
                end_date=current_end_date,
                period=current_period,
                proxy=effective_proxy,
            )
            break
        except Exception as exc:
            raw_message = str(exc) or exc.__class__.__name__
            if (
                not used_max_period_fallback
                and not is_intraday_interval(interval)
                and not current_start_date
                and not current_end_date
                and current_period == DEFAULT_DAILY_PERIOD
                and _is_invalid_period_yahoo_error(raw_message)
            ):
                current_start_date = _build_max_period_fallback_start(interval)
                current_end_date = None
                current_period = None
                used_max_period_fallback = True
                logger.warning(
                    "Yahoo 下载 {} {} 返回受限 period=max，改用显式起始日期 start={} 重试：{}",
                    symbol,
                    interval,
                    current_start_date,
                    raw_message,
                )
                continue
            retryable = _is_retryable_yahoo_error(raw_message)
            if retryable and attempt < _YAHOO_DOWNLOAD_MAX_ATTEMPTS:
                logger.warning(
                    "Yahoo 下载 {} {} 第 {}/{} 次失败，准备重试：{}",
                    symbol,
                    interval,
                    attempt,
                    _YAHOO_DOWNLOAD_MAX_ATTEMPTS,
                    raw_message,
                )
                continue
            raise _build_yahoo_download_error(raw_message, interval=interval) from exc

    logger.debug("[YAHOO] 下载完成: symbol={} interval={} rows={}", symbol, interval, len(normalized))
    return normalized


def save_price_bars(
    frame: pd.DataFrame,
    output_path: str | Path,
    interval: str = "1d",
    merge_with_existing: bool = False,
) -> Path:
    """数据库优先模式下拒绝把正式行情写到本地 CSV。"""
    raise RuntimeError(
        "当前仓库已切换到数据库优先模式，不再支持把正式行情写入本地 CSV。"
        f"收到的 output_path={Path(output_path)}、interval={interval}、merge_with_existing={merge_with_existing} 不会执行；"
        "请改用 sync-now 或平台数据覆盖页把行情直接写入数据库。"
    )


def search_symbols(
    query: str,
    max_results: int = 8,
    proxy: str | None = None,
) -> list[dict[str, object]]:
    """调用 Yahoo Finance 搜索接口，返回候选标的清单。

    主要给前端"标的输入联想"使用：用户输入中文/英文名/代码都能拿到候选，
    再点选才进入同步任务，避免在不知道准确 ticker 的情况下盲目提交。

    - 只返回 quotes 段，过滤掉没有 symbol 的条目；
    - 始终按当前项目代理走，跟下载链路保持一致；
    - 搜索结果按 Yahoo 自带 rank 排序，前端原样展示；
    - 限流 / 代理 404 / 网络异常：直接抛 RuntimeError，调用方决定降级。
    """
    trimmed = (query or "").strip()
    if not trimmed:
        return []
    effective_limit = max(1, min(int(max_results), 20))
    proxy_resolution = resolve_yahoo_proxy(proxy)
    yf.set_config(proxy=proxy_resolution.proxy)
    allowed_types = {"EQUITY", "ETF", "MUTUALFUND", "INDEX", "FUTURE", "CURRENCY", "CRYPTOCURRENCY"}

    def _query_yahoo(term: str) -> list[dict[str, object]]:
        result = yf.Search(
            query=term,
            max_results=effective_limit,
            news_count=0,
            lists_count=0,
            include_research=False,
            include_cultural_assets=False,
        )
        items: list[dict[str, object]] = []
        for quote in result.quotes or []:
            quote_type = str(quote.get("quoteType") or quote.get("typeDisp") or "").upper()
            if allowed_types and quote_type and quote_type not in allowed_types:
                continue
            items.append(
                {
                    "symbol": quote.get("symbol"),
                    "shortname": quote.get("shortname") or "",
                    "longname": quote.get("longname") or "",
                    "exchange": quote.get("exchange") or "",
                    "exchange_display": quote.get("exchDisp") or quote.get("exchange") or "",
                    "quote_type": quote.get("quoteType") or "",
                    "quote_type_display": quote.get("typeDisp") or quote.get("quoteType") or "",
                    "score": quote.get("score"),
                }
            )
        return items

    expanded_terms = expand_remote_lookup_queries(trimmed)
    terms = [trimmed] if trimmed.isascii() else [*expanded_terms, trimmed]
    out: list[dict[str, object]] = []
    seen_symbols: set[str] = set()
    last_error: BaseException | None = None
    for term in terms:
        if len(out) >= effective_limit:
            break
        try:
            items = _query_yahoo(term)
        except Exception as exc:  # noqa: BLE001 - yfinance 抛出的异常类型较多
            last_error = exc
            continue
        for item in items:
            sym = str(item.get("symbol") or "").strip().upper()
            if not sym or sym in seen_symbols:
                continue
            seen_symbols.add(sym)
            out.append(item)
            if len(out) >= effective_limit:
                break
    if not out and last_error is not None:
        raise RuntimeError(_humanize_yahoo_error(last_error)) from last_error
    return out


def _humanize_yahoo_error(exc: BaseException) -> str:
    """把 yfinance / requests 抛出的英文异常归一为中文短句。

    重点：让前端提示信息不要直接显示 "Not Found" / "Too Many Requests" 这种
    内部细节；统一告诉用户"Yahoo 暂时无响应，请稍后重试"即可，原始堆栈
    由 logger 记录在服务端。
    """
    raw = str(exc) or ""
    text = raw.lower()
    if "rate limit" in text or "too many requests" in text or "429" in raw:
        return "Yahoo 暂时限流，请稍候再试"
    if "not found" in text or "404" in raw:
        return "Yahoo 搜索通道暂时不可达，请检查代理"
    if "proxy" in text or "connection" in text or "timeout" in text or "timed out" in text:
        return "Yahoo 搜索连接失败，请检查网络或代理"
    logger.warning("Yahoo 搜索出现未归类异常：{}", raw)
    return "Yahoo 搜索暂时无响应，请稍后重试"
