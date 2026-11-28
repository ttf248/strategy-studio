from __future__ import annotations

"""信号定义注册表。

本模块只保存静态信号元数据，不包含行情读取、参数校验或计算逻辑。
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SignalDefinition:
    key: str
    display_name: str
    category: str
    supported_intervals: tuple[str, ...]
    default_parameters: dict[str, object]
    output_series: tuple[str, ...]
    event_types: tuple[str, ...]
    description: str
    logic_summary: str
    algorithm_basis: str
    usage_notes: str
    risk_notes: str
    reference_notes: str

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "display_name": self.display_name,
            "category": self.category,
            "supported_intervals": list(self.supported_intervals),
            "default_parameters": dict(self.default_parameters),
            "output_series": list(self.output_series),
            "event_types": list(self.event_types),
            "description": self.description,
            "logic_summary": self.logic_summary,
            "algorithm_basis": self.algorithm_basis,
            "usage_notes": self.usage_notes,
            "risk_notes": self.risk_notes,
            "reference_notes": self.reference_notes,
        }


SIGNAL_DEFINITIONS: dict[str, SignalDefinition] = {
    "merla_trend_sma_6_13": SignalDefinition(
        key="merla_trend_sma_6_13",
        display_name="Merla SMA6/SMA13 趋势",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={"fast_window": 6, "slow_window": 13},
        output_series=("sma6", "sma13"),
        event_types=("merla_trend_up", "merla_trend_down"),
        description="按 Merla 递推 SMA 口径计算 SMA6 与 SMA13，SMA6 高于 SMA13 记为 1，否则记为 0。",
        logic_summary="短递推均线反映近期定价，长递推均线反映趋势底色；1/0 状态切换后形成闭环信号区间。",
        algorithm_basis="使用 SMA_CN：SMA[i]=((N-M)*SMA[i-1]+M*Close[i])/N，默认 M=1，价格默认取 AdjClose。",
        usage_notes="适合做日线趋势状态复盘；前端展示以闭环区间收益为主，交叉事件只保留为 K 线叠加辅助。",
        risk_notes="递推 SMA 对趋势变化有滞后，震荡行情中 1/0 区间会频繁切换。",
        reference_notes="迁移自 Merla kline_signal 里的 SMA_Rolling 与 SMA6/SMA13 trend 逻辑。",
    ),
    "ema_cross_20_100": SignalDefinition(
        key="ema_cross_20_100",
        display_name="EMA20/EMA100 金叉死叉",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={"fast_span": 20, "slow_span": 100},
        output_series=("ema20", "ema100"),
        event_types=("golden_cross", "death_cross"),
        description="EMA20 上穿 EMA100 生成买入信号，下穿生成卖出信号；上下关系只表示偏多/偏空状态。",
        logic_summary="短期 EMA 代表近期资金定价，长期 EMA 代表中期趋势底色；短期线上穿长期线通常表示趋势转强。",
        algorithm_basis="计算 EMA20 和 EMA100；EMA20 从下方向上穿过 EMA100 记为金叉，反向下穿记为死叉。",
        usage_notes="适合判断趋势方向和中期拐点，常与动量或成交量信号一起确认。",
        risk_notes="震荡行情中均线会反复缠绕，容易出现滞后或假交叉。",
        reference_notes="参考常见移动均线交叉用法：短均线反映近期价格，长均线反映基础趋势。",
    ),
    "ema_cross_20_100_trend_filtered": SignalDefinition(
        key="ema_cross_20_100_trend_filtered",
        display_name="EMA20/EMA100 金叉死叉（趋势过滤）",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={
            "fast_span": 20,
            "slow_span": 100,
            "slow_slope_lookback": 20,
            "min_slow_slope_return": 0.02,
        },
        output_series=("ema20", "ema100"),
        event_types=("trend_filtered_golden_cross", "death_cross"),
        description="在 EMA20/EMA100 金叉基础上只增加长期趋势过滤，仅当 EMA100 近 20 日涨幅达标时才开仓。",
        logic_summary="先用 EMA20/EMA100 判断中期趋势切换，再用 EMA100 斜率过滤长期下行阶段的假金叉，但不额外限制金叉前空头持续时长。",
        algorithm_basis="金叉仍以 EMA20 上穿 EMA100 判定；额外要求 EMA100 相对 20 日前涨幅不低于阈值，死叉口径保持普通 EMA 下穿定义。",
        usage_notes="适合想保留趋势方向约束、但不想因为短期来回死叉/金叉而抑制入场频率的场景。",
        risk_notes="若市场刚完成短暂回踩就快速转强，本信号会比普通版更谨慎；但对均线缠绕的噪声过滤弱于双重过滤版。",
        reference_notes="把增强版 EMA 金叉拆成单独的慢线斜率过滤器，方便与普通版、震荡过滤版做横向比较。",
    ),
    "ema_cross_20_100_oscillation_filtered": SignalDefinition(
        key="ema_cross_20_100_oscillation_filtered",
        display_name="EMA20/EMA100 金叉死叉（震荡过滤）",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={
            "fast_span": 20,
            "slow_span": 100,
            "min_bearish_bars_before_cross": 15,
        },
        output_series=("ema20", "ema100"),
        event_types=("oscillation_filtered_golden_cross", "death_cross"),
        description="在 EMA20/EMA100 金叉基础上只增加震荡过滤，仅当金叉前空头运行足够久时才开仓。",
        logic_summary="先用 EMA20/EMA100 判断中期趋势切换，再要求金叉前经历足够长的空头区间，减少刚死叉又立刻金叉的均线缠绕噪声。",
        algorithm_basis="金叉仍以 EMA20 上穿 EMA100 判定；额外要求金叉前 EMA20 连续位于 EMA100 下方至少指定交易日，死叉口径保持普通 EMA 下穿定义。",
        usage_notes="适合想过滤均线缠绕，但不希望慢线斜率门槛拦住 V 型反转或趋势刚启动阶段的场景。",
        risk_notes="如果长期均线仍在下行，满足空头持续时长的反抽金叉仍可能被放行；趋势约束弱于双重过滤版。",
        reference_notes="把增强版 EMA 金叉拆成单独的震荡过滤器，方便与普通版、趋势过滤版做横向比较。",
    ),
    "ema_cross_20_100_filtered": SignalDefinition(
        key="ema_cross_20_100_filtered",
        display_name="EMA20/EMA100 金叉死叉（趋势/震荡过滤）",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={
            "fast_span": 20,
            "slow_span": 100,
            "slow_slope_lookback": 20,
            "min_slow_slope_return": 0.02,
            "min_bearish_bars_before_cross": 15,
        },
        output_series=("ema20", "ema100"),
        event_types=("filtered_golden_cross", "death_cross"),
        description="在 EMA20/EMA100 金叉基础上增加长期趋势与震荡过滤，仅当 EMA100 近 20 日涨幅达标且金叉前空头运行足够久时才开仓。",
        logic_summary="先用 EMA20/EMA100 判断中期趋势切换，再用 EMA100 斜率过滤长期下行假金叉，并要求金叉前经历足够长的空头区间，减少来回缠绕。",
        algorithm_basis="金叉仍以 EMA20 上穿 EMA100 判定；额外要求 EMA100 相对 20 日前涨幅不低于阈值，且金叉前 EMA20 连续位于 EMA100 下方至少指定交易日。",
        usage_notes="适合直接做回测闭环和信号筛选，默认参数偏向过滤长期下行中的反抽型假突破。",
        risk_notes="过滤条件会显著减少信号数量；强 V 型反转或趋势刚启动阶段可能被延后确认。",
        reference_notes="在常见双均线金叉基础上叠加趋势强度与震荡期长度约束，提升事件可交易性。",
    ),
    "ema_cross_20_100_fast_rising_filtered": SignalDefinition(
        key="ema_cross_20_100_fast_rising_filtered",
        display_name="EMA20/EMA100 金叉死叉（EMA20 持续上涨过滤）",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={"fast_span": 20, "slow_span": 100},
        output_series=("ema20", "ema100"),
        event_types=("fast_rising_golden_cross", "fast_ema_turn_down"),
        description="以 EMA20 上穿 EMA100 作为信号起点；金叉后 EMA20 首次转为下行时立即结束信号段。",
        logic_summary="只保留金叉后 EMA20 持续向上的区间，EMA20 相对上一根 K 线下跌即结束当前多头信号，不等待 EMA100 死叉。",
        algorithm_basis="先按 EMA20 上穿 EMA100 检测金叉，再按 EMA20.diff() < 0 检测快线转为下行；转为下行的首根 K 线同时作为出场事件和闭环段结束位置。",
        usage_notes="适合筛选短期均线持续抬升的趋势段，并在短线动能拐头时快速结束信号。",
        risk_notes="该口径对 EMA20 的单日回落敏感，正常回踩也会提前结束信号；横盘是否保留取决于后续是否出现下行。",
        reference_notes="在 EMA20/EMA100 金叉基线上增加快线方向退出条件，用于比较趋势段持续性与快速止盈口径。",
    ),
    "macd_cross_12_26_9": SignalDefinition(
        key="macd_cross_12_26_9",
        display_name="MACD 金叉死叉",
        category="momentum",
        supported_intervals=("1d",),
        default_parameters={"fast": 12, "slow": 26, "signal": 9},
        output_series=("dif", "dea", "hist"),
        event_types=("macd_golden_cross", "macd_death_cross"),
        description="DIF 上穿 DEA 生成 MACD 买入信号，下穿生成 MACD 卖出信号；柱状图用于辅助判断动能强弱。",
        logic_summary="MACD 用快慢 EMA 的差值观察趋势动能，DIF 与 DEA 的交叉反映动能从弱转强或从强转弱。",
        algorithm_basis="计算 EMA12、EMA26 得到 DIF，再对 DIF 取 EMA9 得到 DEA；DIF 上穿 DEA 为偏多交叉，下穿为偏空交叉。",
        usage_notes="适合配合趋势信号确认动能方向，histogram 扩张时信号更有说服力。",
        risk_notes="MACD 本质仍是滞后指标，横盘阶段频繁交叉时可靠性下降。",
        reference_notes="参考常见 MACD 用法：DIF/DEA 交叉和柱状图变化用于观察动量变化。",
    ),
    "rsi_reversal_14": SignalDefinition(
        key="rsi_reversal_14",
        display_name="RSI 超买超卖修复",
        category="momentum",
        supported_intervals=("1d",),
        default_parameters={"window": 14, "oversold": 30, "overbought": 70},
        output_series=("rsi",),
        event_types=("rsi_oversold_rebound", "rsi_overbought_fall"),
        description="RSI 从超卖区上穿阈值生成修复买入信号，从超买区下穿阈值生成回落卖出信号。",
        logic_summary="RSI 衡量上涨和下跌力度的相对强弱，超卖后回升常被视为短线修复，超买后回落提示动能降温。",
        algorithm_basis="默认计算 RSI14；RSI 从 30 下方向上穿回生成超卖修复信号，从 70 上方向下穿回生成超买回落信号。",
        usage_notes="适合辅助识别短线过度反应和反弹/回落，不应单独替代趋势判断。",
        risk_notes="强趋势中 RSI 可能长期处于高位或低位，过早逆势交易会被趋势延续伤害。",
        reference_notes="参考常见 RSI 口径：70 以上常视为超买，30 以下常视为超卖。",
    ),
    "bollinger_reversion_20_2": SignalDefinition(
        key="bollinger_reversion_20_2",
        display_name="布林带回归",
        category="volatility",
        supported_intervals=("1d",),
        default_parameters={"window": 20, "std": 2.0},
        output_series=("middle", "upper", "lower"),
        event_types=("bollinger_lower_rebound", "bollinger_upper_fall"),
        description="收盘价从下轨外回到下轨内生成回归买入信号，从上轨外回到上轨内生成回落卖出信号。",
        logic_summary="布林带用均线和标准差刻画价格波动区间，价格离开轨道后回到轨内表示极端波动开始收敛。",
        algorithm_basis="默认使用 20 日均线加减 2 倍标准差；收盘价从下轨外回到轨内为修复，从上轨外回到轨内为回落。",
        usage_notes="适合观察震荡或过度偏离后的均值回归，也可帮助判断波动扩张和收缩。",
        risk_notes="趋势行情中贴着上轨或下轨运行并不罕见，单看触轨容易逆势。",
        reference_notes="参考常见 Bollinger Bands 口径：20 日中轨和 2 倍标准差上下轨。",
    ),
    "donchian_breakout_20": SignalDefinition(
        key="donchian_breakout_20",
        display_name="Donchian 通道突破",
        category="trend",
        supported_intervals=("1d",),
        default_parameters={"window": 20},
        output_series=("upper", "lower", "middle"),
        event_types=("donchian_breakout_buy", "donchian_breakdown_sell"),
        description="收盘价突破前一窗口通道上沿生成趋势买入信号，跌破下沿生成趋势卖出信号。",
        logic_summary="Donchian 通道用一段时间的最高价和最低价定义边界，突破边界代表价格走出近期区间。",
        algorithm_basis="默认取前 20 日高低点形成通道；收盘价突破上一窗口上沿为突破，跌破下沿为破位。",
        usage_notes="适合趋势跟随和区间突破观察，最好结合成交量和趋势强度确认。",
        risk_notes="低波动横盘区间中的假突破较多，突破后快速回落会导致追高风险。",
        reference_notes="参考常见 Donchian Channel 用法：上破通道看作趋势突破，下破通道看作趋势转弱。",
    ),
    "volume_breakout_20": SignalDefinition(
        key="volume_breakout_20",
        display_name="放量突破",
        category="volume",
        supported_intervals=("1d",),
        default_parameters={"window": 20, "volume_ratio": 1.5},
        output_series=("breakout_high", "volume_ratio"),
        event_types=("volume_breakout_buy", "volume_breakdown_sell"),
        description="收盘价突破前高且成交量高于均量阈值生成买入信号；跌破短期均线生成退出卖出信号。",
        logic_summary="价格突破如果伴随成交量放大，说明参与资金增加，突破可信度通常高于无量突破。",
        algorithm_basis="默认比较收盘价与前 20 日高点，并要求成交量达到 20 日均量的 1.5 倍；跌回短期均线生成退出信号。",
        usage_notes="适合确认突破质量，也能辅助识别放量破位。",
        risk_notes="单日放量可能来自事件冲击或换手异常，不能直接等同于趋势持续。",
        reference_notes="参考常见量价分析：成交量常用于确认价格突破或趋势延续。",
    ),
    "composite_daily_signal": SignalDefinition(
        key="composite_daily_signal",
        display_name="综合日线信号",
        category="composite",
        supported_intervals=("1d",),
        default_parameters={"buy_score": 4, "sell_score": -4, "volume_ratio": 1.5, "adx_window": 14, "trend_adx_threshold": 20},
        output_series=(
            "score",
            "trend_score",
            "momentum_score",
            "rsi_score",
            "mean_reversion_score",
            "breakout_score",
            "volume_score",
            "adx",
        ),
        event_types=("composite_buy", "composite_sell"),
        description="综合 EMA 趋势、MACD 动能、RSI 状态、布林回归、通道突破、量能确认和 ADX 趋势强度过滤，按评分阈值生成统一买卖点。",
        logic_summary="综合信号把趋势作为主线，动量和量能作为确认，布林与 RSI 只作为回撤修复或过热降温的辅助解释。",
        algorithm_basis="EMA 趋势给核心权重，MACD 确认动能，RSI 判断强弱区间，布林识别回归，Donchian 识别突破，成交量确认突破质量，ADX 过滤低趋势强度假突破。",
        usage_notes="适合作为日 K 总览信号，优先用来定位值得复盘的买卖点，再回到底层单项信号核对原因。",
        risk_notes="综合评分不是交易指令；极端消息面、低流动性和横盘反复阶段仍可能产生误判，算法升级后需要全量重算落库结果。",
        reference_notes="参考常见技术分析口径：趋势、动量、波动和量能互相确认，ADX 用于衡量趋势强度。",
    ),
}

DEFAULT_SIGNAL_KEYS: tuple[str, ...] = tuple(SIGNAL_DEFINITIONS)
