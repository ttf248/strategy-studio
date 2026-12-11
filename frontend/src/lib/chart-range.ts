export interface SymmetricYAxisBounds {
  min: number;
  max: number;
}

/**
 * 逐项扫描数据，避免将大数组展开为 Math.min/Math.max 的函数参数。
 */
export function resolveSymmetricYAxisBounds(
  valueGroups: readonly (readonly number[])[],
): SymmetricYAxisBounds {
  let minValue = 0;
  let maxValue = 0;

  for (const values of valueGroups) {
    for (const value of values) {
      if (!Number.isFinite(value)) continue;
      if (value < minValue) minValue = value;
      if (value > maxValue) maxValue = value;
    }
  }

  const absoluteMax = Math.max(Math.abs(minValue), Math.abs(maxValue), 1) * 1.12;
  return { min: -absoluteMax, max: absoluteMax };
}
