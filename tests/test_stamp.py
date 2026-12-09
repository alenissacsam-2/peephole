import numpy as np

from peephole.media.stamp import stamp


def test_stamp_adds_bar_below():
    img = np.random.randint(0, 255, (120, 200, 3), np.uint8)
    out = stamp(img, ["a", "b", "c", "dropped"])
    assert out.shape == (120 + 22 * 3 + 10, 200, 3)
    assert (out[:120] == img).all()
    assert tuple(out[-1, -1]) == (31, 23, 20)


def test_long_line_truncated():
    out = stamp(np.zeros((50, 100, 3), np.uint8), ["x" * 200])
    assert out.shape[1] == 100
