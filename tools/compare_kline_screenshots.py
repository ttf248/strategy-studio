"""逐像素比较同一固定行情下的 K 线页面截图，使用仓库已有的 matplotlib / numpy。"""
import argparse
import json
from pathlib import Path

from matplotlib.image import imread
import numpy as np


def compare_images(before: Path, after: Path, tolerance: int = 8) -> dict[str, object]:
    left, right = imread(before), imread(after)
    if left.shape != right.shape:
        return {"equal": False, "before_shape": list(left.shape), "after_shape": list(right.shape)}
    delta = np.abs(np.rint(left * 255).astype(np.int16) - np.rint(right * 255).astype(np.int16))
    changed = np.max(delta, axis=2) > tolerance
    count = int(np.count_nonzero(changed))
    return {"equal": count == 0, "changed_pixels": count, "total_pixels": int(changed.size),
            "channel_tolerance": tolerance, "maximum_channel_delta": int(delta.max())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--channel-tolerance", type=int, default=8)
    args = parser.parse_args()
    results = {}
    for before in sorted(args.before.glob("[0-9]*-*.png")):
        after = args.after / before.name
        results[before.name] = compare_images(before, after, args.channel_tolerance) if after.exists() else {"equal": False, "error": "缺少对应截图"}
    if not results:
        parser.error("基线目录没有截图")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    failures = [name for name, result in results.items() if not result["equal"]]
    print(json.dumps({"screenshots": len(results), "failures": failures}, ensure_ascii=False))
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
