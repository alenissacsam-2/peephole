import numpy as np

from peephole.sensors.camera import MotionDetector


def _bg():
    return np.full((120, 160), 100, np.uint8)


def test_static_never_triggers():
    d = MotionDetector(3)
    assert not any(d.feed(_bg()) for _ in range(40))


def test_moving_block_triggers():
    d = MotionDetector(3)
    for _ in range(8):
        d.feed(_bg())
    hits = []
    for i in range(5):
        f = _bg()
        f[20:100, 10 + i * 5 : 70 + i * 5] = 255
        hits.append(d.feed(f))
    assert any(hits)


def test_close_up_person_triggers():
    d = MotionDetector(3)
    for _ in range(8):
        d.feed(_bg())
    f = _bg()
    f[20:110, 30:140] = 10  # covers ~65 % of the frame but not the corners
    assert any(d.feed(f) for _ in range(3))


def test_lighting_jump_ignored():
    d = MotionDetector(3)
    for _ in range(8):
        d.feed(_bg())
    assert not any(d.feed(np.full((120, 160), 220, np.uint8)) for _ in range(3))
