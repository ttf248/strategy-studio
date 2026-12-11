from matplotlib.image import imsave
import numpy as np

from tools.compare_kline_screenshots import compare_images


def test_visual_gate_allows_only_channel_tolerance_and_detects_layout_pixel_change(tmp_path):
    before, after = tmp_path / "before.png", tmp_path / "after.png"
    image = np.zeros((3, 4, 3), dtype=np.uint8)
    imsave(before, image)
    image[1, 2] = 8
    imsave(after, image)
    assert compare_images(before, after)["equal"] is True
    image[1, 2] = 9
    imsave(after, image)
    result = compare_images(before, after)
    assert result["equal"] is False
    assert result["changed_pixels"] == 1


def test_visual_gate_rejects_different_viewport_size(tmp_path):
    before, after = tmp_path / "before.png", tmp_path / "after.png"
    imsave(before, np.zeros((3, 4, 3), dtype=np.uint8))
    imsave(after, np.zeros((4, 4, 3), dtype=np.uint8))
    assert compare_images(before, after)["equal"] is False
