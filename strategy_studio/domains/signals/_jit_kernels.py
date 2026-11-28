from __future__ import annotations

"""Numba JIT 内核：加速信号计算中逐 bar 纯 Python 循环的热路径。

模块提供一组 ``@njit(nogil=True, cache=True)`` 函数，替换信号计算里
GIL 持锁的 Python 状态机与事件构建循环。每个内核输入为 numpy 原生数组
（float64 / int8 / int64），输出为 numpy 数组或 typed.List，避免在 jit
区内做 pandas object 分配。

**_HAS_NUMBA** 探针：若 numba 未安装或导入失败，本模块所有 jit 内核被
设置为 ``None``，调用方（``service.py`` 内各 ``calculate_*_signal``
函数）在运行时检测并回退到纯 Python/numpy 路径。这样在不具备 numba 的
环境（如精简 CI、容器镜像）下可优雅降级，不影响业务正确性。
"""

import numpy as np

try:
    from numba import njit, types as nb_types
    from numba.typed import List as NumbaList

    _HAS_NUMBA = True
except ImportError:
    _HAS_NUMBA = False


if _HAS_NUMBA:
    @njit(cache=True, nogil=True)
    def _filtered_ema_state_jit(
        fast: np.ndarray,
        slow: np.ndarray,
        valid_golden_mask: np.ndarray,
        exit_mask: np.ndarray,
    ) -> np.ndarray:
        """逐 bar 构建 filtered ema cross 的 bullish/bearish 状态序列。

        输入四列等长 numpy 数组（float64 / bool）；输出 int8 状态列：
        -  1 = bullish（持仓）
        -  0 = bearish（空仓/看跌）
        - -1 = neutral（EMA 无效区间）

        ``valid_golden_mask`` 在前端已按慢 EMA 斜率条件与震幅条件过滤，
        这里只保留触发后到下一 exit_mask 之间的持续持仓段；exit 事件
        将 position_open 立即重置为 False。exit_mask 可表示死叉，
        也可表示更早的快线转弱条件。
        """
        n = len(fast)
        result = np.full(n, -1, dtype=np.int8)
        position_open = False
        for i in range(n):
            if not np.isfinite(fast[i]) or not np.isfinite(slow[i]):
                continue
            if valid_golden_mask[i]:
                position_open = True
            elif exit_mask[i]:
                position_open = False
            if position_open:
                result[i] = 1
            else:
                result[i] = 0
        return result

    @njit(cache=True, nogil=True)
    def _events_from_cross_masks_jit(
        bar_times: np.ndarray,
        close: np.ndarray,
        fast: np.ndarray,
        slow: np.ndarray,
        golden_mask: np.ndarray,
        death_mask: np.ndarray,
        golden_event_type: str,
        golden_label: str,
        death_event_type: str,
        death_label: str,
    ) -> nb_types.ListType:
        """批量构建金叉/死叉事件列表，返回 typed.List[(iso_time, event_type, label, price)]。

        金叉事件用 ``golden_mask`` 定位，死叉事件用 ``death_mask`` 定位；
        bar_times 已预先转为 ISO 格式字符串数组。事件按 bar_time 排序。
        """
        events = NumbaList()
        for i in range(len(golden_mask)):
            if golden_mask[i]:
                events.append(
                    (
                        str(bar_times[i]),
                        str(golden_event_type),
                        str(golden_label),
                        float(close[i]) if i < len(close) and np.isfinite(close[i]) else 0.0,
                    )
                )
        for i in range(len(death_mask)):
            if death_mask[i]:
                events.append(
                    (
                        str(bar_times[i]),
                        str(death_event_type),
                        str(death_label),
                        float(close[i]) if i < len(close) and np.isfinite(close[i]) else 0.0,
                    )
                )
        return events

    @njit(cache=True, nogil=True)
    def _merla_events_from_signal_jit(
        bar_times: np.ndarray,
        price: np.ndarray,
        signal_arr: np.ndarray,
    ) -> nb_types.ListType:
        """Merla SMA6/SMA13 趋势转多/转空事件。signal_arr 为 int8 列
        (1=bullish, 0=bearish, -1=neutral)；diff 检测 0→1 为转多、
        1→0 为转空。"""
        events = NumbaList()
        n = len(signal_arr)
        for i in range(1, n):
            if signal_arr[i - 1] == 0 and signal_arr[i] == 1:
                events.append(
                    (
                        str(bar_times[i]),
                        "merla_trend_up",
                        "买入 / Merla 趋势转多",
                        float(price[i]) if np.isfinite(price[i]) else 0.0,
                    )
                )
            elif signal_arr[i - 1] == 1 and signal_arr[i] == 0:
                events.append(
                    (
                        str(bar_times[i]),
                        "merla_trend_down",
                        "卖出 / Merla 趋势转空",
                        float(price[i]) if np.isfinite(price[i]) else 0.0,
                    )
                )
        return events


else:
    # numba 不可用时所有内核置为 None，调用方优雅降级。
    _filtered_ema_state_jit = None  # type: ignore[assignment]
    _events_from_cross_masks_jit = None  # type: ignore[assignment]
    _merla_events_from_signal_jit = None  # type: ignore[assignment]
