"""报告渲染共享调色板与版式 token。

四个产物（单合约 HTML / SVG / PDF / 池级 HTML）共用本模块的色值与间距，
避免单边改动后两边不一致。HTML 端通过 :root CSS 变量注入；SVG / PDF 直接
读取 ``PALETTE`` 字典里 hex 串，再交给 reportlab / SVG 属性。
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# 调色板
# ---------------------------------------------------------------------------

PALETTE: dict[str, str] = {
    # 表面
    "bg":             "#f5f7f6",  # 页面背景
    "card":           "#ffffff",  # 面板
    "text":           "#26312f",  # 正文
    "muted":          "#6f7d78",  # 次要文字
    "line":           "#dbe3df",  # 描边 / 分隔线
    "neutral-bg":     "#eef3f0",  # 中性浅底（hover / 空态）
    # 品牌
    "brand":          "#315f52",  # 主品牌绿（标题、表头底）
    "brand-600":      "#284f44",
    "gold":           "#a9782a",  # 金色 eyebrow / 强调
    "gold-50":        "#faf3e6",
    # 语义
    "pos":            "#2c7a5a",  # 正收益文字
    "pos-bg":         "#e7f1eb",  # 正收益浅底
    "pos-line":       "#c8e0d2",  # 正收益描边
    "neg":            "#9b3a36",  # 负收益文字
    "neg-bg":         "#fbeae8",  # 负收益浅底
    "neg-line":       "#ecc7c2",  # 负收益描边
    # Hero / Chart 专用
    "hero-grad-from": "#f1ece2",
    "hero-grad-to":   "#ffffff",
    "chart-axis":     "#60717a",
    "chart-grid":     "#e3eae6",
    "chart-baseline": "#1b2b34",
    "chart-curve":    "#315f52",
    "chart-fill":     "#dff1e7",
}


# ---------------------------------------------------------------------------
# 版式 token
# ---------------------------------------------------------------------------

RADIUS: dict[str, int] = {"lg": 12, "md": 10, "sm": 8}

SPACING: dict[str, int] = {
    "sp1": 4,
    "sp2": 8,
    "sp3": 12,
    "sp4": 16,
    "sp5": 24,
    "sp6": 32,
}

FONT_FAMILY: str = (
    '"Microsoft YaHei","PingFang SC",-apple-system,BlinkMacSystemFont,'
    '"Segoe UI",Arial,sans-serif'
)
MONO_FAMILY: str = 'Consolas,"SFMono-Regular",Menlo,monospace'


# ---------------------------------------------------------------------------
# 自动对照基准：展示标签 + 折线颜色
#
# 与 ``strategy_studio.cli.task_config.DEFAULT_AUTO_BENCHMARKS`` / 池报告
# ``_resolve_benchmark_keys`` 一起成为基准子集驱动的唯一来源；新增 key 时
# 需要在这里登记 label/color 才能在 SVG 折线 / KPI / 表格里正确渲染。
# ---------------------------------------------------------------------------

BENCHMARK_LABELS: dict[str, str] = {
    "buy_hold":    "买持",
    "dca_weekly":  "定投(周)",
    "dca_monthly": "定投(月)",
}

BENCHMARK_COLORS: dict[str, str] = {
    "buy_hold":    "#4a90d9",  # 蓝
    "dca_weekly":  "#d7a93a",  # 金
    "dca_monthly": "#a855f7",  # 紫
}


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------


def palette_css_vars(*, prefix: str = "--") -> str:
    """把 ``PALETTE`` 展平成 CSS 自定义属性声明串（拼接 :root 块使用）。

    Parameters
    ----------
    prefix:
        变量名前缀，默认 ``--``。
    """

    return "\n  ".join(f"{prefix}{name}: {value};" for name, value in PALETTE.items())


def radius_css_vars(*, prefix: str = "--r-") -> str:
    """把 ``RADIUS`` 展平为 ``--r-lg / --r-md / --r-sm`` CSS 变量声明。"""

    return "\n  ".join(f"{prefix}{name}: {value}px;" for name, value in RADIUS.items())


def spacing_css_vars(*, prefix: str = "--sp-") -> str:
    """把 ``SPACING`` 展平为 ``--sp-1 … --sp-6`` CSS 变量声明。"""

    return "\n  ".join(f"{prefix}{name}: {value}px;" for name, value in SPACING.items())