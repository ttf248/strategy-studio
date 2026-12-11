from __future__ import annotations

"""FastAPI 请求模型。"""

from typing import Literal
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, Field, ConfigDict, model_validator


class DcaPlanParametersModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    investment_mode: Literal["amount", "ideal_amount", "quantity"] = "amount"
    base_amount: int | None = Field(default=None, ge=1, le=1_000_000_000, strict=True,
                                  description="定额金额模式的每期基准；null 按起点一手含费金额向上取整，策略建议金额自动足额投入。")
    base_quantity: int | None = Field(default=None, ge=1, le=1_000_000_000, strict=True,
                                    description="每期基准股数；省略或 null 时取标的最小买入数量。")
    weekdays: list[Literal[1, 2, 3, 4, 5, 6, 7]] = Field(default_factory=lambda: [3, 5], min_length=1, max_length=7)
    ma_window: Literal[180, 250, 500] = 250
    danjuan_mode: Literal["buy_less", "fixed_minimum"] = "buy_less"
    fee_rate_bps: float = Field(default=0, ge=0, le=1000, allow_inf_nan=False)
    minimum_fee: float = Field(default=0, ge=0, le=1_000_000, allow_inf_nan=False)
    frequency: Literal["weekly", "monthly"] = "weekly"
    month_day: int = Field(default=1, ge=1, le=31, strict=True)
    reference_symbol: str = Field(default="510300.SS", min_length=1, max_length=80)
    execution_mode: Literal["close", "bounded_close"] = "close"
    slippage_bps: float = Field(default=0, ge=0, le=1000, allow_inf_nan=False)
    price_limit_bps: float = Field(default=200, ge=0, le=10000, allow_inf_nan=False)
    volume_participation_pct: float = Field(default=100, gt=0, le=100, allow_inf_nan=False)
    reinvest_dividends: bool = False
    risk_free_rate_pct: float = Field(default=0.0, ge=0, le=20, allow_inf_nan=False)
    max_total_investment: int | None = Field(default=None, ge=1, le=1_000_000_000, strict=True)
    take_profit_mode: Literal["none", "target_return", "trailing_stop"] = "none"
    take_profit_pct: float = Field(default=20.0, ge=1, le=1000, allow_inf_nan=False)
    trailing_drawdown_pct: float = Field(default=8.0, ge=0.5, le=90, allow_inf_nan=False)
    take_profit_sell_ratio_pct: float = Field(default=100.0, ge=10, le=100, allow_inf_nan=False)


class DcaOpeningFieldsMixin(BaseModel):
    opening_amount: Decimal | None = Field(default=None, gt=0, le=1e12, decimal_places=2, allow_inf_nan=False)
    opening_return_pct: Decimal | None = Field(default=None, gt=-100, le=100000, allow_inf_nan=False)
    opening_cost: Decimal | None = Field(default=None, gt=0, le=1e12, decimal_places=2, allow_inf_nan=False)
    opening_units: Decimal | None = Field(default=None, gt=0, le=1e12, decimal_places=6, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_opening(self):
        has_amount = self.opening_amount is not None or self.opening_return_pct is not None
        has_cost = self.opening_cost is not None or self.opening_units is not None
        if has_amount and has_cost:
            raise ValueError("期初持仓只能二选一：按持有金额与涨跌幅，或按总成本与持股数。")
        if has_amount and (self.opening_amount is None or self.opening_return_pct is None):
            raise ValueError("按持有金额模式必须同时填写期初持有金额与涨跌幅。")
        if has_cost and (self.opening_cost is None or self.opening_units is None):
            raise ValueError("按成本模式必须同时填写期初总成本与持股数量。")
        return self


class DcaRollingContextModel(DcaPlanParametersModel, DcaOpeningFieldsMixin):
    symbol: str = Field(min_length=1, max_length=80)
    start_step: Literal["daily", "weekly"] = "daily"


class DcaRollingRunModel(DcaRollingContextModel):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    automatic: bool = False


class DcaComparisonRequestModel(DcaPlanParametersModel, DcaOpeningFieldsMixin):
    symbol: str = Field(min_length=1, max_length=80)
    start_date: date
    end_date: date
    include_curves: bool = False


class DcaDetailsRequestModel(DcaComparisonRequestModel):
    strategy: Literal["alipay", "alipay_change", "danjuan", "fixed"]


class BacktestRequestModel(BaseModel):
    symbol: str = Field(..., description="统一标的代码，例如 1810.HK、SPY")
    interval: str | None = Field(default=None)
    backtest_mode: Literal["strategy", "signal"] = Field(default="strategy", description="strategy=策略回测，signal=已落库信号事件驱动回测")
    strategy_kind: str | None = Field(default=None)
    signal_key: str | None = Field(default=None, description="信号回测使用的 signal catalog key")
    signal_parameters: dict[str, object] | None = Field(default=None, description="信号参数；为空时使用 catalog 默认值")
    entry_event_types: list[str] | None = Field(default=None, description="信号回测入场事件类型；为空时按 signal_key 默认推断")
    exit_event_types: list[str] | None = Field(default=None, description="信号回测出场事件类型；为空时按 signal_key 默认推断")
    market_data_provider: str | None = Field(default=None, description="可选：显式指定统一行情 provider，当前仅支持 yahoo")
    market_data_adjustment_kind: str | None = Field(default=None, description="可选：显式指定统一行情复权口径，当前仅支持 raw")
    validation_start: str | None = Field(default=None, description="样本外验证起点；不填表示从该周期最早 K 线开始整段回测")
    validation_end: str | None = Field(default=None, description="样本外验证终点；不填表示到该周期最新 K 线")
    lookback_days: int | None = Field(default=None, ge=1)
    validation_ratio: float | None = Field(default=None, gt=0, lt=1)
    execution_profile: str | None = Field(default=None)
    commission_bps: float | None = None
    slippage_bps: float | None = None
    max_position_ratio: float | None = None
    stop_loss_pct: float | None = None
    cooldown_bars: int | None = None
    benchmark: str | None = None
    left_side_policy: str | None = None
    force_exit_loss_pct: float | None = None
    jobs: int | None = Field(default=None, ge=1)
    template_id: int | None = None
    parameter_space: dict[str, object] | None = None


class StrategyExperimentRunRequestModel(BacktestRequestModel):
    run_label: str | None = None


class StrategyExperimentCreateModel(BaseModel):
    experiment_name: str
    description: str = ""
    requested_by: str = "api"
    tags: list[str] = Field(default_factory=list)
    config: dict[str, object] | None = None
    runs: list[StrategyExperimentRunRequestModel] = Field(default_factory=list)


class MarketBacktestRequestModel(BaseModel):
    """``POST /api/backtests/market`` 的请求体。

    按市场或标的池批量提交回测，创建一个实验批次。
    ``market_code`` 与 ``symbol_set`` 二选一：优先使用 ``symbol_set``。
    """

    market_code: Literal["US", "HK", "CN", "JP"] | None = Field(
        default=None, description="目标市场代码，从 market_data_market_universe 读取合约清单"
    )
    symbol_set: str | None = Field(
        default=None, description="数据库标的池 key，与 market_code 二选一；优先使用"
    )
    interval: str = Field(default="1d", description="K 线周期")
    backtest_mode: Literal["strategy", "signal"] = Field(
        default="strategy", description="strategy=策略批量回测，signal=信号事件批量回测"
    )
    strategy_kind: str = Field(default="grid", description="策略类型")
    signal_key: str | None = Field(default=None, description="信号批量回测使用的 signal catalog key")
    signal_parameters: dict[str, object] | None = Field(default=None, description="信号参数；为空时使用 catalog 默认值")
    entry_event_types: list[str] | None = Field(default=None, description="信号回测入场事件类型")
    exit_event_types: list[str] | None = Field(default=None, description="信号回测出场事件类型")
    max_symbols: int = Field(default=50, ge=1, le=500, description="单批标的上限")
    validation_start: str | None = None
    validation_end: str | None = None
    lookback_days: int | None = None
    validation_ratio: float | None = None
    execution_profile: str | None = None
    commission_bps: float | None = None
    slippage_bps: float | None = None
    max_position_ratio: float | None = None
    stop_loss_pct: float | None = None
    cooldown_bars: int | None = None
    benchmark: str | None = None
    left_side_policy: str | None = None
    force_exit_loss_pct: float | None = None
    jobs: int | None = None
    template_id: int | None = None


class SignalSegmentFilterPresetPayloadModel(BaseModel):
    """信号预览筛选方案的载荷。

    与 ``POST /api/signals/segments/search`` 的筛选字段一一对应，前端把
    当前选中的筛选条件打包保存，后端回放时再展开成同样的 JSON body。
    未知字段保留在 dict 里，便于后续扩容不破坏旧方案。
    """

    days: int | None = Field(default=None, ge=1, le=3650)
    start_year: int | None = Field(default=None, ge=2000, le=2100)
    end_year: int | None = Field(default=None, ge=2000, le=2100)
    # 日期窗口（YYYY-MM-DD），精度到日；服务层解析时校验格式与区间。
    # 与 start_year/end_year 并存：新字段优先于旧字段。
    start_date: str | None = None
    end_date: str | None = None
    signal_key: str | None = None
    market: str | None = None
    symbol_pool: str | None = None
    closed: bool | None = None
    direction: Literal["all", "buy", "sell"] | None = None
    sort_by: str | None = None
    sort_order: Literal["asc", "desc"] | None = None
    # 持仓 / 收益 / 胜率等数值区间筛选（与前端工具栏的滑块 / 下拉口径一致）。
    # 未填字段保持 None，model_dump(exclude_none=True) 后不会进入 payload_json。
    min_holding_days: int | None = Field(default=None, ge=1)
    max_holding_days: int | None = Field(default=None, ge=1)
    min_direction_return: float | None = None
    max_direction_return: float | None = None
    # 合约胜率下限（百分比口径 0-100），与 sort_by ``win_rate:desc`` 同源。
    min_win_rate: float | None = Field(default=None, ge=0, le=100)
    # 当前窗口内同一合约的信号出现次数下限。
    min_signal_count: int | None = Field(default=None, ge=1)
    # 事件类型
    event_type: str | None = None
    capital_limits: dict[str, float] | None = None
    extras: dict[str, object] | None = Field(default=None, description="预留扩展字段，未知键透传到 payload_json")


class SignalSegmentQueryModel(SignalSegmentFilterPresetPayloadModel):
    """Signals 新查询接口共用的规范化筛选载荷。"""

    signal_keys: list[str] | None = None
    symbol: str | None = None
    start_year: int | None = Field(default=None, ge=1970, le=2100)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=16, ge=1, le=100)
    query_key: str | None = None
    data_version: int | None = Field(default=None, ge=0)


class SignalSegmentSearchQueryModel(SignalSegmentQueryModel):
    benchmark_symbol: str = Field(default="510300.SS", min_length=1)


class SignalSegmentEquityQueryModel(SignalSegmentQueryModel):
    resolution: Literal["auto", "daily", "3d", "weekly", "monthly"] = "auto"


class StrategyTemplateCreateModel(BaseModel):
    template_key: str
    template_name: str
    strategy_kind: str
    interval: str
    execution_profile: str = Field(default="realistic")
    validation_start: str | None = None
    validation_end: str | None = None
    lookback_days: int | None = Field(default=None, ge=1)
    validation_ratio: float | None = Field(default=None, gt=0, lt=1)
    jobs: int = Field(default=1, ge=1)
    execution_overrides_json: dict[str, object] | None = None
    parameter_space_json: dict[str, object] | None = None
    description: str = ""
    is_active: bool = True
    is_default: bool = False


class StrategyTemplateUpdateModel(BaseModel):
    template_key: str | None = None
    template_name: str | None = None
    strategy_kind: str | None = None
    interval: str | None = None
    execution_profile: str | None = None
    validation_start: str | None = None
    validation_end: str | None = None
    lookback_days: int | None = Field(default=None, ge=1)
    validation_ratio: float | None = Field(default=None, gt=0, lt=1)
    jobs: int | None = Field(default=None, ge=1)
    execution_overrides_json: dict[str, object] | None = None
    parameter_space_json: dict[str, object] | None = None
    description: str | None = None
    is_active: bool | None = None
    is_default: bool | None = None


class SyncRequestModel(BaseModel):
    symbol: str | None = None
    symbol_set: str | None = None
    market: str | None = None
    # `provider` 描述数据来源（当前唯一合法值为 yahoo），`mode` 描述执行模式
    # （`single` 按选定周期单次拉取；`pipeline` 走 Yahoo 工作流串行，具体周期由
    # 运行时配置文件决定）。
    provider: Literal["yahoo"] = Field(default="yahoo")
    mode: Literal["single", "pipeline"] = Field(default="single")
    interval: str = Field(default="1d")
    proxy: str | None = None
    period: str | None = None
    vipdoc_path: str | None = None
    force: bool = False
    limit: int | None = Field(default=None, ge=1)
    batch_rounds: int | None = Field(default=None, ge=1)


class SymbolPoolMemberCreateModel(BaseModel):
    symbol: str
    source_symbol: str = ""
    name: str = ""
    market_code: str = ""
    exchange: str = ""
    rank: int = Field(default=0, ge=0)


class SymbolPoolMemberUpdateModel(BaseModel):
    source_symbol: str | None = None
    name: str | None = None
    market_code: str | None = None
    exchange: str | None = None
    rank: int | None = Field(default=None, ge=0)


class SymbolPoolCreateModel(BaseModel):
    pool_key: str
    name: str
    description: str = ""
    market_code: str = ""
    index_provider: str = ""
    source_name: str = ""
    source_url: str = ""
    source_date: str | None = None
    version_date: str | None = None
    is_active: bool = True
    members: list[SymbolPoolMemberCreateModel] = Field(default_factory=list)


class SymbolPoolUpdateModel(BaseModel):
    name: str | None = None
    description: str | None = None
    market_code: str | None = None
    index_provider: str | None = None
    source_name: str | None = None
    source_url: str | None = None
    source_date: str | None = None
    is_active: bool | None = None


class IndicatorRecalculateModel(BaseModel):
    symbol: str
    interval: str = Field(default="1d")
    indicator_keys: list[str] | None = None
    provider: Literal["yahoo"] = Field(default="yahoo")
    adjustment_kind: Literal["raw"] = Field(default="raw")


class IndicatorBatchRequestItemModel(BaseModel):
    indicator_key: str
    parameters: dict[str, object] | None = None


class IndicatorBatchRequestModel(BaseModel):
    symbol: str
    interval: str = Field(default="1d")
    indicators: list[IndicatorBatchRequestItemModel] = Field(default_factory=list)
    provider: Literal["yahoo"] = Field(default="yahoo")
    adjustment_kind: Literal["raw"] = Field(default="raw")
    start: str | None = None
    end: str | None = None
    limit: int = Field(default=2000, ge=1, le=12000)


class SignalBatchRequestItemModel(BaseModel):
    signal_key: str
    parameters: dict[str, object] | None = None


class SignalBatchRequestModel(BaseModel):
    symbol: str
    interval: str = Field(default="1d")
    signals: list[SignalBatchRequestItemModel] = Field(default_factory=list)
    provider: Literal["yahoo"] = Field(default="yahoo")
    adjustment_kind: Literal["raw"] = Field(default="raw")
    start: str | None = None
    end: str | None = None
    limit: int = Field(default=2000, ge=1, le=12000)


class DerivativeRecalculateModel(BaseModel):
    symbol: str
    interval: str = Field(default="1d")
    provider: Literal["yahoo"] = Field(default="yahoo")
    adjustment_kind: Literal["raw"] = Field(default="raw")
    mode: Literal["full"] = Field(default="full")


class MacroDataSyncModel(BaseModel):
    series_key: str


class MacroDataBatchSyncModel(BaseModel):
    category: Literal["fx", "yield"]


class MacroDataBatchPointsModel(BaseModel):
    series_keys: list[str] = Field(default_factory=list)
    start: str | None = None
    end: str | None = None
    limit: int = Field(default=2000, ge=1, le=12000)


class BacktestBulkActionModel(BaseModel):
    job_ids: list[int] = Field(default_factory=list)


class BacktestBulkDeleteModel(BaseModel):
    job_ids: list[int] = Field(default_factory=list)
    delete_all: bool = False
    force: bool = False


class MarketDataBulkDeleteModel(BaseModel):
    job_ids: list[int] = Field(default_factory=list)
    delete_all: bool = False
    force: bool = False


class ReportsExportRequestModel(BaseModel):
    """批量报告导出请求体。"""
    ids: list[int] = Field(default_factory=list)


class MarketDataInstrumentBulkDeleteModel(BaseModel):
    symbols: list[str] = Field(default_factory=list)
    delete_all: bool = False


class ReportShareRequestModel(BaseModel):
    """生成报告分享链接的请求体。

    ``ttl_seconds`` 控制分享有效期，默认 7 天；调用方可传入更大的窗口，
    但 0 / 负数会被服务端校正为 7 天。
    """

    ttl_seconds: int = 7 * 24 * 3600


class ReportShareResponseModel(BaseModel):
    token: str
    url: str
    expires_at: str
    revoked_at: str | None = None


class TemplateRevisionModel(BaseModel):
    id: int
    template_id: int
    version: int
    snapshot_json: dict[str, object] = Field(default_factory=dict)
    change_summary: str
    created_by: str
    created_at: str


class NoteUpsertModel(BaseModel):
    """``PUT /api/reports/{id}/note`` 的请求体。"""

    body: str = ""


class FavoriteListResponseModel(BaseModel):
    principal_key: str
    favorite_report_ids: list[int] = Field(default_factory=list)


class FavoriteToggleResponseModel(BaseModel):
    principal_key: str
    report_id: int
    favorited: bool
    removed: bool = False


class NoteResponseModel(BaseModel):
    principal_key: str
    report_id: int
    body: str
    updated_at: str | None = None


class PortfolioSnapshotRequestModel(BaseModel):
    """``POST /api/principal/portfolio/snapshot`` 的请求体。"""

    focus_report_id: int | None = None


class MarketUniverseRefreshRequestModel(BaseModel):
    """``POST /api/market-data/market-universe/refresh`` 的请求体。"""

    market: Literal["US", "HK", "CN", "JP"] = Field(..., description="目标市场代码")
    max_symbols: int | None = Field(default=None, ge=0, description="单市场最终码表上限；0 或为空表示不限制，拉取全部")
    force: bool = Field(
        default=False,
        description="兼容旧调用方保留；当前无论取值如何，都会真实拉取并覆盖对应市场码表。",
    )


