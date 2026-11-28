from __future__ import annotations

"""DataFrame 规范化工具。"""

from collections.abc import Hashable, Iterator, Sequence

import pandas as pd


def normalize_ohlcv_frame_for_calculation(frame: pd.DataFrame) -> pd.DataFrame:
    """把下载、查库或测试构造的 OHLCV 表统一成派生计算口径。

    Yahoo 下载结果里的 ``Date`` 可能是字符串；数据库读取结果通常是
    ``datetime``；指标/信号服务在记录 run 覆盖范围时需要 pandas Timestamp。
    这里统一转成无时区 Timestamp，避免派生计算末尾再按字符串调用
    ``to_pydatetime``。

    快速路径：``Date`` 列已经是 *无时区* datetime64 时直接复用 frame，
    不再整体 copy。该场景主要来自 ``_load_pool_derivative_frames``，
    其 frame 是按 series_id 新建的、调用方独占，原地修改 Date 列不会
    污染上游。其它入口（Yahoo 下载字符串、tz-aware Timestamp 等）仍走
    copy 路径，保留对外契约：返回值可写、原始 frame 不受影响。
    """

    if frame.empty or "Date" not in frame.columns:
        return frame.copy() if not frame.empty else frame
    date_dtype = frame["Date"].dtype
    # 无 tz 的 datetime64（包括 datetime64[ns]）直接复用；带 tz 仍走 copy 路径以做 tz_convert。
    if pd.api.types.is_datetime64_any_dtype(date_dtype):
        tz = getattr(date_dtype, "tz", None)
        if tz is None:
            return frame
    normalized = frame.copy()
    normalized["Date"] = pd.to_datetime(normalized["Date"], errors="coerce", utc=True).dt.tz_convert(None)
    return normalized


def iter_dataframe_records(
    frame: pd.DataFrame,
    columns: Sequence[Hashable] | None = None,
) -> Iterator[dict[Hashable, object]]:
    """按行懒生成 dict，避免 ``to_dict(orient="records")`` 一次性展开整表。"""

    labels = list(frame.columns if columns is None else columns)
    if not labels:
        return
    for values in frame.loc[:, labels].itertuples(index=False, name=None):
        yield dict(zip(labels, values, strict=False))


def iter_dataframe_tuples(
    frame: pd.DataFrame,
    columns: Sequence[Hashable],
) -> Iterator[tuple[object, ...]]:
    """按指定列生成 tuple 行，避免 ``iterrows`` 构造逐行 Series。"""

    labels = list(columns)
    if not labels:
        return
    yield from frame.loc[:, labels].itertuples(index=False, name=None)
